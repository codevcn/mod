"""Tiện ích dùng chung cho pipeline đóng gói & phát hành Production (`package`, `publish`, `production`)."""

from __future__ import annotations

import ast
import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

# Hỗ trợ ANSI trên Windows console
if sys.platform.startswith("win"):
    os.system("")

# Đảm bảo import được configs/utils/features khi chạy file trực tiếp hoặc in-process
_SRC_ROOT = Path(__file__).resolve().parents[2]
if str(_SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(_SRC_ROOT))

from configs.app_paths import is_frozen
from configs.build_profile import is_packaged_mode
from features.doctor import PACKAGE_IMPORT_MAP, parse_requirements
from utils.errors import ModCLIError

# Bảng màu ANSI chuẩn Mod CLI
CYAN_BOLD = "\033[96;1m"
GREEN = "\033[92m"
GREEN_BOLD = "\033[92;1m"
YELLOW = "\033[93m"
YELLOW_BOLD = "\033[93;1m"
RED = "\033[91m"
RED_BOLD = "\033[91;1m"
BLUE = "\033[94m"
WHITE = "\033[97m"
GRAY = "\033[90m"
RESET = "\033[0m"

SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")

VERSION_SYNC_TARGETS = (
    "src/configs/version.py",
    "packaging/modcli.iss",
    "docs/branding/logos/showcase.html",
    "README.md",
)

# Các module builtin / Windows-only có thể không nằm đồng nhất ở mọi Python build
_EXTRA_STDLIB_NAMES = frozenset({"msvcrt", "winreg", "_winapi", "nt", "posix", "typing_extensions"})


def get_repo_root(repo_root: Path | None = None) -> Path:
    """Xác định thư mục gốc repo `mod` hợp lệ trong Dev Mode."""
    candidate = (repo_root or Path(__file__).resolve().parents[3]).resolve()
    version_file = candidate / "src" / "configs" / "version.py"
    spec_file = candidate / "packaging" / "modcli.spec"
    if not version_file.is_file() or not spec_file.is_file():
        raise ModCLIError(
            title="Không tìm thấy mã nguồn repo Mod CLI",
            reason=f"Thư mục `{candidate}` không chứa đủ `src/configs/version.py` và `packaging/modcli.spec`.",
            suggestion="Hãy chạy lệnh này từ bản mã nguồn phát triển (Dev Mode) của Mod CLI.",
        )
    return candidate


def ensure_dev_mode(cmd_name: str) -> None:
    """Chặn thực thi nếu đang ở Packaged Mode / bản đóng gói frozen."""
    if is_packaged_mode() or is_frozen():
        raise ModCLIError(
            title=f"Lệnh `mod {cmd_name}` chỉ hỗ trợ trong Dev Mode",
            reason="Lệnh đóng gói/phát hành chỉ hoạt động khi chạy trực tiếp từ mã nguồn gốc của Mod CLI.",
            suggestion="Mở mã nguồn repo Mod CLI và chạy `python src/main.py " + cmd_name + "` hoặc dùng `mod.cmd`.",
        )


def parse_semver(version: str) -> tuple[int, int, int]:
    """Chuẩn hóa và phân tích chuỗi SemVer `X.Y.Z` (cho phép tiền tố `v`)."""
    cleaned = (version or "").strip()
    if cleaned.startswith(("v", "V")):
        cleaned = cleaned[1:].strip()
    match = SEMVER_RE.match(cleaned)
    if not match:
        raise ValueError(f"Phiên bản '{version}' không đúng định dạng SemVer X.Y.Z (ví dụ: 1.1.0).")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def normalize_semver(version: str) -> str:
    """Trả về chuỗi SemVer chuẩn `X.Y.Z` không có tiền tố `v`."""
    major, minor, patch = parse_semver(version)
    return f"{major}.{minor}.{patch}"


def bump_semver(current: str, level: str) -> str:
    """Tính phiên bản SemVer mới theo mức `patch`, `minor`, `major`, hoặc `none`."""
    major, minor, patch = parse_semver(current)
    lvl = (level or "none").strip().lower()
    if lvl == "none":
        return f"{major}.{minor}.{patch}"
    if lvl == "patch":
        return f"{major}.{minor}.{patch + 1}"
    if lvl == "minor":
        return f"{major}.{minor + 1}.0"
    if lvl == "major":
        return f"{major + 1}.0.0"
    raise ValueError(f"Mức bump '{level}' không hợp lệ (chỉ hỗ trợ: patch, minor, major, none).")


