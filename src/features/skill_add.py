#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
skill_add.py - Phân tích và thêm 1 hoặc nhiều AI Skill từ thư mục, tệp .zip hoặc tệp .rar
vào kho lưu trữ tập trung SKILLS_FOLDER_PATH:
  mod skill add <folder_path | zip_path | rar_path> [--category <category_folder>]

Logic nhận diện thư mục Skill đồng nhất với các lệnh `mod skill` khác (tìm tệp `SKILL.md` trực tiếp).
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from colorama import init, Fore, Style

# Cấu hình UTF-8 cho Windows Console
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

init(autoreset=True)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from configs.paths import SKILLS_FOLDER_PATH  # noqa: E402
from features.skill_import import (  # noqa: E402
    COPY_IGNORE_PATTERNS,
    build_repo_skill_index,
    import_single_skill,
    resolve_to_folder,
)
from features.skill_list import get_skill_info  # noqa: E402
from features.skill_set import (  # noqa: E402
    get_skill_invocation_state,
    has_direct_skill_file,
    list_skill_folders,
)

SUPPORTED_ARCHIVE_EXTENSIONS = frozenset({".zip", ".rar"})
IGNORE_TOP_DIRS = frozenset(
    {
        ".git",
        ".github",
        ".vscode",
        ".idea",
        "node_modules",
        ".venv",
        "venv",
        "__pycache__",
        "dist",
        "build",
    }
)
INVALID_DIR_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def normalize_input_path(raw_path: str) -> Path:
    """Chuẩn hóa đường dẫn người dùng truyền vào (gỡ ngoặc kép, mở rộng `~` và biến môi trường)."""
    cleaned = raw_path.strip().strip('"').strip("'").strip()
    expanded = os.path.expandvars(os.path.expanduser(cleaned))
    return Path(expanded).resolve()


def sanitize_skill_dirname(raw_name: str, fallback: str = "unnamed-skill") -> str:
    """Làm sạch tên thư mục skill hợp lệ trên Windows/POSIX."""
    cleaned = INVALID_DIR_CHARS_RE.sub("-", (raw_name or "").strip()).strip(". ")
    return cleaned or fallback


def validate_new_category_name(raw_name: str) -> str:
    """Kiểm tra tính hợp lệ của tên thư mục category mới (chỉ 1 cấp thư mục)."""
    cleaned = raw_name.strip().strip('"').strip("'")
    if not cleaned:
        raise ValueError("Tên thư mục category không được để trống.")
    if cleaned in (".", ".."):
        raise ValueError(f"Tên thư mục category không hợp lệ: '{cleaned}'.")
    if cleaned.startswith("."):
        raise ValueError("Không đặt tên thư mục category bắt đầu bằng dấu chấm (`.`).")
    if "/" in cleaned or "\\" in cleaned or INVALID_DIR_CHARS_RE.search(cleaned):
        raise ValueError(
            f"Tên thư mục category '{cleaned}' chứa ký tự không hợp lệ hoặc dấu phân cách đường dẫn."
        )
    if cleaned.rstrip(".").lower() in ("con", "prn", "aux", "nul"):
        raise ValueError(f"Tên thư mục category '{cleaned}' trùng tên thiết bị dành riêng của Windows.")
    return cleaned


def get_available_categories(base_path: str) -> list[str]:
    """
    Liệt kê các thư mục con cấp 1 đóng vai trò category trong `SKILLS_FOLDER_PATH`.
    Bỏ qua thư mục ẩn, thư mục hệ thống và thư mục chứa trực tiếp `SKILL.md`.
    """
    root = Path(base_path)
    if not root.is_dir():
        return []

    categories: list[str] = []
    for item in root.iterdir():
        if not item.is_dir():
            continue
        name_lower = item.name.lower()
        if item.name.startswith(".") or name_lower in IGNORE_TOP_DIRS:
            continue
        if has_direct_skill_file(str(item)):
            continue
        categories.append(item.name)

    return sorted(categories, key=str.lower)


def resolve_existing_category(raw_val: str, categories: list[str]) -> str | None:
    """Khớp tên category theo tên đầy đủ (case-insensitive) hoặc gõ tắt bỏ hậu tố `-skill`."""
    return resolve_to_folder(raw_val, categories)


