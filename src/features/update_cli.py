#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
update_cli.py - Tự động kiểm tra bản phát hành mới nhất trên GitHub Releases,
tải bộ cài, đối chiếu SHA256SUMS.txt và khởi chạy trình cập nhật cho Mod CLI:
  mod update [--check] [--force] [-y|--yes] [--silent] [--installer | --portable] [--dir <path>]
"""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

import requests

if sys.platform.startswith("win"):
    os.system("")

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
if hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

_SRC_ROOT = str(Path(__file__).resolve().parents[1])
if _SRC_ROOT not in sys.path:
    sys.path.insert(0, _SRC_ROOT)

from configs.app_paths import get_app_root, is_frozen  # noqa: E402
from configs.build_profile import is_packaged_mode  # noqa: E402
from configs.version import APP_REPO_URL, GITHUB_OWNER, GITHUB_REPO, __version__  # noqa: E402

# Bảng màu ANSI chuẩn Mod CLI
CYAN_BOLD = "\033[96;1m"
GREEN = "\033[92m"
GREEN_BOLD = "\033[92;1m"
YELLOW = "\033[93m"
YELLOW_BOLD = "\033[93;1m"
RED = "\033[91m"
RED_BOLD = "\033[91;1m"
WHITE = "\033[97m"
GRAY = "\033[90m"
RESET = "\033[0m"

INNO_APP_ID_KEY = "{8F6A4E21-7C39-4B2A-9D5E-1A4C7E8B9012}_is1"
SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+.*)?$")
SHA256_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$")
REQUEST_TIMEOUT = 20


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mod update",
        description="Kiểm tra phiên bản mới nhất của Mod CLI trên GitHub Releases, đối chiếu SHA256SUMS.txt và cập nhật.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Chỉ kiểm tra phiên bản mới trên GitHub Releases (không tải xuống, không cài đặt).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Tải và cài đặt lại ngay cả khi đang ở phiên bản mới nhất.",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Tự động xác nhận tải và khởi chạy trình cập nhật.",
    )
    parser.add_argument(
        "--silent",
        action="store_true",
        help="Chạy bộ cài Inno Setup ở chế độ tự động không cần thao tác (/SILENT).",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--installer",
        action="store_true",
        help="Ưu tiên tải và chạy bộ cài Windows (ModCLI-Setup-v*.exe).",
    )
    mode_group.add_argument(
        "--portable",
        action="store_true",
        help="Ưu tiên tải bản Portable (.zip) thay vì bộ cài Installer (.exe).",
    )
    parser.add_argument(
        "--dir",
        dest="download_dir",
        default=None,
        help="Thư mục lưu tệp tải về (mặc định dùng %TEMP%\\ModCLI-Updates\\v<version>).",
    )
    return parser


def parse_semver_tuple(raw_version: str) -> tuple[int, int, int, str]:
    """Phân tích chuỗi phiên bản `vX.Y.Z[-pre]` -> `(major, minor, patch, prerelease)`."""
    cleaned = (raw_version or "").strip()
    m = SEMVER_RE.match(cleaned)
    if not m:
        raise ValueError(f"Chuỗi phiên bản không hợp lệ: '{raw_version}'.")
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), (m.group(4) or "")


def format_semver_core(raw_version: str) -> str:
    major, minor, patch, pre = parse_semver_tuple(raw_version)
    base = f"{major}.{minor}.{patch}"
    return f"{base}-{pre}" if pre else base


def is_newer_version(candidate_ver: str, current_ver: str) -> bool:
    """Trả về True nếu `candidate_ver` mới hơn `current_ver` theo quy tắc SemVer."""
    cand_maj, cand_min, cand_pat, cand_pre = parse_semver_tuple(candidate_ver)
    cur_maj, cur_min, cur_pat, cur_pre = parse_semver_tuple(current_ver)

    cand_core = (cand_maj, cand_min, cand_pat)
    cur_core = (cur_maj, cur_min, cur_pat)
    if cand_core != cur_core:
        return cand_core > cur_core
    # Bản chính thức (không prerelease) mới hơn bản prerelease cùng số core
    if cur_pre and not cand_pre:
        return True
    if not cur_pre and cand_pre:
        return False
    return cand_pre > cur_pre


def parse_sha256sums(raw_text: str) -> dict[str, str]:
    """Phân tích nội dung tệp `SHA256SUMS.txt` thành mapping `{filename: sha256_lower}`."""
    sums: dict[str, str] = {}
    for line in (raw_text or "").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        m = SHA256_LINE_RE.match(stripped)
        if m:
            digest = m.group(1).lower()
            filename = Path(m.group(2).strip()).name
            sums[filename] = digest
    return sums


def compute_file_sha256(file_path: Path) -> str:
    """Tính mã băm SHA-256 chữ thường của tệp tin trên đĩa."""
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _query_inno_install_location() -> Path | None:
    """Đọc đường dẫn cài đặt Inno Setup từ Windows Registry (nếu có)."""
    if not sys.platform.startswith("win"):
        return None
    try:
        import winreg
    except ImportError:
        return None

    subkeys = (
        rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{INNO_APP_ID_KEY}",
        rf"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\{INNO_APP_ID_KEY}",
    )
    for root_hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for subkey in subkeys:
            try:
                with winreg.OpenKey(root_hive, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, "InstallLocation")
                    if isinstance(val, str) and val.strip():
                        cand = Path(val.strip().strip('"')).resolve()
                        if cand.is_dir():
                            return cand
            except OSError:
                continue
    return None


def detect_install_info() -> dict:
    """
    Nhận diện môi trường chạy hiện tại của Mod CLI:
      - `"installer"`: chạy từ bản cài đặt Inno Setup (`unins000.exe` hoặc khớp Registry `InstallLocation`).
      - `"portable"`: chạy từ bản đóng gói giải nén tay (`--onedir`).
      - `"dev"`: chạy trực tiếp từ mã nguồn (`python src/main.py` / `mod.cmd`).
    """
    app_root = get_app_root().resolve()
    registry_dir = _query_inno_install_location()

    if not is_frozen() and not is_packaged_mode():
        return {
            "mode": "dev",
            "app_root": app_root,
            "install_dir": registry_dir,
        }

    is_inno = (app_root / "unins000.exe").is_file() or (
        registry_dir is not None and registry_dir.resolve() == app_root
    )
    if is_inno:
        return {
            "mode": "installer",
            "app_root": app_root,
            "install_dir": app_root,
        }

    return {
        "mode": "portable",
        "app_root": app_root,
        "install_dir": app_root,
    }


def _build_http_headers(accept: str = "application/vnd.github+json") -> dict[str, str]:
    return {
        "Accept": accept,
        "User-Agent": f"ModCLI/{__version__} ({APP_REPO_URL})",
    }


def _fetch_latest_via_web_redirect(owner: str, repo: str) -> dict:
    """Fallback khi GitHub API bị rate limit (403/429): theo dõi redirect từ `/releases/latest`."""
    web_latest = f"https://github.com/{owner}/{repo}/releases/latest"
    resp = requests.get(
        web_latest,
        headers=_build_http_headers("text/html"),
        allow_redirects=True,
        timeout=REQUEST_TIMEOUT,
    )
    resp.raise_for_status()
    m = re.search(r"/releases/tag/([^/?#]+)", resp.url)
    if not m:
        raise RuntimeError(f"Không trích xuất được tag release từ URL chuyển hướng: {resp.url}")

    tag_name = m.group(1)
    ver = format_semver_core(tag_name)
    base_dl = f"https://github.com/{owner}/{repo}/releases/download/{tag_name}"
    setup_name = f"ModCLI-Setup-v{ver}.exe"
    portable_name = f"ModCLI-Portable-v{ver}-win64.zip"

    assets: dict[str, dict] = {}
    for fname in (setup_name, portable_name, "SHA256SUMS.txt"):
        url = f"{base_dl}/{fname}"
        try:
            head = requests.head(url, headers=_build_http_headers("*/*"), allow_redirects=True, timeout=REQUEST_TIMEOUT)
            if head.status_code < 400 or head.status_code in (403, 405):
                size_raw = head.headers.get("Content-Length", "0")
                size = int(size_raw) if size_raw.isdigit() else 0
                assets[fname] = {"name": fname, "url": url, "size": size, "digest": ""}
        except requests.RequestException:
            # Vẫn thêm fallback URL cho tệp tiêu chuẩn, sẽ xác thực khi GET
            assets[fname] = {"name": fname, "url": url, "size": 0, "digest": ""}

    return {
        "tag_name": tag_name,
        "version": ver,
        "name": f"Mod CLI {tag_name}",
        "url": resp.url,
        "published_at": "",
        "body": "",
        "assets": assets,
        "source": "github-web-fallback",
    }


def fetch_latest_release(owner: str = GITHUB_OWNER, repo: str = GITHUB_REPO) -> dict:
    """Lấy thông tin bản phát hành mới nhất từ GitHub Releases (API chính + fallback web redirect)."""
    api_url = f"https://api.github.com/repos/{owner}/{repo}/releases/latest"
    try:
        resp = requests.get(api_url, headers=_build_http_headers(), timeout=REQUEST_TIMEOUT)
        if resp.status_code in (403, 429):
            return _fetch_latest_via_web_redirect(owner, repo)
        if resp.status_code == 404:
            raise RuntimeError(f"Chưa tìm thấy bản phát hành nào trên GitHub ({owner}/{repo}).")
        resp.raise_for_status()
        payload = resp.json()
    except requests.RequestException as exc:
        raise RuntimeError(f"Không thể kết nối GitHub Releases ({api_url}): {exc}") from exc

    tag_name = str(payload.get("tag_name") or "").strip()
    if not tag_name:
        raise RuntimeError("Dữ liệu GitHub Release trả về thiếu `tag_name`.")

    ver = format_semver_core(tag_name)
    assets: dict[str, dict] = {}
    for raw_asset in payload.get("assets") or []:
        name = str(raw_asset.get("name") or "").strip()
        dl_url = str(raw_asset.get("browser_download_url") or "").strip()
        if not name or not dl_url:
            continue
        assets[name] = {
            "name": name,
            "url": dl_url,
            "size": int(raw_asset.get("size") or 0),
            "digest": str(raw_asset.get("digest") or "").strip(),
        }

    return {
        "tag_name": tag_name,
        "version": ver,
        "name": str(payload.get("name") or tag_name),
        "url": str(payload.get("html_url") or f"https://github.com/{owner}/{repo}/releases/tag/{tag_name}"),
        "published_at": str(payload.get("published_at") or ""),
        "body": str(payload.get("body") or ""),
        "assets": assets,
        "source": "github-api",
    }


def select_target_asset(release_info: dict, *, want_portable: bool) -> dict | None:
    """Chọn đúng asset `.exe` hoặc `.zip` từ danh sách assets của GitHub Release."""
    assets: dict[str, dict] = release_info.get("assets", {})
    ver = release_info["version"]

    if want_portable:
        exact = f"ModCLI-Portable-v{ver}-win64.zip"
        if exact in assets:
            return assets[exact]
        for name, meta in assets.items():
            low = name.lower()
            if low.endswith(".zip") and "portable" in low:
                return meta
        return None

    exact = f"ModCLI-Setup-v{ver}.exe"
    if exact in assets:
        return assets[exact]
    for name, meta in assets.items():
        low = name.lower()
        if low.endswith(".exe") and "setup" in low:
            return meta
    return None


def download_file_with_progress(url: str, dest_path: Path, expected_size: int = 0) -> None:
    """Tải tệp theo stream vào tệp `.part` với thanh tiến độ phần trăm trên console."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest_path.with_name(dest_path.name + ".part")
    if part_path.exists():
        part_path.unlink()

    try:
        with requests.get(
            url,
            headers=_build_http_headers("application/octet-stream"),
            stream=True,
            timeout=(REQUEST_TIMEOUT, 120),
            allow_redirects=True,
        ) as resp:
            resp.raise_for_status()
            header_len = resp.headers.get("Content-Length", "")
            total = int(header_len) if header_len.isdigit() else expected_size
            downloaded = 0

            with part_path.open("wb") as out_f:
                for chunk in resp.iter_content(chunk_size=64 * 1024):
                    if not chunk:
                        continue
                    out_f.write(chunk)
                    downloaded += len(chunk)
                    if total > 0:
                        pct = min(100.0, (downloaded * 100.0) / total)
                        dl_mb = downloaded / (1024 * 1024)
                        tot_mb = total / (1024 * 1024)
                        print(
                            f"\r  {CYAN_BOLD}⬇  Đang tải {dest_path.name}:{RESET} "
                            f"{GREEN_BOLD}{pct:5.1f}%{RESET} ({dl_mb:.2f}/{tot_mb:.2f} MB)",
                            end="",
                            flush=True,
                        )
                    else:
                        dl_mb = downloaded / (1024 * 1024)
                        print(
                            f"\r  {CYAN_BOLD}⬇  Đang tải {dest_path.name}:{RESET} {dl_mb:.2f} MB",
                            end="",
                            flush=True,
                        )
            print()
        part_path.replace(dest_path)
    except Exception:
        if part_path.exists():
            try:
                part_path.unlink()
            except OSError:
                pass
        raise