def read_current_version(repo_root: Path) -> str:
    """Đọc `__version__` hiện tại từ `src/configs/version.py`."""
    version_file = repo_root / "src" / "configs" / "version.py"
    if not version_file.is_file():
        raise ModCLIError(
            title="Không tìm thấy file version.py",
            reason=f"Thiếu tệp `{version_file}`.",
            suggestion="Khôi phục `src/configs/version.py` trước khi đóng gói/phát hành.",
        )
    content = version_file.read_text(encoding="utf-8", errors="replace")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', content)
    if not m:
        raise ModCLIError(
            title="Không đọc được __version__",
            reason=f"Không tìm thấy khai báo `__version__ = \"X.Y.Z\"` trong `{version_file}`.",
            suggestion="Kiểm tra định dạng `__version__` trong `src/configs/version.py`.",
        )
    return normalize_semver(m.group(1))


def snapshot_version_files(repo_root: Path) -> dict[Path, str]:
    """Lưu bản chụp nội dung gốc các tệp chứa phiên bản để rollback khi cần."""
    snapshots: dict[Path, str] = {}
    for rel in VERSION_SYNC_TARGETS:
        target = repo_root / rel
        if target.is_file():
            snapshots[target] = target.read_text(encoding="utf-8", errors="replace")
    return snapshots


def restore_file_snapshots(snapshots: dict[Path, str]) -> None:
    """Khôi phục nguyên trạng các tệp đã chụp từ `snapshot_version_files`."""
    for path, original_content in snapshots.items():
        path.write_text(original_content, encoding="utf-8", newline="\n")


def _replace_version_content(rel_path: str, content: str, new_version: str) -> str:
    """Áp dụng quy tắc thay thế phiên bản chính xác theo từng tệp (không chạm version thư viện khác)."""
    ver = normalize_semver(new_version)
    if rel_path == "src/configs/version.py":
        return re.sub(r'(__version__\s*=\s*")[^"]+(")', rf"\g<1>{ver}\g<2>", content)
    if rel_path == "packaging/modcli.iss":
        updated = re.sub(r'(#define\s+MyAppVersion\s+")[^"]+(")', rf"\g<1>{ver}\g<2>", content)
        updated = re.sub(r"(/DMyAppVersion=)\d+\.\d+\.\d+", rf"\g<1>{ver}", updated)
        return updated
    if rel_path == "docs/branding/logos/showcase.html":
        return re.sub(r"(Brand Identity System \(v)\d+\.\d+\.\d+(\))", rf"\g<1>{ver}\g<2>", content)
    if rel_path == "README.md":
        updated = re.sub(r"(badge/release-v)\d+\.\d+\.\d+(-)", rf"\g<1>{ver}\g<2>", content)
        updated = re.sub(r'(alt="Release v)\d+\.\d+\.\d+(")', rf"\g<1>{ver}\g<2>", updated)
        updated = re.sub(r"(ModCLI-Setup-v)\d+\.\d+\.\d+(\.exe)", rf"\g<1>{ver}\g<2>", updated)
        updated = re.sub(r"(ModCLI-Portable-v)\d+\.\d+\.\d+(-win64\.zip)", rf"\g<1>{ver}\g<2>", updated)
        updated = re.sub(r"(Mod CLI \(mod\) v)\d+\.\d+\.\d+", rf"\g<1>{ver}", updated)
        updated = re.sub(r"(version\.py[^\n]*\(`)\d+\.\d+\.\d+(`\))", rf"\g<1>{ver}\g<2>", updated)
        return updated
    return content


def get_unsynced_version_files(repo_root: Path, new_version: str) -> list[Path]:
    """Kiểm tra (read-only) các tệp trong `VERSION_SYNC_TARGETS` chưa khớp với `new_version`."""
    ver = normalize_semver(new_version)
    unsynced: list[Path] = []
    for rel in VERSION_SYNC_TARGETS:
        target = repo_root / rel
        if not target.is_file():
            continue
        original = target.read_text(encoding="utf-8", errors="replace")
        if _replace_version_content(rel, original, ver) != original:
            unsynced.append(target)
    return unsynced