def extract_zip_safely(zip_path: Path, dest_dir: Path) -> None:
    """Giải nén tệp `.zip` vào `dest_dir` kèm kiểm tra chống Zip Slip (path traversal)."""
    if not zipfile.is_zipfile(zip_path):
        raise ValueError(f"Tệp `{zip_path}` không phải là tệp nén `.zip` hợp lệ hoặc đã bị hỏng.")

    dest_root = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            member_name = member.filename.replace("\\", "/")
            if not member_name or member_name.startswith("/"):
                raise ValueError(f"Phát hiện đường dẫn không an toàn trong tệp zip: '{member.filename}'.")
            parts = [p for p in member_name.split("/") if p]
            if any(p == ".." for p in parts):
                raise ValueError(f"Phát hiện đường dẫn thoát thư mục (Zip Slip) trong tệp zip: '{member.filename}'.")
            target_path = (dest_root / Path(*parts)).resolve() if parts else dest_root
            if target_path != dest_root and dest_root not in target_path.parents:
                raise ValueError(f"Đường dẫn giải nén vượt khỏi thư mục đích: '{member.filename}'.")

        zf.extractall(dest_root)


def find_rar_extractors() -> list[tuple[str, list[str]]]:
    """
    Tìm danh sách công cụ giải nén `.rar` sẵn có trên hệ thống theo thứ tự ưu tiên:
    `UnRAR` -> `WinRAR` -> `7-Zip` -> `tar` (`bsdtar` trên Windows 10/11).
    """
    extractors: list[tuple[str, list[str]]] = []
    seen_paths: set[str] = set()

    def _add_candidate(kind: str, path_str: str | None) -> None:
        if not path_str:
            return
        resolved = str(Path(path_str).resolve())
        norm = resolved.lower()
        if norm in seen_paths or not Path(resolved).is_file():
            return
        seen_paths.add(norm)
        extractors.append((kind, [resolved]))

    prog_files = os.environ.get("ProgramFiles", "")
    prog_x86 = os.environ.get("ProgramFiles(x86)", "")
    local_app = os.environ.get("LOCALAPPDATA", "")

    _add_candidate("unrar", shutil.which("UnRAR.exe") or shutil.which("unrar"))
    for base in (prog_files, prog_x86, local_app):
        if base:
            _add_candidate("unrar", str(Path(base) / "WinRAR" / "UnRAR.exe"))

    _add_candidate("winrar", shutil.which("WinRAR.exe") or shutil.which("winrar"))
    for base in (prog_files, prog_x86, local_app):
        if base:
            _add_candidate("winrar", str(Path(base) / "WinRAR" / "WinRAR.exe"))

    _add_candidate("7z", shutil.which("7z.exe") or shutil.which("7z") or shutil.which("7za"))
    for base in (prog_files, prog_x86, local_app):
        if base:
            _add_candidate("7z", str(Path(base) / "7-Zip" / "7z.exe"))

    _add_candidate("tar", shutil.which("tar.exe") or shutil.which("tar"))
    return extractors


def extract_rar_safely(rar_path: Path, dest_dir: Path) -> None:
    """Giải nén tệp `.rar` vào `dest_dir` bằng chuỗi fallback `UnRAR` -> `WinRAR` -> `7-Zip` -> `bsdtar`."""
    extractors = find_rar_extractors()
    if not extractors:
        raise RuntimeError(
            "Không tìm thấy công cụ giải nén `.rar` (UnRAR, WinRAR, 7-Zip hoặc tar) trên máy.\n"
            "💡 Hãy cài đặt WinRAR hoặc 7-Zip, hoặc giải nén tệp `.rar` ra thư mục / `.zip` rồi chạy lại `mod skill add`."
        )

    errors: list[str] = []
    dest_str = str(dest_dir.resolve())
    rar_str = str(rar_path.resolve())

    for kind, base_cmd in extractors:
        exe = base_cmd[0]
        if kind == "unrar":
            cmd = [exe, "x", "-o+", "-y", "-idq", rar_str, dest_str]
        elif kind == "winrar":
            cmd = [exe, "x", "-o+", "-y", "-ibck", rar_str, dest_str]
        elif kind == "7z":
            cmd = [exe, "x", "-y", f"-o{dest_str}", rar_str]
        else:
            cmd = [exe, "-xf", rar_str, "-C", dest_str]

        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )
            if proc.returncode == 0 and any(dest_dir.iterdir()):
                return
            detail = (proc.stderr or proc.stdout).strip() or f"exit code {proc.returncode}"
            errors.append(f"{Path(exe).name}: {detail}")
        except Exception as exc:
            errors.append(f"{Path(exe).name}: {exc}")

    raise RuntimeError(
        f"Không thể giải nén tệp `.rar` (`{rar_path.name}`).\n"
        f"   Chi tiết từ công cụ thử nghiệm: {' | '.join(errors)}\n"
        "💡 Nếu tệp sử dụng RAR5 hoặc đặt mật khẩu, hãy cài WinRAR/UnRAR hoặc 7-Zip, hoặc giải nén trước ra thư mục rồi truyền thư mục vào `mod skill add`."
    )


