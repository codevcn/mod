#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
prompt_cli.py - Quản lý thư viện Prompt (Template Replacer Extension `prompts/prompts.txt`):
  mod prompt ls | list [--key | -k <keyword>]
  mod prompt print [--key | -k <keyword>]
  mod prompt seek <keyword>
  mod prompt add
  mod prompt open
  mod prompt edit [--inline]
  mod prompt copy [prompt_title] [--key | -k <keyword>] [--value | --place <text>]
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

# Bật ANSI escape trên Windows console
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from configs.paths import TEMPLATE_REPLACER_FOLDER  # noqa: E402
from utils.errors import InvalidActionError, ModCLIError  # noqa: E402
from utils.multiline_input import read_multiline_input  # noqa: E402
from utils.process_exec import run_cmd_script  # noqa: E402

PROMPT_HEADER_RE = re.compile(r"^@@@[ \t]*(.*)$")
PLACEHOLDER_RE = re.compile(r"\{\{[^{}]*\}\}")
SUPPORTED_ACTIONS = ("add", "copy", "edit", "list", "ls", "open", "print", "seek")

DEFAULT_PROMPTS_FILE_HEADER = (
    "# Prompt Library for Template Replacer (popup key 6, Alt+O).\n"
    '# One prompt = a line starting with "@@@ " (the title) followed by the prompt body, until the next "@@@ " line.\n'
    "# Use {{ variable }} for fill-in values. Lines before the first \"@@@ \" are ignored.\n"
)

# Mã màu ANSI
CYAN_BOLD = "\033[96;1m"
GREEN = "\033[92m"
GREEN_BOLD = "\033[92;1m"
YELLOW = "\033[93m"
RED = "\033[91m"
WHITE = "\033[97m"
WHITE_BOLD = "\033[97;1m"
GRAY = "\033[90m"
RESET = "\033[0m"


@dataclass(frozen=True)
class PromptItem:
    """Biểu diễn một prompt đã parse từ `prompts.txt`."""

    index: int
    title: str
    content: str


def _get_template_replacer_base_dir() -> Path:
    """Lấy và xác thực thư mục gốc `template_replacer_dir` trong cấu hình."""
    raw = str(TEMPLATE_REPLACER_FOLDER or "").strip()
    if not raw:
        raise ModCLIError(
            title="Chưa cấu hình Template Replacer",
            reason="Khóa `template_replacer_dir` (`TEMPLATE_REPLACER_FOLDER`) chưa được thiết lập.",
            suggestion='Chạy `mod setup-config set template_replacer_dir "<duong_dan>"` hoặc `mod setup-config`.',
        )
    base_dir = Path(raw).resolve()
    if not base_dir.is_dir():
        raise ModCLIError(
            title="Không tìm thấy thư mục Template Replacer",
            reason=f"Thư mục `{base_dir}` không tồn tại trên hệ thống.",
            suggestion='Cập nhật lại đường dẫn bằng `mod setup-config set template_replacer_dir "<duong_dan>"`.',
        )
    return base_dir


def find_prompts_dir(base_dir: Path) -> Path | None:
    """Tìm thư mục con `prompts`/`Prompts` bên trong `base_dir` với đúng casing trên đĩa."""
    if not base_dir.is_dir():
        return None
    for entry in sorted(base_dir.iterdir(), key=lambda p: p.name.lower()):
        if entry.is_dir() and entry.name.lower() == "prompts":
            return entry
    return None


def resolve_prompts_file(*, must_exist: bool = True) -> Path:
    """Xác định tệp `prompts.txt` dùng cho toàn bộ lệnh `mod prompt`."""
    base_dir = _get_template_replacer_base_dir()
    prompts_dir = find_prompts_dir(base_dir)

    if prompts_dir is not None:
        files = sorted((p for p in prompts_dir.iterdir() if p.is_file()), key=lambda p: p.name.lower())
        exact_txt = next((p for p in files if p.name.lower() == "prompts.txt"), None)
        if exact_txt is not None:
            return exact_txt
        txt_files = [p for p in files if p.suffix.lower() == ".txt"]
        if must_exist and len(txt_files) == 1:
            return txt_files[0]

    root_txt = next(
        (p for p in sorted(base_dir.iterdir(), key=lambda e: e.name.lower()) if p.is_file() and p.name.lower() == "prompts.txt"),
        None,
    )
    if root_txt is not None:
        return root_txt

    if not must_exist:
        if prompts_dir is not None:
            return prompts_dir / "prompts.txt"
        return base_dir / "prompts" / "prompts.txt"

    raise ModCLIError(
        title="Không tìm thấy tệp prompts.txt",
        reason=f"Không tìm thấy tệp `prompts.txt` trong `{base_dir}` hay thư mục con `prompts/`.",
        suggestion="Dùng `mod prompt open` để kiểm tra thư mục hoặc dùng `mod prompt add` để tạo prompt đầu tiên.",
    )


def parse_prompts_text(text: str) -> list[PromptItem]:
    """
    Parse nội dung `prompts.txt` theo đúng chuẩn Template Replacer (`@@@ Title` + body nhiều dòng).
    Giữ nguyên toàn bộ nội dung đa dòng (chỉ trim khoảng trắng/dòng trống đầu-cuối mỗi block)
    và bỏ qua block không có nội dung.
    """
    normalized = str(text).replace("\r\n", "\n").replace("\r", "\n")
    raw_items: list[tuple[str, str]] = []
    current_title: str | None = None
    current_lines: list[str] = []

    def _flush() -> None:
        if current_title is None:
            return
        body = "\n".join(current_lines).strip()
        if body:
            raw_items.append((current_title, body))

    for line in normalized.split("\n"):
        match = PROMPT_HEADER_RE.match(line)
        if match:
            _flush()
            current_title = match.group(1).strip()
            current_lines = []
        elif current_title is not None:
            current_lines.append(line)

    _flush()

    return [
        PromptItem(index=idx, title=title or f"Prompt #{idx}", content=body)
        for idx, (title, body) in enumerate(raw_items, 1)
    ]


def load_prompts(*, allow_missing_file: bool = False) -> tuple[Path, list[PromptItem]]:
    """Đọc tệp `prompts.txt` và trả về `(prompts_file_path, list[PromptItem])`."""
    try:
        prompts_file = resolve_prompts_file(must_exist=not allow_missing_file)
    except ModCLIError:
        raise

    if not prompts_file.is_file():
        return prompts_file, []

    raw = prompts_file.read_text(encoding="utf-8-sig", errors="replace")
    return prompts_file, parse_prompts_text(raw)