def sync_version_files(repo_root: Path, new_version: str) -> list[Path]:
    """Đồng bộ phiên bản SemVer mới vào `version.py`, `modcli.iss`, `showcase.html` và `README.md`."""
    ver = normalize_semver(new_version)
    changed: list[Path] = []
    for rel in VERSION_SYNC_TARGETS:
        target = repo_root / rel
        if not target.is_file():
            continue
        original = target.read_text(encoding="utf-8", errors="replace")
        updated = _replace_version_content(rel, original, ver)
        if updated != original:
            target.write_text(updated, encoding="utf-8", newline="\n")
            changed.append(target)
    return changed


def _collect_internal_module_names(src_dir: Path) -> set[str]:
    """Thu thập toàn bộ tên module/package nội bộ trong `src/` để không nhầm thành thư viện ngoài."""
    internal: set[str] = set()
    if not src_dir.is_dir():
        return internal
    for item in src_dir.iterdir():
        if item.name == "__pycache__":
            continue
        if item.is_dir():
            internal.add(item.name)
        elif item.is_file() and item.suffix == ".py":
            internal.add(item.stem)
    # Các module con trong gói `src/` có thể được import kiểu sibling khi sys.path trỏ vào subpackage
    for py_file in src_dir.rglob("*.py"):
        internal.add(py_file.stem)
    return internal


def _parse_spec_excludes(spec_path: Path) -> set[str]:
    """Đọc chính xác danh sách `excludes=[...]` từ `packaging/modcli.spec` qua AST."""
    if not spec_path.is_file():
        return set()
    try:
        tree = ast.parse(spec_path.read_text(encoding="utf-8", errors="replace"), filename=str(spec_path))
    except SyntaxError:
        return set()

    excludes: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "excludes" and isinstance(node.value, (ast.List, ast.Tuple)):
            for elt in node.value.elts:
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                    excludes.add(elt.value.split(".", 1)[0].strip())
    return excludes


def _build_import_whitelist(req_path: Path) -> set[str]:
    """Xây dựng tập module được phép từ `requirements.txt` và ánh xạ chuẩn."""
    allowed: set[str] = set()
    for pkg_name, _ in parse_requirements(req_path):
        key = pkg_name.lower()
        mapped = PACKAGE_IMPORT_MAP.get(key)
        if mapped:
            allowed.add(mapped)
        allowed.add(pkg_name.replace("-", "_"))
        allowed.add(key.replace("-", "_"))
    return allowed


class _ImportVisitor(ast.NodeVisitor):
    """Duyệt AST để phân tách import bắt buộc và import tùy chọn trong `try ... except ImportError`."""

    def __init__(self) -> None:
        self.mandatory: set[str] = set()
        self.optional: set[str] = set()
        self._in_import_guard = 0

    def _record(self, mod_name: str) -> None:
        top = mod_name.split(".", 1)[0].strip()
        if not top:
            return
        if self._in_import_guard > 0:
            self.optional.add(top)
        else:
            self.mandatory.add(top)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self._record(alias.name)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.level and node.level > 0:
            return
        if node.module:
            self._record(node.module)

    def visit_Try(self, node: ast.Try) -> None:
        catches_import_error = False
        for handler in node.handlers:
            if handler.type is None:
                catches_import_error = True
                break
            names: list[str] = []
            if isinstance(handler.type, ast.Name):
                names.append(handler.type.id)
            elif isinstance(handler.type, ast.Tuple):
                for elt in handler.type.elts:
                    if isinstance(elt, ast.Name):
                        names.append(elt.id)
            if any(n in ("ImportError", "ModuleNotFoundError", "Exception") for n in names):
                catches_import_error = True
                break

        if catches_import_error:
            self._in_import_guard += 1
            for stmt in node.body:
                self.visit(stmt)
            self._in_import_guard -= 1
            for handler in node.handlers:
                for stmt in handler.body:
                    self.visit(stmt)
            for stmt in node.orelse:
                self.visit(stmt)
            for stmt in node.finalbody:
                self.visit(stmt)
        else:
            self.generic_visit(node)