def discover_skills_in_source(scan_root: Path, source_path: Path, source_kind: str) -> list[dict]:
    """
    Phân tích `scan_root` để tìm toàn bộ thư mục Skill hợp lệ (chứa tệp con trực tiếp `SKILL.md`).
    Hỗ trợ cả trường hợp bản thân `scan_root` là 1 skill hoặc chứa nhiều skill ở nhiều cấp thư mục.
    """
    discovered: list[dict] = []

    if has_direct_skill_file(str(scan_root)):
        info = get_skill_info(str(scan_root))
        invo_state = get_skill_invocation_state(str(scan_root))
        if source_kind == "folder":
            dirname = scan_root.name
        else:
            candidate_name = info.get("name") or source_path.stem
            dirname = sanitize_skill_dirname(str(candidate_name), fallback=sanitize_skill_dirname(source_path.stem))
        discovered.append(
            {
                "rel_source": ".",
                "src_dir": str(scan_root),
                "skill_dirname": dirname,
                "name": info.get("name") or dirname,
                "description": info.get("description") or "",
                "invocation_label": info.get("invocation_label") or "",
                "invo_state": invo_state,
            }
        )
        return discovered

    rel_paths = list_skill_folders(str(scan_root))
    for rel_path in rel_paths:
        src_dir = os.path.join(str(scan_root), *rel_path.split("/"))
        info = get_skill_info(src_dir)
        invo_state = get_skill_invocation_state(src_dir)
        dirname = os.path.basename(rel_path)
        discovered.append(
            {
                "rel_source": rel_path,
                "src_dir": src_dir,
                "skill_dirname": dirname,
                "name": info.get("name") or dirname,
                "description": info.get("description") or "",
                "invocation_label": info.get("invocation_label") or "",
                "invo_state": invo_state,
            }
        )

    return discovered


def parse_args(argv: list[str]) -> tuple[str, str | None]:
    """
    Phân tích tham số dòng lệnh:
      `<source_path> [--category <folder>]`
    """
    source_raw: str | None = None
    category_raw: str | None = None
    positionals: list[str] = []

    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in ("--category", "--cat"):
            if i + 1 >= len(argv) or not argv[i + 1].strip():
                raise ValueError(f"Thiếu tên thư mục category sau cờ `{arg}`.")
            category_raw = argv[i + 1].strip()
            i += 2
        elif arg.startswith(("--category=", "--cat=")):
            category_raw = arg.split("=", 1)[1].strip()
            if not category_raw:
                raise ValueError("Tên thư mục category không được để trống.")
            i += 1
        elif arg.startswith("-"):
            raise ValueError(
                f"Cờ không hợp lệ: `{arg}`.\n"
                "💡 Cú pháp: mod skill add <folder | zip | rar> [--category <category_folder>]"
            )
        else:
            positionals.append(arg)
            i += 1

    if not positionals:
        raise ValueError(
            "Thiếu đường dẫn nguồn (<folder_path | zip_path | rar_path>).\n"
            "💡 Cú pháp: mod skill add <folder | zip | rar> [--category <category_folder>]"
        )
    if len(positionals) > 1:
        raise ValueError(
            f"Chỉ chấp nhận 1 đường dẫn nguồn; phát hiện dư tham số: {' '.join(positionals[1:])}.\n"
            "💡 Nếu đường dẫn có khoảng trắng, hãy bọc trong dấu ngoặc kép \"...\"."
        )

    source_raw = positionals[0]
    return source_raw, category_raw