def format_preview(content: str, max_len: int = 120, focus_keyword: str | None = None) -> str:
    """Rút gọn nội dung prompt thành 1 đoạn preview ngắn gọn, dễ đọc."""
    collapsed = re.sub(r"\s+", " ", content).strip()
    if len(collapsed) <= max_len:
        return collapsed

    if focus_keyword:
        kw = focus_keyword.strip().lower()
        if kw:
            pos = collapsed.lower().find(kw)
            if pos >= max_len - 20:
                half = max(20, (max_len - len(kw) - 6) // 2)
                start = max(0, pos - half)
                end = min(len(collapsed), start + max_len - 6)
                if start > 0 and collapsed[start - 1] != " ":
                    next_sp = collapsed.find(" ", start, pos)
                    if next_sp != -1:
                        start = next_sp + 1
                prefix = "..." if start > 0 else ""
                suffix = "..." if end < len(collapsed) else ""
                return f"{prefix}{collapsed[start:end].strip()}{suffix}"

    cut = collapsed[: max_len - 3].rstrip()
    if " " in cut and len(cut) > max_len // 2:
        cut = cut.rsplit(" ", 1)[0]
    return f"{cut}..."


def filter_prompts_by_keyword(prompts: list[PromptItem], keyword: str) -> list[PromptItem]:
    """Lọc các prompt có chứa `keyword` (không phân biệt hoa/thường) trong tiêu đề hoặc nội dung."""
    kw_lower = keyword.strip().lower()
    if not kw_lower:
        return list(prompts)
    return [
        p
        for p in prompts
        if kw_lower in p.title.lower() or kw_lower in p.content.lower()
    ]


def copy_text_to_clipboard(text: str) -> None:
    """Sao chép văn bản Unicode đa dòng vào clipboard hệ thống (ưu tiên Win32 CF_UNICODETEXT)."""
    if sys.platform.startswith("win"):
        if _copy_windows_win32(text):
            return
        try:
            subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "$val = [Console]::In.ReadToEnd(); Set-Clipboard -Value $val",
                ],
                input=text,
                text=True,
                encoding="utf-8",
                check=True,
            )
            return
        except Exception as exc:
            raise ModCLIError(
                title="Không thể ghi vào Clipboard Windows",
                reason="Thao tác ghi nội dung prompt vào clipboard hệ thống thất bại.",
                suggestion="Thử chạy lại trong Windows Terminal/PowerShell thông thường.",
                details=str(exc),
            )

    # Fallback POSIX (Linux/macOS khi chạy test hoặc môi trường non-Windows)
    candidates: list[list[str]] = []
    if sys.platform == "darwin":
        candidates.append(["pbcopy"])
    else:
        candidates.extend(
            [
                ["wl-copy"],
                ["xclip", "-selection", "clipboard"],
                ["xsel", "--clipboard", "--input"],
            ]
        )
    for cmd in candidates:
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd, input=text, text=True, encoding="utf-8", check=True)
                return
            except Exception:
                continue

    raise ModCLIError(
        title="Không tìm thấy tiện ích Clipboard",
        reason="Hệ điều hành hiện tại không có sẵn công cụ ghi clipboard.",
        suggestion="Cài đặt `wl-clipboard`, `xclip` hoặc `xsel` trên Linux.",
    )