def _extract_zip_safely(zip_path: Path, dest_dir: Path) -> None:
    """Giải nén `.zip` vào `dest_dir` và chặn Zip Slip."""
    dest_root = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            member_name = member.filename.replace("\\", "/")
            if not member_name or member_name.startswith("/"):
                raise ValueError(f"Đường dẫn zip không hợp lệ: '{member.filename}'.")
            parts = [p for p in member_name.split("/") if p]
            if any(p == ".." for p in parts):
                raise ValueError(f"Phát hiện đường dẫn Zip Slip: '{member.filename}'.")
            target = (dest_root / Path(*parts)).resolve() if parts else dest_root
            if target != dest_root and dest_root not in target.parents:
                raise ValueError(f"Đường dẫn giải nén vượt khỏi phạm vi cho phép: '{member.filename}'.")
        zf.extractall(dest_root)


def launch_inno_installer(
    installer_path: Path,
    *,
    install_dir: Path | None,
    silent: bool = False,
) -> int:
    """
    Khởi chạy bộ cài Inno Setup ở tiến trình tách rời (`detached`) để `mod.exe` có thể thoát ngay
    và nhường quyền ghi đè tệp cho trình cài đặt. Trả về PID tiến trình đã mở.
    """
    args = ["/CLOSEAPPLICATIONS"]
    if silent:
        args.extend(["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART"])
    if install_dir is not None and install_dir.is_dir():
        args.append(f"/DIR={install_dir}")

    cmd = [str(installer_path), *args]
    creation_flags = 0
    if sys.platform.startswith("win"):
        creation_flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200) | getattr(
            subprocess, "DETACHED_PROCESS", 0x00000008
        )

    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(installer_path.parent),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creation_flags,
            close_fds=True,
        )
        return proc.pid
    except OSError as exc:
        # Fallback UAC (WinError 740 = Requires elevation)
        if getattr(exc, "winerror", None) == 740 and sys.platform.startswith("win"):
            ps_exe = shutil.which("powershell") or "powershell"
            ps_path = str(installer_path).replace("'", "''")
            ps_args = ", ".join("'" + a.replace("'", "''") + "'" for a in args)
            ps_script = (
                f"$p = Start-Process -FilePath '{ps_path}' -ArgumentList @({ps_args}) "
                f"-Verb RunAs -PassThru; if ($p) {{ Write-Output $p.Id }}"
            )
            proc = subprocess.run(
                [ps_exe, "-NoProfile", "-Command", ps_script],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            if proc.returncode == 0:
                pid_str = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else "0"
                return int(pid_str) if pid_str.isdigit() else 0
        raise


def _can_auto_replace_portable_dir(app_dir: Path) -> bool:
    """Chỉ cho phép tự cập nhật đè thư mục Portable nếu đúng là thư mục chứa `mod.exe` + `_internal`."""
    return (app_dir / "mod.exe").is_file() and (app_dir / "_internal").is_dir()


def launch_portable_self_updater(staged_app_dir: Path, target_app_dir: Path, work_dir: Path) -> int:
    """
    Tạo script PowerShell chạy tách rời đợi `mod.exe` hiện tại thoát hoàn toàn rồi chép đè
    các thành phần đã giải nén từ `ModCLI-Portable-*.zip` vào `target_app_dir`.
    """
    ps_exe = shutil.which("powershell") or "powershell"
    script_path = work_dir / "apply_portable_update.ps1"
    current_pid = os.getpid()

    ps_src = str(staged_app_dir).replace("'", "''")
    ps_dst = str(target_app_dir).replace("'", "''")
    ps_work = str(work_dir).replace("'", "''")

    script_content = (
        "$ErrorActionPreference = 'Stop'\n"
        f"$TargetPid = {current_pid}\n"
        f"$SrcDir = '{ps_src}'\n"
        f"$DstDir = '{ps_dst}'\n"
        f"$WorkDir = '{ps_work}'\n"
        "$LogPath = Join-Path $WorkDir 'portable-update.log'\n"
        "try {\n"
        "  $proc = Get-Process -Id $TargetPid -ErrorAction SilentlyContinue\n"
        "  if ($proc) { Wait-Process -Id $TargetPid -Timeout 15 -ErrorAction SilentlyContinue }\n"
        "  Start-Sleep -Milliseconds 350\n"
        "  $worker = Join-Path $DstDir 'modw.exe'\n"
        "  if (Test-Path $worker) { & $worker run lock-keyboard unlock 2>$null | Out-Null }\n"
        "  Copy-Item -Path (Join-Path $SrcDir '*') -Destination $DstDir -Recurse -Force\n"
        "  \"Update completed at $(Get-Date -Format o)\" | Set-Content -Path $LogPath -Encoding UTF8\n"
        "} catch {\n"
        "  \"Update failed: $($_.Exception.Message)\" | Set-Content -Path $LogPath -Encoding UTF8\n"
        "}\n"
    )
    script_path.write_text(script_content, encoding="utf-8", newline="\n")

    creation_flags = 0
    if sys.platform.startswith("win"):
        creation_flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200) | getattr(
            subprocess, "DETACHED_PROCESS", 0x00000008
        )

    proc = subprocess.Popen(
        [ps_exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_path)],
        cwd=str(work_dir),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creation_flags,
        close_fds=True,
    )
    return proc.pid