def validate_and_classify_source(source_raw: str) -> tuple[Path, str]:
    """Kiểm tra `source_raw` tồn tại và thuộc đúng 1 trong 3 loại: folder, `.zip`, hoặc `.rar`."""
    source_path = normalize_input_path(source_raw)
    if not source_path.exists():
        raise FileNotFoundError(f"Đường dẫn nguồn không tồn tại: `{source_path}`.")

    if source_path.is_dir():
        return source_path, "folder"

    if source_path.is_file():
        ext = source_path.suffix.lower()
        if ext == ".zip":
            return source_path, "zip"
        if ext == ".rar":
            return source_path, "rar"
        raise ValueError(
            f"Định dạng tệp không được hỗ trợ (`{ext or 'không có phần mở rộng'}`): `{source_path.name}`.\n"
            "💡 Lệnh `mod skill add` chỉ chấp nhận: thư mục, tệp `.zip` hoặc tệp `.rar`."
        )

    raise ValueError(f"Đường dẫn không phải thư mục hay tệp tin hợp lệ: `{source_path}`.")


def _prompt_create_category_dir(skills_root: str, raw_name: str | None = None) -> str | None:
    """Hỏi (nếu chưa nhập tên) và tạo mới thư mục category cấp 1 trong `SKILLS_FOLDER_PATH`."""
    candidate = raw_name
    if candidate is None:
        try:
            candidate = input(
                f"{Fore.YELLOW}📁 Nhập tên thư mục category mới (vd: custom-skill, hoặc Enter để quay lại): {Style.RESET_ALL}"
            ).strip()
        except (KeyboardInterrupt, EOFError):
            print("\n>>> Đã hủy thao tác.")
            sys.exit(0)
        if not candidate:
            return None

    try:
        clean_name = validate_new_category_name(candidate)
    except ValueError as exc:
        print(f"{Fore.RED}❌ {exc}{Style.RESET_ALL}")
        return None

    cat_path = Path(skills_root) / clean_name
    if cat_path.is_file():
        print(f"{Fore.RED}❌ Đã có tệp tin trùng tên tại `{cat_path}`.{Style.RESET_ALL}")
        return None
    cat_path.mkdir(parents=True, exist_ok=True)
    print(f"{Fore.GREEN}📁 Đã tạo thư mục category mới:{Style.RESET_ALL} {clean_name}")
    return clean_name