def _copy_windows_win32(text: str) -> bool:
    """Ghi UTF-16LE text trực tiếp vào Windows Clipboard bằng `user32` / `kernel32`."""
    cf_unicodetext = 13
    gmem_moveable = 0x0002

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    kernel32.GlobalAlloc.argtypes = [ctypes.wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.wintypes.BOOL
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p

    user32.OpenClipboard.argtypes = [ctypes.wintypes.HWND]
    user32.OpenClipboard.restype = ctypes.wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = ctypes.wintypes.BOOL
    user32.SetClipboardData.argtypes = [ctypes.wintypes.UINT, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = ctypes.wintypes.BOOL

    raw = text.encode("utf-16-le") + b"\x00\x00"
    h_global = kernel32.GlobalAlloc(gmem_moveable, len(raw))
    if not h_global:
        return False

    locked = kernel32.GlobalLock(h_global)
    if not locked:
        kernel32.GlobalFree(h_global)
        return False

    try:
        ctypes.memmove(locked, raw, len(raw))
    finally:
        kernel32.GlobalUnlock(h_global)

    opened = False
    for _ in range(5):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.02)

    if not opened:
        kernel32.GlobalFree(h_global)
        return False

    try:
        if not user32.EmptyClipboard():
            kernel32.GlobalFree(h_global)
            return False
        if not user32.SetClipboardData(cf_unicodetext, h_global):
            kernel32.GlobalFree(h_global)
            return False
        return True
    finally:
        user32.CloseClipboard()


def _parse_prompt_flags(
    args: list[str],
    usage: str,
    *,
    allow_value: bool = False,
) -> tuple[str | None, str | None, list[str]]:
    """
    Tách cờ `-k`/`--key`/`--keyword` (và `--value`/`--place` nếu `allow_value=True`)
    cùng các đối số positional còn lại.
    """
    keyword: str | None = None
    replace_value: str | None = None
    positional: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ("-k", "--key", "--keyword"):
            if i + 1 >= len(args):
                print(f"{RED}❌ Lỗi: Thiếu từ khóa sau cờ {arg}.{RESET}")
                print(f"{YELLOW}💡 Cú pháp: {usage}{RESET}")
                sys.exit(1)
            keyword = args[i + 1].strip()
            if not keyword:
                print(f"{RED}❌ Lỗi: Từ khóa sau cờ {arg} không được để trống.{RESET}")
                print(f"{YELLOW}💡 Cú pháp: {usage}{RESET}")
                sys.exit(1)
            i += 2
        elif arg.startswith(("-k=", "--key=", "--keyword=")):
            keyword = arg.split("=", 1)[1].strip()
            if not keyword:
                print(f"{RED}❌ Lỗi: Từ khóa trong '{arg}' không được để trống.{RESET}")
                print(f"{YELLOW}💡 Cú pháp: {usage}{RESET}")
                sys.exit(1)
            i += 1
        elif allow_value and arg in ("--value", "--place"):
            if i + 1 >= len(args):
                print(f"{RED}❌ Lỗi: Thiếu giá trị thay thế sau cờ {arg}.{RESET}")
                print(f"{YELLOW}💡 Cú pháp: {usage}{RESET}")
                sys.exit(1)
            replace_value = args[i + 1]
            i += 2
        elif allow_value and arg.startswith(("--value=", "--place=")):
            replace_value = arg.split("=", 1)[1]
            i += 1
        elif arg.startswith("-"):
            print(f"{RED}❌ Lỗi: Cờ không hợp lệ '{arg}'.{RESET}")
            print(f"{YELLOW}💡 Cú pháp: {usage}{RESET}")
            sys.exit(1)
        else:
            positional.append(arg)
            i += 1
    return keyword, replace_value, positional


def replace_placeholders(content: str, replace_value: str) -> tuple[str, int]:
    """Thay thế toàn bộ placeholder dạng `{{ ... }}` trong nội dung prompt thành `replace_value`."""
    return PLACEHOLDER_RE.subn(lambda _m: replace_value, content)


def _render_prompt_menu_table(
    items: list[PromptItem],
    prompts_file: Path,
    *,
    header: str,
    keyword: str | None = None,
    max_preview_len: int = 120,
) -> None:
    """Hiển thị danh sách đánh số `1..N` gồm tiêu đề đầy đủ và một phần nội dung rút gọn."""
    print()
    print(header)
    print(f"   {GRAY}Tệp: {prompts_file}{RESET}")
    print(f"{GRAY}{'─' * 76}{RESET}")
    for idx, item in enumerate(items, 1):
        preview = format_preview(item.content, max_len=max_preview_len, focus_keyword=keyword)
        print(f"  {GREEN_BOLD}[{idx:>2}]{RESET} {WHITE_BOLD}{item.title}{RESET}")
        print(f"       {GRAY}{preview}{RESET}")
    print(f"{GRAY}{'─' * 76}{RESET}")


def _open_in_explorer(target_path: Path) -> None:
    """Mở thư mục trong Windows File Explorer (an toàn khi đường dẫn có dấu cách)."""
    resolved = target_path.resolve()
    if not resolved.exists():
        raise ModCLIError(
            title="Không tìm thấy thư mục Prompts",
            reason=f"Thư mục `{resolved}` chưa tồn tại trên hệ thống.",
            suggestion="Kiểm tra lại `template_replacer_dir` hoặc dùng `mod prompt add` để khởi tạo `prompts/prompts.txt`.",
        )

    folder_str = str(resolved)
    print(f"{GREEN}>>> Đang mở thư mục Prompts trong File Explorer:{RESET} {CYAN_BOLD}{folder_str}{RESET}")
    try:
        subprocess.Popen(["explorer.exe", folder_str])
    except Exception:
        if hasattr(os, "startfile"):
            os.startfile(folder_str)
        else:
            subprocess.run(["explorer", os.path.normpath(folder_str)])


def handle_open(args: list[str]) -> None:
    """Thực thi `mod prompt open` (thay thế `mod open prompts`)."""
    base_dir = _get_template_replacer_base_dir()
    prompts_dir = find_prompts_dir(base_dir) or (base_dir / "Prompts")
    _open_in_explorer(prompts_dir)
    sys.exit(0)


def _select_prompt_from_menu(
    candidates: list[PromptItem],
    prompts_file: Path,
    *,
    header: str,
    prompt_label: str,
    allow_title: bool,
    cancel_msg: str,
    max_preview_len: int = 115,
    keyword: str | None = None,
) -> tuple[int, PromptItem]:
    """
    Hiển thị menu đánh số `1..N` và lặp yêu cầu người dùng chọn 1 prompt bằng số index
    (hoặc đúng tiêu đề không phân biệt hoa/thường nếu `allow_title=True`).
    """
    _render_prompt_menu_table(
        candidates,
        prompts_file,
        header=header,
        keyword=keyword,
        max_preview_len=max_preview_len,
    )

    while True:
        try:
            choice = input(prompt_label).strip()
        except (KeyboardInterrupt, EOFError):
            print(f"\n{GRAY}>>> {cancel_msg}{RESET}\n")
            sys.exit(0)

        if not choice or choice.lower() in ("/quit", "q", "quit", "exit"):
            print(f"{GRAY}>>> {cancel_msg}{RESET}\n")
            sys.exit(0)

        if choice.isdigit():
            idx = int(choice)
            if 1 <= idx <= len(candidates):
                return idx, candidates[idx - 1]

        if allow_title:
            choice_lower = choice.lower()
            exact_matches = [
                (menu_idx, item)
                for menu_idx, item in enumerate(candidates, 1)
                if item.title.strip().lower() == choice_lower
            ]
            if len(exact_matches) == 1:
                return exact_matches[0]
            if len(exact_matches) > 1:
                indices_str = ", ".join(str(m_idx) for m_idx, _ in exact_matches)
                print(
                    f"{YELLOW}⚠️  Có {len(exact_matches)} prompt trùng tiêu đề '{exact_matches[0][1].title}' "
                    f"(index: {indices_str}). Vui lòng nhập số index để chọn chính xác.{RESET}"
                )
                continue
            print(
                f"{RED}❌ Không khớp '{choice}'.{RESET} "
                f"{YELLOW}Hãy nhập đúng số index (1-{len(candidates)}) hoặc gõ đúng nguyên văn tiêu đề trong danh sách.{RESET}"
            )
        else:
            print(
                f"{RED}❌ Index không hợp lệ '{choice}'.{RESET} "
                f"{YELLOW}Vui lòng nhập số index từ 1 đến {len(candidates)} (hoặc Enter/'/quit' để hủy).{RESET}"
            )


def _prompt_header_line_warning(line: str) -> str | None:
    if PROMPT_HEADER_RE.match(line):
        return (
            f"{RED}⚠️  Dòng bắt đầu bằng '@@@' là ký tự tách prompt trong `prompts.txt` — không được thêm dòng này.{RESET}\n"
            f"{YELLOW}💡 Vui lòng sửa hoặc xóa dòng đó (hoặc `/quit` để thoát).{RESET}"
        )
    return None


def _read_multiline_prompt_content(
    *,
    heading: str,
    cancel_msg: str,
) -> str:
    """
    Đọc nội dung prompt nhiều dòng từ terminal (hỗ trợ dòng trống và xóa/gộp ngược lên dòng trên).
    Chỉ lưu khi người dùng nhập dòng riêng `/end`; gõ `/quit` hoặc `Ctrl+C` để thoát.
    """
    print()
    print(f"{WHITE_BOLD}{heading}{RESET}")
    print(f"  {GRAY}• Nhấn Enter để xuống dòng bình thường; dán khối nhiều dòng trực tiếp được.{RESET}")
    print(f"  {GRAY}• Nhấn Backspace ở đầu dòng để xóa dòng trống / gộp lên dòng phía trên.{RESET}")
    print(f"  {GRAY}• Dùng ↑ ↓ ← → / Home / End / Delete / Ctrl+U để di chuyển & sửa mọi dòng.{RESET}")
    print(f"  {GRAY}• Khi nhập xong, gõ dòng riêng chứa {CYAN_BOLD}/end{RESET} {GRAY}để lưu.{RESET}")
    print(f"  {GRAY}• Gõ {RED}/quit{RESET} {GRAY}(hoặc Ctrl+C) để thoát giữa chừng.{RESET}")

    initial_lines: list[str] | None = None
    initial_row: int | None = None
    while True:
        raw_text = read_multiline_input(
            initial_lines=initial_lines,
            initial_row=initial_row,
            line_reject_check=_prompt_header_line_warning,
        )
        if raw_text is None:
            print(f"\n{GRAY}>>> {cancel_msg}{RESET}\n")
            sys.exit(0)

        lines = raw_text.split("\n") if raw_text else []
        bad_idx = next((idx for idx, ln in enumerate(lines) if PROMPT_HEADER_RE.match(ln)), None)
        if bad_idx is not None:
            print()
            print(_prompt_header_line_warning(lines[bad_idx]))
            print(f"{GRAY}>>> Đã giữ nguyên nội dung để bạn sửa trực tiếp dòng #{bad_idx + 1} rồi gõ lại `/end`.{RESET}")
            initial_lines = lines
            initial_row = bad_idx
            continue

        content = raw_text.strip()
        if not content:
            print(f"{YELLOW}⚠️  Nội dung prompt trống; không có gì được lưu.{RESET}\n")
            sys.exit(0)
        return content


def replace_prompt_content_in_file(prompts_file: Path, target_index: int, new_content: str) -> None:
    """
    Thay thế toàn bộ phần nội dung (body) của prompt thứ `target_index` (1-based theo `parse_prompts_text`)
    trong `prompts.txt`, giữ nguyên comment đầu file, newline convention và toàn bộ prompt khác.
    """
    clean_content = new_content.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not clean_content:
        raise ModCLIError(
            title="Nội dung prompt không hợp lệ",
            reason="Nội dung prompt không được để trống.",
        )

    for line in clean_content.split("\n"):
        if PROMPT_HEADER_RE.match(line):
            raise ModCLIError(
                title="Nội dung chứa dấu phân tách `@@@`",
                reason="Dòng bắt đầu bằng `@@@` là ký tự đánh dấu tiêu đề prompt mới trong `prompts.txt`, không thể xuất hiện ở đầu dòng nội dung.",
                suggestion="Hãy bỏ hoặc thụt lề/thay đổi dòng bắt đầu bằng `@@@` rồi thử lại.",
            )

    if not prompts_file.is_file():
        raise ModCLIError(
            title="Không tìm thấy tệp prompts.txt",
            reason=f"Tệp `{prompts_file}` không tồn tại để cập nhật.",
        )

    existing = prompts_file.read_text(encoding="utf-8-sig", errors="replace")
    newline = "\r\n" if "\r\n" in existing else "\n"
    lines = existing.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    header_indices = [idx for idx, line in enumerate(lines) if PROMPT_HEADER_RE.match(line)]
    non_empty_spans: list[tuple[int, int]] = []
    for pos, start_idx in enumerate(header_indices):
        end_idx = header_indices[pos + 1] if pos + 1 < len(header_indices) else len(lines)
        body_text = "\n".join(lines[start_idx + 1 : end_idx]).strip()
        if body_text:
            non_empty_spans.append((start_idx, end_idx))

    if target_index < 1 or target_index > len(non_empty_spans):
        raise ModCLIError(
            title="Không tìm thấy prompt cần cập nhật",
            reason=f"Index prompt #{target_index} không tồn tại trong `{prompts_file}` (có {len(non_empty_spans)} prompt).",
        )

    target_start, target_end = non_empty_spans[target_index - 1]
    new_body_lines = clean_content.split("\n")
    has_trailing_block = target_end < len(lines)

    updated_lines = list(lines[: target_start + 1]) + new_body_lines
    if has_trailing_block:
        updated_lines.append("")
        updated_lines.extend(lines[target_end:])
        updated_norm = "\n".join(updated_lines).rstrip("\n") + "\n"
    else:
        updated_norm = "\n".join(updated_lines) + "\n"

    final_text = updated_norm if newline == "\n" else updated_norm.replace("\n", "\r\n")
    prompts_file.write_text(final_text, encoding="utf-8")


def _parse_edit_args(args: list[str]) -> tuple[bool, str | None]:
    """Parse cờ `--inline` và tùy chọn `-k`/`--key <keyword>` cho `mod prompt edit`."""
    usage = 'mod prompt edit [--inline [-k "<keyword>"]]'
    inline_mode = False
    keyword: str | None = None
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--inline":
            inline_mode = True
            i += 1
        elif arg in ("-k", "--key", "--keyword"):
            if i + 1 >= len(args):
                print(f"{RED}❌ Lỗi: Thiếu từ khóa sau cờ {arg}.{RESET}")
                print(f"{YELLOW}💡 Cú pháp: {usage}{RESET}")
                sys.exit(1)
            keyword = args[i + 1].strip()
            if not keyword:
                print(f"{RED}❌ Lỗi: Từ khóa sau cờ {arg} không được để trống.{RESET}")
                print(f"{YELLOW}💡 Cú pháp: {usage}{RESET}")
                sys.exit(1)
            i += 2
        elif arg.startswith(("-k=", "--key=", "--keyword=")):
            keyword = arg.split("=", 1)[1].strip()
            if not keyword:
                print(f"{RED}❌ Lỗi: Từ khóa trong '{arg}' không được để trống.{RESET}")
                print(f"{YELLOW}💡 Cú pháp: {usage}{RESET}")
                sys.exit(1)
            i += 1
        else:
            print(f"{RED}❌ Lỗi: Tham số hoặc cờ không hợp lệ '{arg}'.{RESET}")
            print(f"{YELLOW}💡 Cú pháp: {usage}{RESET}")
            sys.exit(1)

    if keyword is not None and not inline_mode:
        print(f"{RED}❌ Lỗi: Cờ `-k/--key` chỉ dùng kèm với `--inline` trong `mod prompt edit`.{RESET}")
        print(f"{YELLOW}💡 Cú pháp: {usage}{RESET}")
        sys.exit(1)

    return inline_mode, keyword


def _handle_edit_inline(keyword: str | None = None) -> None:
    """Thực thi `mod prompt edit --inline`: chọn prompt trong menu và thay thế toàn bộ content."""
    prompts_file, prompts = load_prompts()
    if not prompts:
        print(f"\n{YELLOW}⚠️  Thư viện prompt hiện đang trống ({prompts_file}).{RESET}")
        print(f"{GRAY}💡 Dùng `mod prompt add` để thêm prompt mới.{RESET}\n")
        sys.exit(0)

    candidates = filter_prompts_by_keyword(prompts, keyword) if keyword else prompts
    if not candidates:
        print()
        print(f"{YELLOW}⚠️  Không tìm thấy prompt nào chứa từ khóa '{WHITE}{keyword}{YELLOW}'.{RESET}")
        print(f"{GRAY}💡 Gõ `mod prompt edit --inline` để xem toàn bộ {len(prompts)} prompt hiện có.{RESET}\n")
        sys.exit(0)

    if keyword:
        header = f"{CYAN_BOLD}✏️  CHỌN PROMPT ĐỂ SỬA NỘI DUNG — LỌC THEO TỪ KHÓA '{keyword}' ({len(candidates)}/{len(prompts)} mục){RESET}"
    else:
        header = f"{CYAN_BOLD}✏️  CHỌN PROMPT ĐỂ SỬA NỘI DUNG ({len(prompts)} mục){RESET}"

    _, selected = _select_prompt_from_menu(
        candidates,
        prompts_file,
        header=header,
        prompt_label=f"Nhập số index (1-{len(candidates)}) hoặc đúng tiêu đề prompt muốn sửa (Enter/'/quit' để thoát): ",
        allow_title=True,
        cancel_msg="Đã thoát chế độ chỉnh sửa prompt (chưa thay đổi tệp).",
        keyword=keyword,
    )

    old_lines = len(selected.content.splitlines()) or 1
    print()
    print(f"{CYAN_BOLD}{'─' * 76}{RESET}")
    print(f"{GREEN_BOLD}Prompt đã chọn :{RESET} {WHITE_BOLD}{selected.title}{RESET} {GRAY}(#{selected.index}){RESET}")
    print(f"{GREEN_BOLD}Nội dung cũ    :{RESET} {GRAY}({old_lines} dòng, {len(selected.content)} ký tự){RESET}")
    print(f"{GRAY}{selected.content}{RESET}")
    print(f"{CYAN_BOLD}{'─' * 76}{RESET}")

    new_content = _read_multiline_prompt_content(
        heading="Nhập nội dung mới để thay thế toàn bộ nội dung hiện tại (hỗ trợ nhiều dòng & dòng trống):",
        cancel_msg="Đã thoát chế độ chỉnh sửa prompt (giữ nguyên nội dung cũ).",
    )

    replace_prompt_content_in_file(prompts_file, selected.index, new_content)
    new_lines = len(new_content.split("\n"))
    print(f"\n{GREEN_BOLD}✅ Đã cập nhật nội dung prompt thành công!{RESET}")
    print(f"   • Tiêu đề : {WHITE_BOLD}{selected.title}{RESET} {GRAY}(#{selected.index}){RESET}")
    print(f"   • Độ dài  : {new_lines} dòng ({len(new_content)} ký tự)")
    print(f"   • Tệp lưu : {CYAN_BOLD}{prompts_file}{RESET}\n")
    sys.exit(0)


def handle_edit(args: list[str]) -> None:
    """Thực thi `mod prompt edit [--inline]` (mở Notepad/cmd hoặc chỉnh sửa trực tiếp khi có `--inline`)."""
    inline_mode, keyword = _parse_edit_args(args)
    if inline_mode:
        _handle_edit_inline(keyword=keyword)
        return

    base_dir = _get_template_replacer_base_dir()

    cmd_file = base_dir / "edit-prompts.cmd"
    if cmd_file.is_file():
        print(f"{GREEN}>>> Đang chạy script chỉnh sửa prompts:{RESET} {CYAN_BOLD}{cmd_file}{RESET}")
        proc = run_cmd_script(cmd_file, cwd=base_dir)
        sys.exit(proc.returncode)

    prompts_dir = find_prompts_dir(base_dir)
    if prompts_dir is not None:
        files = sorted((p for p in prompts_dir.iterdir() if p.is_file()), key=lambda p: p.name.lower())
        preferred = next((p for p in files if p.name.lower() == "prompts.txt"), None)
        if len(files) == 1:
            preferred = files[0]
        if preferred is not None:
            print(f"{GREEN}>>> Đang mở tệp prompts trong Notepad:{RESET} {CYAN_BOLD}{preferred}{RESET}")
            subprocess.Popen(["notepad.exe", str(preferred)])
            sys.exit(0)
        if files:
            print(f"\n{CYAN_BOLD}Chọn tệp prompts muốn mở trong Notepad ({prompts_dir}):{RESET}")
            for idx, fpath in enumerate(files, 1):
                print(f"  {GREEN}[{idx}]{RESET} {fpath.name}")
            print(f"  {GREEN}[a]{RESET} Mở tất cả")
            print(f"  {GREEN}[q]{RESET} Hủy")
            try:
                choice = input(f"Chọn số (1-{len(files)}, 'a' hoặc 'q'): ").strip().lower()
            except (KeyboardInterrupt, EOFError):
                sys.exit(0)
            if not choice or choice in ("q", "quit", "exit"):
                sys.exit(0)
            if choice == "a":
                for fpath in files:
                    subprocess.Popen(["notepad.exe", str(fpath)])
                sys.exit(0)
            if choice.isdigit() and 1 <= int(choice) <= len(files):
                target = files[int(choice) - 1]
                print(f"{GREEN}>>> Đang mở trong Notepad:{RESET} {CYAN_BOLD}{target}{RESET}")
                subprocess.Popen(["notepad.exe", str(target)])
                sys.exit(0)
            raise ModCLIError(
                title="Lựa chọn không hợp lệ",
                reason=f"Giá trị '{choice}' không thuộc phạm vi 1..{len(files)}.",
            )
        _open_in_explorer(prompts_dir)
        sys.exit(0)

    root_prompts_txt = next(
        (p for p in sorted(base_dir.iterdir(), key=lambda e: e.name.lower()) if p.is_file() and p.name.lower() == "prompts.txt"),
        None,
    )
    if root_prompts_txt is not None:
        print(f"{GREEN}>>> Đang mở tệp prompts trong Notepad:{RESET} {CYAN_BOLD}{root_prompts_txt}{RESET}")
        subprocess.Popen(["notepad.exe", str(root_prompts_txt)])
        sys.exit(0)

    raise ModCLIError(
        title="Không tìm thấy tệp hoặc script prompts",
        reason=f"Không tìm thấy `edit-prompts.cmd` hay thư mục `prompts/` bên trong `{base_dir}`.",
        suggestion="Kiểm tra lại thư mục `template_replacer_dir` hoặc dùng `mod prompt add` để khởi tạo `prompts/prompts.txt`.",
    )


def _prepare_filtered_prompts(
    args: list[str],
    *,
    usage: str,
    empty_keyword_hint: str,
) -> tuple[Path, list[PromptItem], list[PromptItem], str | None]:
    """Parse `--key`/`-k`, nạp `prompts.txt` và lọc danh sách prompt phục vụ `ls`/`list`/`print`."""
    keyword, _, positional = _parse_prompt_flags(args, usage, allow_value=False)
    if positional and keyword is None:
        print(f"{RED}❌ Lỗi: Đối số không mong đợi: {' '.join(positional)}{RESET}")
        print(f"{YELLOW}💡 Nếu muốn lọc theo từ khóa, dùng: {usage}{RESET}")
        sys.exit(1)
    if positional and keyword is not None:
        print(f"{RED}❌ Lỗi: Đối số thừa sau cờ từ khóa: {' '.join(positional)}{RESET}")
        print(f"{YELLOW}💡 Cú pháp: {usage}{RESET}")
        sys.exit(1)

    prompts_file, prompts = load_prompts()
    if not prompts:
        print(f"\n{YELLOW}⚠️  Thư viện prompt hiện đang trống.{RESET}")
        print(f"   Tệp: {GRAY}{prompts_file}{RESET}")
        print(f"{GRAY}💡 Dùng `mod prompt add` để thêm prompt mới.{RESET}\n")
        sys.exit(0)

    if keyword:
        matched = filter_prompts_by_keyword(prompts, keyword)
        if not matched:
            print()
            print(f"{YELLOW}⚠️  Không tìm thấy prompt nào chứa từ khóa '{WHITE}{keyword}{YELLOW}'.{RESET}")
            print(f"{GRAY}💡 Gõ `{empty_keyword_hint}` để xem toàn bộ {len(prompts)} prompt hiện có.{RESET}\n")
            sys.exit(0)
        return prompts_file, prompts, matched, keyword

    return prompts_file, prompts, prompts, None


def handle_ls(args: list[str]) -> None:
    """Thực thi `mod prompt ls` / `mod prompt list` (hỗ trợ `-k` / `--key <keyword>`)."""
    usage = 'mod prompt list [--key | -k "<keyword>"]'
    prompts_file, prompts, display_items, keyword = _prepare_filtered_prompts(
        args,
        usage=usage,
        empty_keyword_hint="mod prompt list",
    )
    if keyword:
        header = f"{CYAN_BOLD}🔍 DANH SÁCH PROMPT KHỚP TỪ KHÓA: '{keyword}' ({len(display_items)}/{len(prompts)} mục){RESET}"
    else:
        header = f"{CYAN_BOLD}📋 DANH SÁCH PROMPT HIỆN CÓ ({len(prompts)} mục){RESET}"

    _render_prompt_menu_table(display_items, prompts_file, header=header, keyword=keyword, max_preview_len=120)
    print(f"{GRAY}💡 Dùng `mod prompt print` để xem toàn bộ nội dung hoặc `mod prompt copy` để copy vào clipboard.{RESET}\n")
    sys.exit(0)


def handle_print(args: list[str]) -> None:
    """
    Thực thi `mod prompt print` (hỗ trợ `-k` / `--key <keyword>`):
    Hiện menu tương tác có danh sách index các prompt và yêu cầu user nhập số index để in chi tiết đầy đủ tiêu đề và nội dung.
    """
    usage = 'mod prompt print [--key | -k "<keyword>"]'
    prompts_file, prompts, candidates, keyword = _prepare_filtered_prompts(
        args,
        usage=usage,
        empty_keyword_hint="mod prompt print",
    )
    if keyword:
        header = f"{CYAN_BOLD}📄 CHỌN PROMPT ĐỂ IN CHI TIẾT — LỌC THEO TỪ KHÓA '{keyword}' ({len(candidates)}/{len(prompts)} mục){RESET}"
    else:
        header = f"{CYAN_BOLD}📄 CHỌN PROMPT ĐỂ IN CHI TIẾT ({len(candidates)} mục){RESET}"

    idx, selected = _select_prompt_from_menu(
        candidates,
        prompts_file,
        header=header,
        prompt_label=f"Nhập số index prompt muốn in chi tiết (1-{len(candidates)}, Enter/'/quit' để thoát): ",
        allow_title=False,
        cancel_msg="Đã hủy thao tác in prompt.",
        keyword=keyword,
    )
    line_count = len(selected.content.splitlines()) or 1
    print()
    print(f"{CYAN_BOLD}{'═' * 76}{RESET}")
    print(f"{CYAN_BOLD}📄 CHI TIẾT PROMPT #{selected.index}{RESET} {GRAY}(Mục [{idx}] trong danh sách){RESET}")
    print(f"{GREEN_BOLD}Tiêu đề :{RESET} {WHITE_BOLD}{selected.title}{RESET}")
    print(f"{GREEN_BOLD}Độ dài  :{RESET} {GRAY}{line_count} dòng ({len(selected.content)} ký tự){RESET}")
    print(f"{GRAY}{'─' * 76}{RESET}")
    print(selected.content)
    print(f"{CYAN_BOLD}{'═' * 76}{RESET}\n")
    sys.exit(0)


def handle_seek(args: list[str]) -> None:
    """Thực thi `mod prompt seek <keyword>`."""
    usage = 'mod prompt seek "<keyword>"'
    keyword_flag, _, positional = _parse_prompt_flags(args, usage, allow_value=False)
    keyword = keyword_flag if keyword_flag is not None else " ".join(positional).strip()
    if not keyword:
        print(f"{RED}❌ Lỗi: Thiếu từ khóa tìm kiếm.{RESET}")
        print(f"{YELLOW}💡 Cú pháp: {usage}{RESET}")
        sys.exit(1)

    prompts_file, prompts = load_prompts()
    if not prompts:
        print(f"\n{YELLOW}⚠️  Thư viện prompt hiện đang trống ({prompts_file}).{RESET}\n")
        sys.exit(0)

    kw_lower = keyword.lower()
    matched = filter_prompts_by_keyword(prompts, keyword)
    if not matched:
        print()
        print(f"{YELLOW}⚠️  Không tìm thấy prompt nào chứa từ khóa '{WHITE}{keyword}{YELLOW}' trong tiêu đề hoặc nội dung.{RESET}")
        print(f"{GRAY}💡 Gõ `mod prompt ls` để xem toàn bộ danh sách prompt.{RESET}\n")
        sys.exit(0)

    print()
    print(f"{CYAN_BOLD}🔍 KẾT QUẢ TÌM KIẾM PROMPT CHO TỪ KHÓA: '{keyword}' ({len(matched)}/{len(prompts)} mục){RESET}")
    print(f"   {GRAY}Tệp: {prompts_file}{RESET}")
    print(f"{GRAY}{'─' * 76}{RESET}")
    for idx, item in enumerate(matched, 1):
        in_title = kw_lower in item.title.lower()
        in_body = kw_lower in item.content.lower()
        if in_title and in_body:
            scope_tag = f"{GREEN}[Tiêu đề + Nội dung]{RESET}"
        elif in_title:
            scope_tag = f"{CYAN_BOLD}[Tiêu đề]{RESET}"
        else:
            scope_tag = f"{YELLOW}[Nội dung]{RESET}"

        preview = format_preview(item.content, max_len=120, focus_keyword=keyword)
        print(f"  {GREEN_BOLD}[{idx:>2}]{RESET} {WHITE_BOLD}{item.title}{RESET} {scope_tag}")
        print(f"       {GRAY}{preview}{RESET}")
    print(f"{GRAY}{'─' * 76}{RESET}")
    print(f"{GRAY}💡 Copy nhanh kết quả trên bằng: `mod prompt copy -k \"{keyword}\"`{RESET}\n")
    sys.exit(0)


def append_prompt_to_file(prompts_file: Path, title: str, content: str) -> None:
    """Ghi nối thêm một prompt (`@@@ <title>\\n<content>`) vào tệp `prompts.txt` một cách an toàn."""
    clean_title = re.sub(r"[\r\n]+", " ", title).strip()
    if not clean_title:
        raise ModCLIError(
            title="Tiêu đề prompt không hợp lệ",
            reason="Tiêu đề prompt không được để trống.",
        )

    clean_content = content.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not clean_content:
        raise ModCLIError(
            title="Nội dung prompt không hợp lệ",
            reason="Nội dung prompt không được để trống.",
        )

    for line in clean_content.split("\n"):
        if PROMPT_HEADER_RE.match(line):
            raise ModCLIError(
                title="Nội dung chứa dấu phân tách `@@@`",
                reason="Dòng bắt đầu bằng `@@@` là ký tự đánh dấu tiêu đề prompt mới trong `prompts.txt`, không thể xuất hiện ở đầu dòng nội dung.",
                suggestion="Hãy bỏ hoặc thụt lề/thay đổi dòng bắt đầu bằng `@@@` rồi thử lại.",
            )

    prompts_file.parent.mkdir(parents=True, exist_ok=True)
    block = f"@@@ {clean_title}\n{clean_content}\n"

    if not prompts_file.is_file():
        full_text = f"{DEFAULT_PROMPTS_FILE_HEADER}\n{block}"
        prompts_file.write_text(full_text, encoding="utf-8")
        return

    existing = prompts_file.read_text(encoding="utf-8-sig", errors="replace")
    newline = "\r\n" if "\r\n" in existing else "\n"
    existing_norm = existing.replace("\r\n", "\n").replace("\r", "\n")

    if not existing_norm.strip():
        updated_norm = f"{DEFAULT_PROMPTS_FILE_HEADER}\n{block}"
    else:
        trimmed = existing_norm.rstrip("\n")
        updated_norm = f"{trimmed}\n\n{block}"

    final_text = updated_norm if newline == "\n" else updated_norm.replace("\n", "\r\n")
    prompts_file.write_text(final_text, encoding="utf-8")


def handle_add(args: list[str]) -> None:
    """Thực thi `mod prompt add`: giao diện tương tác nhập Title và Content đa dòng."""
    if args:
        print(f"{YELLOW}ℹ️  `mod prompt add` chạy theo chế độ tương tác, bỏ qua tham số thừa: {' '.join(args)}{RESET}")

    prompts_file, existing_prompts = load_prompts(allow_missing_file=True)
    existing_titles = {p.title.strip().lower() for p in existing_prompts}

    print()
    print(f"{CYAN_BOLD}➕ THÊM PROMPT MỚI VÀO THƯ VIỆN{RESET}")
    print(f"   {GRAY}Tệp đích: {prompts_file} (hiện có {len(existing_prompts)} prompt){RESET}")
    print(f"{GRAY}{'─' * 76}{RESET}")

    # Bước 1: Nhập Title
    title = ""
    while True:
        try:
            raw_title = input(f"{WHITE_BOLD}Tiêu đề prompt (Title){RESET} {GRAY}(hoặc `/quit` để thoát){RESET}: ").strip()
        except (KeyboardInterrupt, EOFError):
            print(f"\n{GRAY}>>> Đã hủy thêm prompt mới.{RESET}\n")
            sys.exit(0)

        if raw_title.lower() in ("/quit", "/q", "q"):
            print(f"{GRAY}>>> Đã hủy thêm prompt mới.{RESET}\n")
            sys.exit(0)

        if raw_title.startswith("@@@"):
            raw_title = raw_title.lstrip("@").strip()

        if not raw_title:
            print(f"{YELLOW}⚠️  Tiêu đề không được để trống. Vui lòng nhập lại.{RESET}")
            continue

        if raw_title.lower() in existing_titles:
            print(f"{YELLOW}⚠️  Tiêu đề '{raw_title}' đã tồn tại trong danh sách.{RESET}")
            try:
                confirm_dup = input("Bạn vẫn muốn thêm với tiêu đề này chứ? [y/N]: ").strip().lower()
            except (KeyboardInterrupt, EOFError):
                print(f"\n{GRAY}>>> Đã hủy thêm prompt mới.{RESET}\n")
                sys.exit(0)
            if confirm_dup not in ("y", "yes"):
                continue

        title = raw_title
        break

    # Bước 2: Nhập Content đa dòng (chỉ `/end` mới lưu; `/quit` hoặc Ctrl+C để thoát)
    content = _read_multiline_prompt_content(
        heading="Nội dung prompt (Content — hỗ trợ nhiều dòng & dòng trống):",
        cancel_msg="Đã hủy thêm prompt mới.",
    )

    append_prompt_to_file(prompts_file, title, content)
    new_line_count = len(content.split("\n"))
    print(f"{GREEN_BOLD}✅ Đã lưu prompt mới thành công!{RESET}")
    print(f"   • Tiêu đề : {WHITE_BOLD}{title}{RESET}")
    print(f"   • Độ dài  : {new_line_count} dòng ({len(content)} ký tự)")
    print(f"   • Tệp lưu : {CYAN_BOLD}{prompts_file}{RESET}\n")
    sys.exit(0)


def _copy_and_announce(item: PromptItem, *, replace_value: str | None = None) -> None:
    """Copy nội dung một `PromptItem` vào clipboard (thay `{{ ... }}` nếu có `--value`/`--place`) và in thông báo."""
    replaced_count = 0
    final_content = item.content
    if replace_value is not None:
        final_content, replaced_count = replace_placeholders(item.content, replace_value)

    copy_text_to_clipboard(final_content)
    line_count = len(final_content.splitlines()) or 1
    print(f"\n{GREEN_BOLD}✅ Đã copy nội dung prompt vào clipboard!{RESET}")
    print(f"   • Tiêu đề : {WHITE_BOLD}{item.title}{RESET}")
    if replace_value is not None:
        if replaced_count > 0:
            print(f"   • Thay thế: {CYAN_BOLD}{replaced_count}{RESET} placeholder `{{ ... }}` → {WHITE}\"{replace_value}\"{RESET}")
        else:
            print(f"   • Thay thế: {GRAY}Không có placeholder `{{ ... }}` nào trong nội dung{RESET}")
    print(f"   • Độ dài  : {line_count} dòng ({len(final_content)} ký tự)")
    print(f"   • Preview : {GRAY}{format_preview(final_content, max_len=100)}{RESET}\n")


def _interactive_copy_menu(
    candidates: list[PromptItem],
    prompts_file: Path,
    *,
    keyword: str | None = None,
    replace_value: str | None = None,
) -> None:
    """
    Hiển thị menu đánh số `1..N` (tiêu đề + 1 phần nội dung) và yêu cầu user nhập
    đúng số index trong menu hoặc đúng tiêu đề (case-insensitive) để copy vào clipboard.
    """
    if keyword:
        header = f"{CYAN_BOLD}📋 CHỌN PROMPT ĐỂ COPY — LỌC THEO TỪ KHÓA '{keyword}' ({len(candidates)} mục){RESET}"
    else:
        header = f"{CYAN_BOLD}📋 CHỌN PROMPT ĐỂ COPY VÀO CLIPBOARD ({len(candidates)} mục){RESET}"

    _, selected = _select_prompt_from_menu(
        candidates,
        prompts_file,
        header=header,
        prompt_label=f"Nhập số index (1-{len(candidates)}) hoặc nhập đúng tiêu đề prompt (Enter/'/quit' để thoát): ",
        allow_title=True,
        cancel_msg="Đã hủy thao tác copy.",
        keyword=keyword,
    )
    _copy_and_announce(selected, replace_value=replace_value)
    sys.exit(0)


def _run_copy_with_keyword(
    prompts: list[PromptItem],
    prompts_file: Path,
    keyword: str,
    *,
    replace_value: str | None = None,
) -> None:
    """Thực thi logic `mod prompt copy --key <keyword>`."""
    filtered = filter_prompts_by_keyword(prompts, keyword)
    if not filtered:
        print()
        print(f"{YELLOW}⚠️  Không tìm thấy prompt nào chứa từ khóa '{WHITE}{keyword}{YELLOW}' trong tiêu đề hoặc nội dung.{RESET}")
        print(f"{GRAY}💡 Gõ `mod prompt copy` để xem toàn bộ {len(prompts)} prompt hiện có.{RESET}\n")
        sys.exit(0)
    _interactive_copy_menu(filtered, prompts_file, keyword=keyword, replace_value=replace_value)


def handle_copy(args: list[str]) -> None:
    """
    Thực thi `mod prompt copy`:
    - Không tham số: menu tương tác toàn bộ prompt.
    - `-k` / `--key <keyword>`: menu tương tác lọc theo keyword trong title hoặc content.
    - `--value` / `--place <text>`: thay mọi placeholder `{{ ... }}` trong content thành `<text>`.
    - `[prompt title]`: tìm trên các title (case-insensitive substring):
        + Khớp duy nhất 1 title -> copy ngay.
        + Khớp >= 2 title -> chạy `prompt copy --key "<title_query>"`.
    """
    usage = 'mod prompt copy [prompt_title] [--key | -k "<keyword>"] [--value | --place "<text>"]'
    keyword, replace_value, positional = _parse_prompt_flags(args, usage, allow_value=True)

    if keyword is not None and positional:
        print(f"{RED}❌ Lỗi: Không kết hợp tham số `[prompt_title]` với cờ `-k/--key` cùng lúc.{RESET}")
        print(f"{YELLOW}💡 Cú pháp: {usage}{RESET}")
        sys.exit(1)

    prompts_file, prompts = load_prompts()
    if not prompts:
        print(f"\n{YELLOW}⚠️  Thư viện prompt hiện đang trống ({prompts_file}).{RESET}")
        print(f"{GRAY}💡 Dùng `mod prompt add` để thêm prompt mới.{RESET}\n")
        sys.exit(0)

    if keyword is not None:
        _run_copy_with_keyword(prompts, prompts_file, keyword, replace_value=replace_value)
        return

    if positional:
        title_query = " ".join(positional).strip()
        if not title_query:
            _interactive_copy_menu(prompts, prompts_file, replace_value=replace_value)
            return

        query_lower = title_query.lower()
        title_matches = [p for p in prompts if query_lower in p.title.lower()]

        if len(title_matches) == 1:
            _copy_and_announce(title_matches[0], replace_value=replace_value)
            sys.exit(0)

        if len(title_matches) > 1:
            print(
                f"\n{CYAN_BOLD}ℹ️  Tìm thấy {len(title_matches)} tiêu đề prompt chứa '{title_query}' "
                f"— mở danh sách lọc `--key \"{title_query}\"`...{RESET}"
            )
            _run_copy_with_keyword(prompts, prompts_file, title_query, replace_value=replace_value)
            return

        print()
        print(f"{RED}❌ Không tìm thấy prompt nào có tiêu đề chứa '{title_query}'.{RESET}")
        print(f"{YELLOW}💡 Thử lọc cả trong nội dung: `mod prompt copy -k \"{title_query}\"` hoặc `mod prompt seek \"{title_query}\"`{RESET}\n")
        sys.exit(1)

    _interactive_copy_menu(prompts, prompts_file, replace_value=replace_value)


def main(argv: list[str] | None = None) -> None:
    raw_args = sys.argv[1:] if argv is None else list(argv)
    if not raw_args:
        print(f"{RED}❌ Lỗi: Thiếu action cho nhóm lệnh `prompt`.{RESET}")
        print(f"{YELLOW}💡 Các action hợp lệ: {', '.join(SUPPORTED_ACTIONS)}{RESET}")
        sys.exit(1)

    action = raw_args[0].strip().lower()
    remaining = raw_args[1:]

    if action in ("ls", "list"):
        handle_ls(remaining)
    elif action == "print":
        handle_print(remaining)
    elif action == "seek":
        handle_seek(remaining)
    elif action == "add":
        handle_add(remaining)
    elif action == "open":
        handle_open(remaining)
    elif action == "edit":
        handle_edit(remaining)
    elif action == "copy":
        handle_copy(remaining)
    else:
        raise InvalidActionError("prompt", action, list(SUPPORTED_ACTIONS))


if __name__ == "__main__":
    try:
        main()
    except ModCLIError:
        raise
    except KeyboardInterrupt:
        print(f"\n{GRAY}>>> Tiến trình đã bị hủy bởi người dùng.{RESET}\n")
        sys.exit(0)