def audit_spec_and_dependencies(repo_root: Path) -> dict[str, Any]:
    """
    Kiểm tra chéo AST import trong `src/` với `requirements.txt` và `modcli.spec` `excludes`.
    Giúp phát hiện sớm lỗi thiếu package hoặc xung đột exclude trước khi build PyInstaller.
    """
    src_dir = repo_root / "src"
    spec_path = repo_root / "packaging" / "modcli.spec"
    req_path = repo_root / "requirements.txt"

    stdlib_names = set(getattr(sys, "stdlib_module_names", set())) | set(sys.builtin_module_names) | _EXTRA_STDLIB_NAMES
    internal_names = _collect_internal_module_names(src_dir)
    spec_excludes = _parse_spec_excludes(spec_path)
    req_allowed = _build_import_whitelist(req_path)

    mandatory_third_party: dict[str, set[str]] = {}
    optional_third_party: set[str] = set()
    syntax_errors: list[str] = []

    for py_file in sorted(src_dir.rglob("*.py")):
        if "__pycache__" in py_file.parts:
            continue
        rel_str = py_file.relative_to(repo_root).as_posix()
        try:
            source = py_file.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(source, filename=str(py_file))
        except SyntaxError as exc:
            syntax_errors.append(f"{rel_str}:{exc.lineno}: {exc.msg}")
            continue

        visitor = _ImportVisitor()
        visitor.visit(tree)

        for mod_name in visitor.mandatory:
            if mod_name in stdlib_names or mod_name in internal_names:
                continue
            mandatory_third_party.setdefault(mod_name, set()).add(rel_str)

        for mod_name in visitor.optional:
            if mod_name in stdlib_names or mod_name in internal_names:
                continue
            optional_third_party.add(mod_name)

    excluded_conflicts = sorted(mod for mod in mandatory_third_party if mod in spec_excludes)
    missing_requirements = sorted(mod for mod in mandatory_third_party if mod not in req_allowed)

    return {
        "syntax_errors": syntax_errors,
        "excluded_conflicts": excluded_conflicts,
        "missing_requirements": missing_requirements,
        "mandatory_modules": {k: sorted(v) for k, v in sorted(mandatory_third_party.items())},
        "optional_modules": sorted(optional_third_party),
        "spec_excludes_count": len(spec_excludes),
    }


def locate_iscc() -> Path | None:
    """Tìm trình biên dịch Inno Setup 6 (`ISCC.exe`) trên hệ thống Windows."""
    candidates: list[Path] = []
    which_iscc = shutil.which("ISCC.exe") or shutil.which("iscc")
    if which_iscc:
        candidates.append(Path(which_iscc))

    local_app = os.environ.get("LOCALAPPDATA", "")
    prog_x86 = os.environ.get("ProgramFiles(x86)", "")
    prog_files = os.environ.get("ProgramFiles", "")
    for base in (local_app, prog_x86, prog_files):
        if base:
            candidates.append(Path(base) / "Inno Setup 6" / "ISCC.exe")
            candidates.append(Path(base) / "Programs" / "Inno Setup 6" / "ISCC.exe")

    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    return None