def _prompt_category_selection_menu(
    title: str,
    categories: list[str],
    skills_root: str,
    *,
    allow_apply_remaining: bool = False,
    remaining_count: int = 1,
    allow_skip: bool = True,
) -> tuple[str, str | None]:
    """
    Menu chọn thư mục category.
    Trả về `(action, category_name)`:
      - `("select", cat_name)`: chọn category cho skill hiện tại
      - `("apply_all", cat_name)`: áp dụng category cho tất cả skill còn lại
      - `("skip", None)`: bỏ qua skill hiện tại
    Thoát `sys.exit(0)` nếu user chọn hủy (`q`).
    """
    while True:
        print(f"\n{Fore.CYAN}{Style.BRIGHT}{title}{Style.RESET_ALL}")
        if categories:
            for idx, cat in enumerate(categories, 1):
                shortcut = f" {Fore.LIGHTBLACK_EX}(gõ tắt: {cat[:-6]}){Style.RESET_ALL}" if cat.lower().endswith("-skill") and len(cat) > 6 else ""
                print(f"  {Fore.GREEN}[{idx}]{Style.RESET_ALL} {cat}{shortcut}")
        else:
            print(f"  {Fore.YELLOW}(Kho `{skills_root}` hiện chưa có thư mục category nào){Style.RESET_ALL}")

        print(f"  {Fore.GREEN}[n]{Style.RESET_ALL} Tạo thư mục category mới")
        if allow_apply_remaining and remaining_count > 1:
            print(f"  {Fore.GREEN}[a]{Style.RESET_ALL} Đặt TẤT CẢ {remaining_count} skill còn lại vào cùng 1 category")
        if allow_skip:
            print(f"  {Fore.GREEN}[s]{Style.RESET_ALL} Bỏ qua skill này")
        print(f"  {Fore.GREEN}[q]{Style.RESET_ALL} Hủy thao tác")

        prompt_parts = []
        if categories:
            prompt_parts.append(f"số (1-{len(categories)}) hoặc tên")
        prompt_parts.append("'n' tạo mới")
        if allow_apply_remaining and remaining_count > 1:
            prompt_parts.append("'a' tất cả")
        if allow_skip:
            prompt_parts.append("'s' bỏ qua")
        prompt_parts.append("'q' hủy")

        try:
            raw = input(f"Chọn ({', '.join(prompt_parts)}): ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\n>>> Đã hủy thao tác an toàn.")
            sys.exit(0)

        low = raw.lower()
        if not raw:
            if len(categories) == 1 and not allow_apply_remaining:
                return "select", categories[0]
            print(f"{Fore.YELLOW}⚠️  Vui lòng chọn số thứ tự, gõ tên category, hoặc nhập 'q' để hủy.{Style.RESET_ALL}")
            continue

        if low in ("q", "quit", "exit"):
            print(">>> Đã hủy thao tác an toàn.")
            sys.exit(0)

        if allow_skip and low in ("s", "skip"):
            return "skip", None

        if allow_apply_remaining and remaining_count > 1 and low in ("a", "all"):
            _, chosen_all = _prompt_category_selection_menu(
                f"📁 Chọn 1 thư mục category chung cho cả {remaining_count} skill còn lại:",
                categories,
                skills_root,
                allow_apply_remaining=False,
                remaining_count=1,
                allow_skip=False,
            )
            if chosen_all:
                return "apply_all", chosen_all
            continue

        if low in ("n", "new", "+"):
            created = _prompt_create_category_dir(skills_root)
            if created:
                if created not in categories:
                    categories.append(created)
                    categories.sort(key=str.lower)
                return "select", created
            continue

        if raw.isdigit():
            idx = int(raw)
            if 1 <= idx <= len(categories):
                return "select", categories[idx - 1]
            print(f"{Fore.RED}⚠️  Số thứ tự '{raw}' nằm ngoài phạm vi hợp lệ (1-{len(categories)}).{Style.RESET_ALL}")
            continue

        matched = resolve_existing_category(raw, categories)
        if matched:
            return "select", matched

        print(f"{Fore.YELLOW}⚠️  Category '{raw}' chưa có trong `{skills_root}`.{Style.RESET_ALL}")
        try:
            mk = input(f"   Bạn có muốn tạo thư mục category mới '{raw}' không? [y/N]: ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print("\n>>> Đã hủy thao tác.")
            sys.exit(0)
        if mk in ("y", "yes"):
            created = _prompt_create_category_dir(skills_root, raw)
            if created:
                if created not in categories:
                    categories.append(created)
                    categories.sort(key=str.lower)
                return "select", created


def _resolve_forced_category(raw_category: str, categories: list[str], skills_root: str) -> str:
    """Giải quyết cờ `--category`: khớp category sẵn có hoặc hỏi tạo mới nếu chưa tồn tại."""
    matched = resolve_existing_category(raw_category, categories)
    if matched:
        return matched

    try:
        clean_name = validate_new_category_name(raw_category)
    except ValueError as exc:
        print(f"{Fore.RED}❌ Lỗi giá trị `--category`: {exc}{Style.RESET_ALL}")
        sys.exit(1)

    cat_path = Path(skills_root) / clean_name
    if cat_path.is_dir():
        return clean_name
    if cat_path.is_file():
        print(f"{Fore.RED}❌ Đã có tệp tin trùng tên với category tại `{cat_path}`.{Style.RESET_ALL}")
        sys.exit(1)

    print(f"\n{Fore.YELLOW}⚠️  Thư mục category `{clean_name}` chưa tồn tại trong `{skills_root}`.{Style.RESET_ALL}")
    if categories:
        hint = ", ".join(categories)
        print(f"{Fore.LIGHTBLACK_EX}   (Các category đang có: {hint}){Style.RESET_ALL}")

    try:
        ans = input(f"   Tạo mới thư mục category `{clean_name}` và thêm toàn bộ skill vào đây? [y/N]: ").strip().lower()
    except (KeyboardInterrupt, EOFError):
        print("\n>>> Đã hủy thao tác.")
        sys.exit(0)

    if ans not in ("y", "yes"):
        print(">>> Đã hủy thao tác an toàn.")
        sys.exit(0)

    cat_path.mkdir(parents=True, exist_ok=True)
    print(f"{Fore.GREEN}📁 Đã tạo thư mục category mới:{Style.RESET_ALL} {clean_name}")
    if clean_name not in categories:
        categories.append(clean_name)
        categories.sort(key=str.lower)
    return clean_name


def print_discovered_skills(
    discovered: list[dict],
    source_path: Path,
    source_kind: str,
    repo_index: dict[str, list[str]],
) -> None:
    """In bảng danh sách toàn bộ Skill hợp lệ vừa phân tích từ nguồn."""
    kind_lbl = {"folder": "Thư mục", "zip": "Tệp nén ZIP", "rar": "Tệp nén RAR"}[source_kind]
    print(f"\n{Fore.CYAN}{Style.BRIGHT}=== PHÂN TÍCH NGUỒN SKILL (MOD SKILL ADD) ==={Style.RESET_ALL}")
    print(f"  • Nguồn ({kind_lbl}) : {Fore.WHITE}{source_path}{Style.RESET_ALL}")
    print(f"  • Kho đích         : {Fore.CYAN}{SKILLS_FOLDER_PATH}{Style.RESET_ALL}")
    print(f"  • Tìm thấy         : {Fore.GREEN}{Style.BRIGHT}{len(discovered)} skill hợp lệ{Style.RESET_ALL} (có tệp `SKILL.md`)")
    print("─" * 78)

    for idx, item in enumerate(discovered, 1):
        dirname = item["skill_dirname"]
        meta_name = item["name"]
        invo_lbl = item["invocation_label"]
        rel_src = item["rel_source"]
        existing_rels = repo_index.get(dirname.lower(), [])
        repo_badge = ""
        if existing_rels:
            cats = ", ".join(os.path.dirname(r) or r for r in existing_rels)
            repo_badge = f" {Fore.YELLOW}(Đã có ở: {cats}){Style.RESET_ALL}"

        display_name = dirname if meta_name == dirname else f"{dirname} ({meta_name})"
        print(f"  {Fore.GREEN}[{idx:2d}]{Style.RESET_ALL} {Fore.WHITE}{Style.BRIGHT}{display_name:<40}{Style.RESET_ALL} {invo_lbl}{repo_badge}")
        if rel_src != "." and rel_src != dirname:
            print(f"       {Fore.LIGHTBLACK_EX}└─ Vị trí nguồn: {rel_src}{Style.RESET_ALL}")
        if item["description"]:
            desc = item["description"]
            if len(desc) > 100:
                desc = desc[:97] + "..."
            print(f"       {Fore.LIGHTBLACK_EX}   Mô tả: {desc}{Style.RESET_ALL}")

    print("─" * 78)


def main(argv: list[str] | None = None) -> None:
    raw_argv = sys.argv[1:] if argv is None else argv
    if not raw_argv or raw_argv[0].lower() != "add":
        print(f"{Fore.RED}❌ Lỗi: Action không hợp lệ cho skill_add.py.{Style.RESET_ALL}")
        sys.exit(1)

    if not SKILLS_FOLDER_PATH:
        print(f"{Fore.RED}❌ Lỗi: Chưa cấu hình `skills_dir` (`SKILLS_FOLDER_PATH`) trong `setup-config.json`.{Style.RESET_ALL}")
        print('💡 Chạy: `mod setup-config set skills_dir "<duong_dan_kho_skills>" --mkdir` hoặc `mod setup-config`.')
        sys.exit(1)

    if not os.path.isdir(SKILLS_FOLDER_PATH):
        print(f"{Fore.RED}❌ Lỗi: Kho lưu trữ AI Skills không tồn tại: {SKILLS_FOLDER_PATH}{Style.RESET_ALL}")
        print(f'💡 Chạy `mod setup-config set skills_dir "{SKILLS_FOLDER_PATH}" --mkdir` để tạo kho lưu trữ.')
        sys.exit(1)

    try:
        source_raw, raw_category = parse_args(raw_argv[1:])
        source_path, source_kind = validate_and_classify_source(source_raw)
    except (ValueError, FileNotFoundError) as exc:
        print(f"{Fore.RED}❌ Lỗi: {exc}{Style.RESET_ALL}")
        sys.exit(1)

    temp_ctx = tempfile.TemporaryDirectory(prefix="mod_skill_add_") if source_kind in ("zip", "rar") else None
    try:
        if temp_ctx is not None:
            extract_dir = Path(temp_ctx.name)
            print(f"\n{Fore.LIGHTBLACK_EX}>>> Đang giải nén {source_kind.upper()} tạm thời để phân tích `SKILL.md`...{Style.RESET_ALL}")
            try:
                if source_kind == "zip":
                    extract_zip_safely(source_path, extract_dir)
                else:
                    extract_rar_safely(source_path, extract_dir)
            except (ValueError, RuntimeError) as exc:
                print(f"{Fore.RED}❌ {exc}{Style.RESET_ALL}")
                sys.exit(1)
            scan_root = extract_dir
        else:
            scan_root = source_path

        discovered = discover_skills_in_source(scan_root, source_path, source_kind)
        if not discovered:
            print(
                f"{Fore.RED}❌ Không tìm thấy thư mục Skill hợp lệ nào trong `{source_path}`.{Style.RESET_ALL}\n"
                "💡 Theo chuẩn `mod skill`, mỗi thư mục Skill phải chứa trực tiếp một tệp `SKILL.md`."
            )
            sys.exit(1)

        repo_index = build_repo_skill_index(SKILLS_FOLDER_PATH)
        print_discovered_skills(discovered, source_path, source_kind, repo_index)

        categories = get_available_categories(SKILLS_FOLDER_PATH)
        forced_category: str | None = None
        if raw_category is not None:
            forced_category = _resolve_forced_category(raw_category, categories, SKILLS_FOLDER_PATH)
            print(
                f"\n{Fore.CYAN}📁 Chế độ `--category`:{Style.RESET_ALL} Đặt tất cả {len(discovered)} skill vào "
                f"{Fore.GREEN}{Style.BRIGHT}{forced_category}/{Style.RESET_ALL}"
            )

        added_items: list[tuple[str, str]] = []
        skipped_count = 0
        error_count = 0
        overwrite_all = False
        apply_remaining_cat: str | None = forced_category
        source_label = f"{source_kind.upper()} ({source_path.name})"
        total = len(discovered)

        for idx, item in enumerate(discovered, 1):
            skill_dirname = item["skill_dirname"]
            if apply_remaining_cat is not None:
                chosen_category = apply_remaining_cat
            else:
                remaining = total - idx + 1
                action_kind, selected_cat = _prompt_category_selection_menu(
                    f"📁 [{idx}/{total}] Chọn thư mục category cho skill '{skill_dirname}':",
                    categories,
                    SKILLS_FOLDER_PATH,
                    allow_apply_remaining=(remaining > 1),
                    remaining_count=remaining,
                    allow_skip=True,
                )
                if action_kind == "skip" or selected_cat is None:
                    print(f">>> Bỏ qua skill '{skill_dirname}'.")
                    skipped_count += 1
                    continue
                if action_kind == "apply_all":
                    apply_remaining_cat = selected_cat
                chosen_category = selected_cat

            dest_path = os.path.join(SKILLS_FOLDER_PATH, chosen_category, skill_dirname)
            existing_in_repo = repo_index.get(skill_dirname.lower(), [])

            try:
                status, overwrite_all = import_single_skill(
                    source_label,
                    item["src_dir"],
                    dest_path,
                    chosen_category,
                    skill_dirname,
                    existing_in_repo,
                    overwrite_all,
                )
            except (KeyboardInterrupt, EOFError):
                print("\n>>> Đã hủy thao tác an toàn.")
                sys.exit(0)
            if status == "ok":
                added_items.append((chosen_category, skill_dirname))
                rel_added = f"{chosen_category}/{skill_dirname}"
                entries = repo_index.setdefault(skill_dirname.lower(), [])
                if rel_added not in entries:
                    entries.append(rel_added)
            elif status == "skipped":
                skipped_count += 1
            else:
                error_count += 1

        print()
        print(
            f"{Fore.CYAN}📊 Tổng kết `mod skill add`: {Fore.GREEN}{len(added_items)} đã thêm{Style.RESET_ALL} │ "
            f"{Fore.YELLOW}{skipped_count} bỏ qua{Style.RESET_ALL} │ {Fore.RED}{error_count} lỗi{Style.RESET_ALL}"
        )
        if added_items:
            if len(added_items) == 1:
                sample_msg = f"feat: add {added_items[0][1]} skill into {added_items[0][0]}"
            else:
                sample_msg = f"feat: add {len(added_items)} skills to repository"
            print(
                f'{Fore.LIGHTBLACK_EX}💡 Gợi ý tiếp theo: Chạy `mod skill git-commit -m "{sample_msg}"` để đẩy lên kho Git SKILLs.{Style.RESET_ALL}\n'
            )

        sys.exit(1 if error_count > 0 else 0)
    finally:
        if temp_ctx is not None:
            temp_ctx.cleanup()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n>>> Tiến trình đã bị hủy bởi người dùng (KeyboardInterrupt).")
        sys.exit(0)