def _render_notes_preview(body: str, max_lines: int = 8) -> list[str]:
    lines = [line.rstrip() for line in (body or "").splitlines() if line.strip()]
    if not lines:
        return []
    preview = lines[:max_lines]
    if len(lines) > max_lines:
        preview.append("...")
    return preview


def run_update(args: argparse.Namespace) -> int:
    install_info = detect_install_info()
    mode = install_info["mode"]
    current_ver = format_semver_core(__version__)

    print(f"\n{CYAN_BOLD}🔄 MOD CLI UPDATE (Hiện tại: v{current_ver} | Chế độ: {mode}){RESET}")
    print(f"{GRAY}{'─' * 74}{RESET}")
    print(f"  {GRAY}Đang kiểm tra bản phát hành mới nhất tại {APP_REPO_URL}/releases ...{RESET}")

    try:
        release_info = fetch_latest_release()
    except Exception as exc:
        print(f"{RED_BOLD}❌ Không thể kiểm tra cập nhật:{RESET} {exc}\n")
        return 1

    latest_ver = release_info["version"]
    latest_tag = release_info["tag_name"]
    has_update = is_newer_version(latest_ver, current_ver)

    print(f"  • Phiên bản hiện tại : {WHITE}v{current_ver}{RESET}")
    print(f"  • Mới nhất trên GitHub: {GREEN_BOLD if has_update else WHITE}{latest_tag}{RESET}")
    print(f"  • Liên kết Release   : {CYAN_BOLD}{release_info['url']}{RESET}")
    if release_info.get("published_at"):
        print(f"  • Thời gian phát hành: {GRAY}{release_info['published_at']}{RESET}")

    notes_lines = _render_notes_preview(release_info.get("body", ""))
    if notes_lines:
        print(f"\n{YELLOW}📋 Tóm tắt thay đổi ({latest_tag}):{RESET}")
        for ln in notes_lines:
            print(f"   {GRAY}{ln}{RESET}")

    if not has_update and not args.force:
        print(f"\n{GREEN_BOLD}✅ Bạn đang sử dụng phiên bản Mod CLI mới nhất (v{current_ver})!{RESET}\n")
        return 0

    if not has_update and args.force:
        print(f"\n{YELLOW}⚠️  Bạn đã ở phiên bản mới nhất nhưng vẫn tiếp tục do có cờ `--force`.{RESET}")

    want_portable = bool(args.portable or (not args.installer and mode == "portable"))
    target_asset = select_target_asset(release_info, want_portable=want_portable)
    checksum_asset = release_info.get("assets", {}).get("SHA256SUMS.txt")

    if target_asset is None:
        kind_name = "Portable (.zip)" if want_portable else "Installer (.exe)"
        print(
            f"\n{RED_BOLD}❌ Bản phát hành {latest_tag} không chứa asset `{kind_name}` phù hợp.{RESET}\n"
            f"   Hãy kiểm tra trực tiếp tại: {release_info['url']}\n"
        )
        return 1

    if checksum_asset is None:
        print(
            f"\n{RED_BOLD}❌ Bản phát hành {latest_tag} thiếu tệp kiểm chứng `SHA256SUMS.txt`.{RESET}\n"
            f"   Từ chối tải & cài đặt vì lý do toàn vẹn tệp. Xem thủ công tại: {release_info['url']}\n"
        )
        return 1

    size_mb = f" ({target_asset['size'] / (1024 * 1024):.2f} MB)" if target_asset.get("size") else ""
    print(f"  • Gói sẽ tải         : {WHITE}{target_asset['name']}{size_mb}{RESET}")

    if args.check:
        if has_update:
            print(f"\n{YELLOW}💡 Có bản mới {latest_tag}! Chạy `mod update` để tải, xác thực SHA-256 và cập nhật ngay.{RESET}\n")
        return 0

    if mode == "dev" and not args.installer and not args.portable and not args.yes:
        print(
            f"\n{YELLOW}ℹ️  Bạn đang chạy Mod CLI từ mã nguồn (Dev Mode) tại `{install_info['app_root']}`.{RESET}\n"
            f"   Để cập nhật mã nguồn phát triển, thông thường dùng `git pull`.\n"
            f"   Nếu vẫn tiếp tục, tool sẽ tải và chạy `{target_asset['name']}` cho bản cài đặt Windows."
        )

    if not args.yes:
        try:
            ans = input(
                f"\n{YELLOW_BOLD}👉 Tải `{target_asset['name']}`, kiểm tra SHA256SUMS.txt và cập nhật lên {latest_tag}? [Y/n]: {RESET}"
            ).strip().lower()
        except (KeyboardInterrupt, EOFError):
            print("\n>>> Đã hủy cập nhật.")
            return 0
        if ans not in ("", "y", "yes"):
            print(f"{YELLOW}>>> Đã hủy thao tác cập nhật.{RESET}\n")
            return 0

    if args.download_dir:
        update_dir = Path(os.path.expandvars(os.path.expanduser(args.download_dir))).resolve()
    else:
        update_dir = (Path(tempfile.gettempdir()) / "ModCLI-Updates" / latest_tag).resolve()
    update_dir.mkdir(parents=True, exist_ok=True)

    checksum_path = update_dir / "SHA256SUMS.txt"
    asset_path = update_dir / target_asset["name"]

    # 1. Tải và parse SHA256SUMS.txt trước
    print(f"\n{CYAN_BOLD}▸ Bước 1/3: Tải & đọc `SHA256SUMS.txt`{RESET}")
    try:
        resp_sums = requests.get(
            checksum_asset["url"],
            headers=_build_http_headers("text/plain"),
            timeout=REQUEST_TIMEOUT,
            allow_redirects=True,
        )
        resp_sums.raise_for_status()
        sums_text = resp_sums.text
        checksum_path.write_text(sums_text, encoding="utf-8", newline="\n")
    except Exception as exc:
        print(f"{RED_BOLD}❌ Không tải được `SHA256SUMS.txt`:{RESET} {exc}\n")
        return 1

    parsed_sums = parse_sha256sums(sums_text)
    expected_sha = parsed_sums.get(target_asset["name"])
    if not expected_sha:
        print(
            f"{RED_BOLD}❌ Không tìm thấy mã băm của `{target_asset['name']}` bên trong `SHA256SUMS.txt`.{RESET}\n"
        )
        return 1
    print(f"  {GREEN}[OK]{RESET} SHA-256 kỳ vọng : {GRAY}{expected_sha}{RESET}")

    # 2. Tải gói cài đặt + đối chiếu SHA-256
    print(f"\n{CYAN_BOLD}▸ Bước 2/3: Tải {target_asset['name']} & kiểm chứng SHA-256{RESET}")
    try:
        download_file_with_progress(
            target_asset["url"],
            asset_path,
            expected_size=int(target_asset.get("size") or 0),
        )
    except Exception as exc:
        print(f"{RED_BOLD}❌ Tải tệp thất bại:{RESET} {exc}\n")
        return 1

    actual_sha = compute_file_sha256(asset_path)
    if actual_sha != expected_sha:
        try:
            asset_path.unlink(missing_ok=True)
        except OSError:
            pass
        print(
            f"{RED_BOLD}❌ CẢNH BÁO BẢO MẬT: SHA-256 không khớp với `SHA256SUMS.txt`!{RESET}\n"
            f"   • Kỳ vọng : {expected_sha}\n"
            f"   • Thực tế : {actual_sha}\n"
            f"   Đã tự động xóa tệp tải lỗi `{asset_path.name}` để đảm bảo an toàn.\n"
        )
        return 1
    print(f"  {GREEN}[OK]{RESET} Đối chiếu SHA-256 khớp hoàn toàn: {GREEN_BOLD}{actual_sha}{RESET}")

    # 3. Khởi chạy trình cập nhật phù hợp
    print(f"\n{CYAN_BOLD}▸ Bước 3/3: Khởi chạy trình cập nhật{RESET}")
    if not want_portable:
        try:
            pid = launch_inno_installer(
                asset_path,
                install_dir=install_info.get("install_dir"),
                silent=bool(args.silent),
            )
        except Exception as exc:
            print(
                f"{RED_BOLD}❌ Không thể khởi chạy bộ cài `{asset_path}`:{RESET} {exc}\n"
                f"{YELLOW}💡 Bạn có thể mở chạy thủ công tệp vừa tải tại: `{asset_path}`{RESET}\n"
            )
            return 1

        print(f"{GREEN_BOLD}🚀 Đã khởi chạy trình cài đặt Mod CLI {latest_tag} (PID {pid}).{RESET}")
        print(f"{GRAY}   Tệp cài đặt : {asset_path}{RESET}")
        print(f"{YELLOW}💡 Tiến trình `mod` hiện tại sẽ thoát ngay để nhường bộ cài ghi đè tệp mới.{RESET}\n")
        return 0

    # Chế độ Portable (.zip)
    staged_dir = update_dir / "staged"
    if staged_dir.exists():
        shutil.rmtree(staged_dir, ignore_errors=True)
    staged_dir.mkdir(parents=True, exist_ok=True)

    try:
        _extract_zip_safely(asset_path, staged_dir)
    except Exception as exc:
        print(f"{RED_BOLD}❌ Lỗi giải nén bản Portable `.zip`:{RESET} {exc}\n")
        return 1

    staged_app_dir = staged_dir / "ModCLI" if (staged_dir / "ModCLI" / "mod.exe").is_file() else staged_dir
    target_app_dir: Path | None = install_info.get("install_dir")

    if (
        mode == "portable"
        and sys.platform.startswith("win")
        and target_app_dir is not None
        and _can_auto_replace_portable_dir(target_app_dir)
        and (staged_app_dir / "mod.exe").is_file()
    ):
        try:
            pid = launch_portable_self_updater(staged_app_dir, target_app_dir, update_dir)
            print(f"{GREEN_BOLD}🚀 Đã kích hoạt cập nhật Portable {latest_tag} vào `{target_app_dir}` (PID {pid}).{RESET}")
            print(f"{YELLOW}💡 Vui lòng chờ vài giây sau khi `mod` thoát để hoàn tất chép đè tệp mới.{RESET}\n")
            return 0
        except Exception as exc:
            print(f"{YELLOW}⚠️  Không thể chạy script cập nhật tự động: {exc}{RESET}")

    print(f"{GREEN_BOLD}✅ Đã tải, giải nén và xác thực SHA-256 bản Portable {latest_tag}!{RESET}")
    print(f"  • Tệp .zip   : {WHITE}{asset_path}{RESET}")
    print(f"  • Đã giải nén: {WHITE}{staged_app_dir}{RESET}")
    print(f"{YELLOW}💡 Hãy đóng `mod` rồi chép đè nội dung từ `{staged_app_dir}` vào thư mục Portable của bạn.{RESET}\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return run_update(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n\n>>> Tiến trình cập nhật đã bị hủy bởi người dùng (KeyboardInterrupt).")
        sys.exit(0)