def check_pyinstaller(python_exe: str | None = None) -> tuple[bool, str]:
    """Kiểm tra PyInstaller có cài sẵn trong Python interpreter hiện tại không."""
    exe = python_exe or sys.executable
    try:
        proc = subprocess.run(
            [exe, "-m", "PyInstaller", "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return True, proc.stdout.strip().splitlines()[0]
        err = (proc.stderr or proc.stdout).strip() or f"exit code {proc.returncode}"
        return False, err
    except Exception as exc:
        return False, str(exc)


def _run_cmd_capture(cmd: list[str], cwd: Path, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def check_git_and_gh(repo_root: Path) -> dict[str, Any]:
    """Kiểm tra môi trường `git`, remote `origin`, `gh` CLI và trạng thái đăng nhập GitHub."""
    result: dict[str, Any] = {
        "ok": False,
        "errors": [],
        "branch": "",
        "remote_url": "",
        "gh_user": "",
    }

    if not shutil.which("git"):
        result["errors"].append("Không tìm thấy `git` trong PATH.")
        return result
    if not shutil.which("gh"):
        result["errors"].append("Không tìm thấy GitHub CLI (`gh`) trong PATH.")
        return result

    proc_branch = _run_cmd_capture(["git", "rev-parse", "--abbrev-ref", "HEAD"], repo_root)
    if proc_branch.returncode != 0:
        result["errors"].append(f"Thư mục `{repo_root}` không phải Git repository hợp lệ.")
        return result
    branch = proc_branch.stdout.strip()
    if not branch or branch == "HEAD":
        result["errors"].append("Git đang ở trạng thái detached HEAD; vui lòng checkout một nhánh (ví dụ `main`).")
    result["branch"] = branch

    proc_remote = _run_cmd_capture(["git", "remote", "get-url", "origin"], repo_root)
    if proc_remote.returncode != 0 or not proc_remote.stdout.strip():
        result["errors"].append("Chưa cấu hình remote `origin` trong Git repository.")
    else:
        result["remote_url"] = proc_remote.stdout.strip()

    proc_auth = _run_cmd_capture(["gh", "auth", "status"], repo_root)
    if proc_auth.returncode != 0:
        detail = (proc_auth.stderr or proc_auth.stdout).strip()
        result["errors"].append(f"GitHub CLI (`gh`) chưa đăng nhập. Hãy chạy `gh auth login`. ({detail})")
    else:
        auth_text = f"{proc_auth.stdout}\n{proc_auth.stderr}"
        m_user = re.search(r"Logged in to [^\s]+ account ([^\s(]+)", auth_text)
        result["gh_user"] = m_user.group(1) if m_user else "authenticated"

    result["ok"] = len(result["errors"]) == 0
    return result


def get_git_status_porcelain(repo_root: Path) -> list[str]:
    """Trả về danh sách các dòng thay đổi từ `git status --porcelain`."""
    proc = _run_cmd_capture(["git", "status", "--porcelain"], repo_root)
    if proc.returncode != 0:
        raise ModCLIError(
            title="Lỗi kiểm tra Git status",
            reason=(proc.stderr or proc.stdout).strip() or "Không thể chạy `git status`.",
        )
    return [line for line in proc.stdout.splitlines() if line.strip()]


def get_ahead_count(repo_root: Path) -> int:
    """Đếm số commit local chưa push lên upstream (trả về 0 nếu không có upstream hoặc bằng 0)."""
    proc = _run_cmd_capture(["git", "rev-list", "--count", "@{u}..HEAD"], repo_root)
    if proc.returncode != 0:
        return 0
    try:
        return int(proc.stdout.strip())
    except ValueError:
        return 0


def tag_exists_locally(repo_root: Path, tag: str) -> bool:
    """Kiểm tra tag `vX.Y.Z` đã tồn tại ở local chưa."""
    proc = _run_cmd_capture(["git", "tag", "--list", tag], repo_root)
    return proc.returncode == 0 and tag in {line.strip() for line in proc.stdout.splitlines()}


def tag_exists_on_remote(repo_root: Path, tag: str) -> bool:
    """Kiểm tra tag `vX.Y.Z` đã tồn tại trên remote `origin` chưa."""
    proc = _run_cmd_capture(["git", "ls-remote", "--tags", "origin", f"refs/tags/{tag}"], repo_root)
    return proc.returncode == 0 and bool(proc.stdout.strip())


def get_latest_git_tag(repo_root: Path) -> str | None:
    """Lấy tag gần nhất reachable từ `HEAD` (hoặc None nếu repo chưa có tag)."""
    proc = _run_cmd_capture(["git", "describe", "--tags", "--abbrev=0"], repo_root)
    if proc.returncode != 0:
        return None
    tag = proc.stdout.strip()
    return tag or None


def compute_sha256(file_path: Path) -> str:
    """Tính mã băm SHA-256 chữ thường của tệp."""
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def verify_release_artifacts(repo_root: Path, version: str) -> dict[str, Any]:
    """
    Xác minh đủ 3 sản phẩm phát hành trong `dist/installer/` khớp đúng phiên bản `v<version>`
    và kiểm chứng SHA-256 trong `SHA256SUMS.txt` khớp file trên đĩa.
    """
    ver = normalize_semver(version)
    installer_dir = repo_root / "dist" / "installer"
    setup_exe = installer_dir / f"ModCLI-Setup-v{ver}.exe"
    portable_zip = installer_dir / f"ModCLI-Portable-v{ver}-win64.zip"
    checksums_txt = installer_dir / "SHA256SUMS.txt"

    expected_files = [setup_exe, portable_zip, checksums_txt]
    missing = [str(p.relative_to(repo_root)) for p in expected_files if not p.is_file()]
    mismatched: list[str] = []

    if not missing:
        parsed_sums: dict[str, str] = {}
        for line in checksums_txt.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.strip().split()
            if len(parts) >= 2:
                parsed_sums[parts[-1]] = parts[0].lower()

        for artifact in (setup_exe, portable_zip):
            recorded = parsed_sums.get(artifact.name)
            actual = compute_sha256(artifact)
            if not recorded:
                mismatched.append(f"`{artifact.name}` không có trong `SHA256SUMS.txt`")
            elif recorded != actual:
                mismatched.append(
                    f"`{artifact.name}` sai SHA-256 (ghi nhận {recorded[:12]}... != thực tế {actual[:12]}...)"
                )

    return {
        "ok": (not missing and not mismatched),
        "installer_dir": installer_dir,
        "setup_exe": setup_exe,
        "portable_zip": portable_zip,
        "checksums_txt": checksums_txt,
        "assets": [setup_exe, portable_zip, checksums_txt],
        "missing": missing,
        "mismatched": mismatched,
    }


def _extract_github_repo_slug(remote_url: str) -> str | None:
    """Chuyển remote URL (`https://github.com/owner/repo.git` hoặc `git@github.com:owner/repo.git`) thành `owner/repo`."""
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", (remote_url or "").strip())
    return m.group(1) if m else None


def generate_release_notes(
    repo_root: Path,
    version: str,
    prev_tag: str | None = None,
    checksums_path: Path | None = None,
) -> str:
    """Tạo Markdown Release Notes tự động theo nhóm Conventional Commits + SHA256SUMS."""
    ver = normalize_semver(version)
    log_range = f"{prev_tag}..HEAD" if prev_tag else "HEAD"
    proc = _run_cmd_capture(
        ["git", "log", log_range, "--no-merges", "--pretty=format:%s"],
        repo_root,
    )
    subjects = [s.strip() for s in proc.stdout.splitlines() if s.strip()] if proc.returncode == 0 else []

    groups: dict[str, list[str]] = {
        "feat": [],
        "fix": [],
        "refactor": [],
        "docs": [],
        "other": [],
    }
    cc_re = re.compile(r"^([a-zA-Z]+)(?:\(([^)]+)\))?!?:\s*(.+)$")
    for subj in subjects:
        m = cc_re.match(subj)
        if not m:
            groups["other"].append(subj)
            continue
        kind = m.group(1).lower()
        scope = m.group(2)
        desc = m.group(3).strip()
        bullet = f"**{scope}:** {desc}" if scope else desc
        if kind == "feat":
            groups["feat"].append(bullet)
        elif kind == "fix":
            groups["fix"].append(bullet)
        elif kind in ("refactor", "perf"):
            groups["refactor"].append(bullet)
        elif kind == "docs":
            groups["docs"].append(bullet)
        else:
            groups["other"].append(f"`{kind}`: {bullet}")

    lines: list[str] = [f"## Mod CLI v{ver}", ""]
    section_titles = [
        ("feat", "### ✨ Tính năng mới (Features)"),
        ("fix", "### 🐛 Sửa lỗi (Fixes)"),
        ("refactor", "### ⚡ Cải tiến & Tối ưu (Refactor & Performance)"),
        ("docs", "### 📚 Tài liệu (Documentation)"),
        ("other", "### 🔧 Bảo trì & Khác (Chore / Build / Tests)"),
    ]
    has_commits = False
    for key, heading in section_titles:
        items = groups[key]
        if items:
            has_commits = True
            lines.append(heading)
            for item in items:
                lines.append(f"- {item}")
            lines.append("")

    if not has_commits:
        lines.append("### 📦 Thay đổi trong bản phát hành")
        lines.append(f"- Phát hành phiên bản Mod CLI `v{ver}`.")
        lines.append("")

    if checksums_path and checksums_path.is_file():
        raw_sums = checksums_path.read_text(encoding="utf-8", errors="replace").strip()
        if raw_sums:
            lines.append("### 🔐 Checksums (SHA-256)")
            lines.append("```text")
            lines.append(raw_sums)
            lines.append("```")
            lines.append("")

    proc_remote = _run_cmd_capture(["git", "remote", "get-url", "origin"], repo_root)
    slug = _extract_github_repo_slug(proc_remote.stdout) if proc_remote.returncode == 0 else None
    if slug and prev_tag:
        lines.append(f"**Full Changelog**: https://github.com/{slug}/compare/{prev_tag}...v{ver}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def prompt_confirm(summary_title: str, summary_lines: list[str], auto_yes: bool = False) -> bool:
    """In bảng tóm tắt thao tác và yêu cầu xác nhận 1 lần từ người dùng."""
    print()
    print(f"{CYAN_BOLD}{'=' * 72}{RESET}")
    print(f"{CYAN_BOLD}{summary_title}{RESET}")
    print(f"{GRAY}{'-' * 72}{RESET}")
    for line in summary_lines:
        print(f"  {line}")
    print(f"{CYAN_BOLD}{'=' * 72}{RESET}")

    if auto_yes:
        print(f"{GREEN}✔ Đã tự động xác nhận qua cờ --yes.{RESET}")
        return True

    try:
        answer = input(f"\n{YELLOW_BOLD}👉 Xác nhận thực thi? [y/N]: {RESET}").strip().lower()
    except (KeyboardInterrupt, EOFError):
        print()
        return False
    return answer in ("y", "yes")


def prompt_semver_choice(current_version: str) -> tuple[str, str]:
    """Hiển thị menu chọn mức SemVer mới khi chạy tương tác."""
    cur = normalize_semver(current_version)
    next_patch = bump_semver(cur, "patch")
    next_minor = bump_semver(cur, "minor")
    next_major = bump_semver(cur, "major")

    print()
    print(f"{CYAN_BOLD}📌 Chọn phiên bản phát hành SemVer (hiện tại: v{cur}){RESET}")
    print(f"  {GREEN_BOLD}1.{RESET} Giữ nguyên v{cur} {GRAY}(none){RESET}")
    print(f"  {GREEN_BOLD}2.{RESET} Patch -> {WHITE}v{next_patch}{RESET} {GRAY}(sửa lỗi / cải tiến nhỏ){RESET}")
    print(f"  {GREEN_BOLD}3.{RESET} Minor -> {WHITE}v{next_minor}{RESET} {GRAY}(thêm tính năng mới){RESET}")
    print(f"  {GREEN_BOLD}4.{RESET} Major -> {WHITE}v{next_major}{RESET} {GRAY}(thay đổi lớn / breaking){RESET}")
    print(f"  {GREEN_BOLD}5.{RESET} Nhập phiên bản tùy chỉnh (X.Y.Z)")

    while True:
        try:
            choice = input(f"{YELLOW}Nhập lựa chọn [1-5] (mặc định 1): {RESET}").strip()
        except (KeyboardInterrupt, EOFError):
            print()
            raise KeyboardInterrupt
        if choice in ("", "1"):
            return cur, "none"
        if choice == "2":
            return next_patch, "patch"
        if choice == "3":
            return next_minor, "minor"
        if choice == "4":
            return next_major, "major"
        if choice == "5":
            raw = input(f"{YELLOW}Nhập phiên bản SemVer (ví dụ {next_minor}): {RESET}").strip()
            try:
                return normalize_semver(raw), "custom"
            except ValueError as exc:
                print(f"{RED}❌ {exc}{RESET}")
                continue
        print(f"{RED}❌ Lựa chọn không hợp lệ. Vui lòng nhập số từ 1 đến 5.{RESET}")


def prompt_commit_message(default_msg: str) -> str:
    """Hỏi thông điệp Git commit, nhấn Enter để dùng gợi ý mặc định."""
    try:
        raw = input(
            f"{YELLOW}📝 Nhập Git commit message [{WHITE}{default_msg}{YELLOW}]: {RESET}"
        ).strip()
    except (KeyboardInterrupt, EOFError):
        print()
        raise KeyboardInterrupt
    return raw or default_msg
