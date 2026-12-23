#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
init_folder_tree.py - Khởi tạo cấu trúc thư mục và file trống từ văn bản dạng folder tree.

Cách dùng:
    mod folder init-tree

Hỗ trợ nhập 1 dòng hoặc nhiều dòng tương tác:
- Nhấn Enter để xuống dòng.
- Nhấn Backspace ở đầu dòng để xóa dòng hiện tại / gộp lên dòng phía trên.
- Hỗ trợ phím mũi tên (↑ ↓ ← →), Home, End, Delete, Ctrl+U và dán nhiều dòng.
- Nhập `/end` trên một dòng riêng rồi nhấn Enter để xác nhận hoàn tất và tạo cấu trúc.
- Nhập `/quit` trên một dòng riêng (hoặc Ctrl+C / Ctrl+D) để hủy bỏ.
- Mọi file mới được tạo ở dạng trống (0 byte), tuyệt đối không ghi đè file đã tồn tại.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path, PureWindowsPath
import re
import sys

from colorama import Fore, Style, init

_SRC_DIR = str(Path(__file__).resolve().parents[1])
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from utils.multiline_input import (  # noqa: E402
    MultiLineBuffer as _MultiLineBuffer,
    char_width as _char_width,
    layout_logical_line as _layout_logical_line,
    read_multiline_input,
    render_editor_frame as _render_editor_frame,
)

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

if sys.platform.startswith("win") and sys.stdout is not None and getattr(sys.stdout, "isatty", lambda: False)():
    os.system("")

init(autoreset=True)

# Danh sách file đặc biệt không có phần mở rộng (đồng bộ với create_linear_path.py)
KNOWN_EXTENSIONLESS_FILES: frozenset[str] = frozenset(
    {
        "dockerfile",
        "makefile",
        "license",
        "procfile",
        "readme",
        "gemfile",
        "vagrantfile",
        "jenkinsfile",
        "cname",
        "brewfile",
        "changelog",
        "authors",
        "notice",
        "copying",
        "pipfile",
        "rakefile",
        "justfile",
        "caddyfile",
    }
)

WINDOWS_FORBIDDEN_CHARS: frozenset[str] = frozenset('<>:"|?*')
WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)

SPECIAL_SPACE_TRANSLATION = str.maketrans(
    {
        "\u00a0": " ",
        "\u2002": " ",
        "\u2003": " ",
        "\u2007": " ",
        "\u2009": " ",
    }
)

# Khớp prefix hướng dẫn (│, |, ¦, space) và nhánh nối (├──, └──, +---, \---, `---, |---)
_TREE_LINE_RE = re.compile(
    r"^(?P<guides>(?:[│|¦][ \t]*|[ \t]+)*)"
    r"(?P<branch>(?:[├└┌][─-]+|\+-+|\\-+|\|-+|`-+)[ \t]*)?"
    r"(?P<rest>.*)$"
)
_ROOT_TREE_LINE_RE = re.compile(
    r"^(?P<guides>(?:[│|¦][ \t]*|[ \t]+)*)"
    r"(?P<branch>(?:[├└┌][─-]+|\+-+|\|-+|`-+)[ \t]*)?"
    r"(?P<rest>.*)$"
)
_INLINE_COMMENT_RE = re.compile(r"\s+(?:#|//).*$")
_MARKDOWN_FENCE_RE = re.compile(r"^```[\w+-]*\s*$")
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_ONLY_GUIDES_RE = re.compile(r"^[│|¦ \t]+$")


@dataclass(frozen=True)
class TreeEntry:
    path: Path
    is_dir: bool
    display_path: str
    raw_line: str


@dataclass
class ParseResult:
    root_path: Path | None = None
    entries: list[TreeEntry] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class InitReport:
    root_path: Path
    created_dirs: list[Path] = field(default_factory=list)
    created_files: list[Path] = field(default_factory=list)
    skipped_dirs: list[Path] = field(default_factory=list)
    skipped_files: list[Path] = field(default_factory=list)
    failed_dirs: list[tuple[str, str]] = field(default_factory=list)
    failed_files: list[tuple[str, str]] = field(default_factory=list)

    @property
    def has_failures(self) -> bool:
        return bool(self.failed_dirs or self.failed_files)


@dataclass
class _ParsedNode:
    indent: int
    raw_name: str
    raw_line: str
    explicit_dir: bool
    parent_idx: int | None
    has_children: bool = False
    resolved_path: Path | None = None
    is_dir: bool = False
    error: str | None = None


def _print_input_menu() -> None:
    print()
    print(f"{Fore.CYAN}{Style.BRIGHT}🌳 KHỞI TẠO CẤU TRÚC THƯ MỤC & FILE TỪ FOLDER TREE{Style.RESET_ALL}")
    print(f"{Fore.LIGHTBLACK_EX}{'─' * 72}{Style.RESET_ALL}")
    print(f"  {Fore.WHITE}Nhập hoặc dán cấu trúc folder tree (1 dòng hoặc nhiều dòng). Ví dụ:{Style.RESET_ALL}")
    print(f"{Fore.LIGHTBLACK_EX}    D:\\project\\testing\\{Style.RESET_ALL}")
    print(f"{Fore.LIGHTBLACK_EX}    ├── src\\{Style.RESET_ALL}")
    print(f"{Fore.LIGHTBLACK_EX}    │   └── app.ts      # comment sẽ tự động bỏ qua{Style.RESET_ALL}")
    print(f"{Fore.LIGHTBLACK_EX}    └── Dockerfile{Style.RESET_ALL}")
    print(f"{Fore.LIGHTBLACK_EX}{'─' * 72}{Style.RESET_ALL}")
    print(f"  • Nhấn {Fore.YELLOW}Enter{Style.RESET_ALL} để xuống dòng; dán cả khối nhiều dòng trực tiếp được.")
    print(f"  • Nhấn {Fore.YELLOW}Backspace{Style.RESET_ALL} ở đầu dòng để xóa dòng / gộp lên dòng phía trên.")
    print(f"  • Dùng {Fore.YELLOW}↑ ↓ ← → / Home / End / Delete / Ctrl+U{Style.RESET_ALL} để di chuyển & sửa mọi dòng.")
    print(f"  • Gõ {Fore.CYAN}{Style.BRIGHT}/end{Style.RESET_ALL} trên một dòng riêng rồi nhấn {Fore.YELLOW}Enter{Style.RESET_ALL} để hoàn tất & khởi tạo.")
    print(f"  • Gõ {Fore.RED}/quit{Style.RESET_ALL} trên một dòng riêng (hoặc {Fore.RED}Ctrl+C{Style.RESET_ALL}) để hủy bỏ.")
    print(f"  • File tạo mới mặc định là {Fore.GREEN}empty (0 byte){Style.RESET_ALL}; không ghi đè file đã có.")
    print()


def read_multiline_tree_input() -> str | None:
    """Đọc văn bản folder tree nhiều dòng qua trình nhập liệu dùng chung."""
    return read_multiline_input()


def _strip_inline_comment(text: str) -> str:
    return _INLINE_COMMENT_RE.sub("", text).rstrip()


def _strip_outer_quotes(text: str) -> str:
    stripped = text.strip()
    if len(stripped) >= 2 and stripped[0] == stripped[-1] and stripped[0] in ("'", '"'):
        return stripped[1:-1].strip()
    return stripped


def _is_likely_file(name: str, explicit_dir: bool, has_children: bool) -> bool:
    if explicit_dir or has_children:
        return False

    clean = name.strip()
    if not clean:
        return False

    # Nếu có extension (vd: .cpp, .ts, .wasm, .json) -> File
    suffix = Path(clean).suffix
    if suffix and suffix != ".":
        return True

    # Dotfile (vd: .env, .gitignore, .dockerignore) -> File
    if clean.startswith(".") and clean not in (".", ".."):
        return True

    # File đặc biệt không phần mở rộng (vd: Dockerfile, Makefile, LICENSE) -> File
    if clean.lower() in KNOWN_EXTENSIONLESS_FILES:
        return True

    return False


def _validate_windows_segment(segment: str) -> str | None:
    """Kiểm tra 1 tên file/folder đơn lẻ có hợp lệ trên Windows hay không."""
    if not segment:
        return "Tên file/thư mục rỗng."
    if segment in (".", ".."):
        return f"Không cho phép đoạn đường dẫn '{segment}'."
    if any(ch in WINDOWS_FORBIDDEN_CHARS or ord(ch) < 32 for ch in segment):
        return f"Tên '{segment}' chứa ký tự không hợp lệ trên Windows (< > : \" | ? * hoặc ký tự điều khiển)."
    if segment.endswith((" ", ".")):
        return f"Tên '{segment}' không được kết thúc bằng dấu cách hoặc dấu chấm trên Windows."
    base_name = segment.split(".", 1)[0].upper()
    if base_name in WINDOWS_RESERVED_NAMES:
        return f"Tên '{segment}' trùng tên thiết bị dành riêng của Windows ({base_name})."
    return None


def _split_and_validate_child_path(raw_name: str) -> tuple[list[str] | None, str | None]:
    stripped = raw_name.strip().rstrip("/\\")
    if not stripped:
        return None, "Tên mục rỗng."
    if _WINDOWS_DRIVE_RE.match(stripped) or stripped.startswith(("/", "\\")):
        return None, f"Đường dẫn con '{raw_name}' không được là đường dẫn tuyệt đối."

    segments = [seg for seg in re.split(r"[\\/]+", stripped) if seg != ""]
    if not segments:
        return None, "Tên mục rỗng."

    for seg in segments:
        err = _validate_windows_segment(seg)
        if err:
            return None, err
    return segments, None


def _normalize_root_path(raw_root: str) -> tuple[Path | None, str | None]:
    cleaned = _strip_outer_quotes(_strip_inline_comment(raw_root))
    if not cleaned:
        return None, "Đường dẫn gốc rỗng."

    if sys.platform.startswith("win"):
        win_p = PureWindowsPath(cleaned)
        # Bỏ qua anchor (vd: D:\ hoặc \\server\share\) khi kiểm tra ký tự cấm
        parts_to_check = win_p.parts[1:] if win_p.anchor else win_p.parts
        for part in parts_to_check:
            if part in (".", ".."):
                continue
            err = _validate_windows_segment(part)
            if err:
                return None, err

    try:
        root = Path(cleaned).expanduser()
        if not root.is_absolute():
            root = Path.cwd() / root
        return Path(os.path.normpath(str(root))), None
    except Exception as exc:
        return None, f"Đường dẫn gốc không hợp lệ: {exc}"


def _prepare_lines(raw_text: str) -> list[str]:
    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.translate(SPECIAL_SPACE_TRANSLATION).expandtabs(4) for line in normalized.split("\n")]

    # Bỏ qua các dòng trống đầu/cuối
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()

    # Bỏ cặp markdown code fence ``` nếu người dùng dán nguyên khối từ Markdown
    if len(lines) >= 2 and _MARKDOWN_FENCE_RE.match(lines[0].strip()) and _MARKDOWN_FENCE_RE.match(lines[-1].strip()):
        lines = lines[1:-1]

    return lines


def parse_folder_tree(raw_text: str, default_root: Path | None = None) -> ParseResult:
    """
    Phân tích chuỗi folder tree (1 dòng hoặc nhiều dòng) thành danh sách các TreeEntry có thứ tự.
    Hỗ trợ Unicode box-drawing, ASCII tree (`+---`, `\\---`, `|`), khoảng trắng thụt lề và comment `#` / `//`.
    """
    result = ParseResult()
    lines = _prepare_lines(raw_text)
    if not lines:
        return result

    base_cwd = default_root if default_root is not None else Path.cwd()
    nodes: list[_ParsedNode] = []
    stack: list[tuple[int, int]] = []  # (indent, node_index)
    root_node: _ParsedNode | None = None
    root_raw_str = ""
    root_explicit_dir = False

    # Lọc bỏ dòng chỉ toàn khoảng trắng / đường kẻ │ / dòng comment thuần
    first_content_idx: int | None = None
    for idx, line in enumerate(lines):
        s = line.strip()
        if not s or _ONLY_GUIDES_RE.match(line) or s.startswith("#") or s.startswith("//"):
            continue
        first_content_idx = idx
        break

    if first_content_idx is None:
        return result

    first_line = lines[first_content_idx]
    first_match = _ROOT_TREE_LINE_RE.match(first_line)
    starts_with_branch = bool(first_match and first_match.group("branch"))

    if starts_with_branch:
        root_path = Path(os.path.normpath(str(base_cwd)))
        root_raw_str = str(root_path)
        root_explicit_dir = True
        start_idx = first_content_idx
    else:
        raw_root_candidate = _strip_outer_quotes(_strip_inline_comment(first_line))
        root_explicit_dir = raw_root_candidate.endswith(("/", "\\"))
        root_path, root_err = _normalize_root_path(raw_root_candidate)
        if root_err or root_path is None:
            result.errors.append((raw_root_candidate or first_line.strip(), root_err or "Đường dẫn gốc không hợp lệ."))
            return result
        root_raw_str = raw_root_candidate
        start_idx = first_content_idx + 1

    result.root_path = root_path
    root_node = _ParsedNode(
        indent=-1,
        raw_name=root_raw_str,
        raw_line=first_line if not starts_with_branch else str(root_path),
        explicit_dir=root_explicit_dir,
        parent_idx=None,
        resolved_path=root_path,
    )
    nodes.append(root_node)
    stack.append((-1, 0))

    for line in lines[start_idx:]:
        if not line.strip() or _ONLY_GUIDES_RE.match(line):
            continue

        m = _TREE_LINE_RE.match(line)
        if not m:
            continue

        guides = m.group("guides") or ""
        branch = m.group("branch") or ""
        rest = m.group("rest") or ""

        # Dòng comment thuần nằm bên trong cây thư mục
        rest_stripped = rest.strip()
        if not rest_stripped or rest_stripped.startswith("#") or rest_stripped.startswith("//"):
            continue

        clean_name = _strip_outer_quotes(_strip_inline_comment(rest)).strip()
        if not clean_name:
            continue

        indent = len(guides)
        if branch and indent < 0:
            indent = 0

        while len(stack) > 1 and stack[-1][0] >= indent:
            stack.pop()

        parent_idx = stack[-1][1]
        nodes[parent_idx].has_children = True

        node_idx = len(nodes)
        nodes.append(
            _ParsedNode(
                indent=indent,
                raw_name=clean_name,
                raw_line=line,
                explicit_dir=clean_name.endswith(("/", "\\")),
                parent_idx=parent_idx,
            )
        )
        stack.append((indent, node_idx))

    # Trường hợp chỉ có 1 dòng duy nhất (không có node con)
    if len(nodes) == 1:
        is_file = _is_likely_file(root_path.name, root_explicit_dir, has_children=False)
        result.entries.append(
            TreeEntry(
                path=root_path,
                is_dir=not is_file,
                display_path=str(root_path),
                raw_line=root_node.raw_line,
            )
        )
        return result

    # Có ít nhất 1 node con -> node gốc bắt buộc là thư mục
    nodes[0].is_dir = True
    seen_paths: dict[str, TreeEntry] = {}

    result.entries.append(
        TreeEntry(
            path=root_path,
            is_dir=True,
            display_path=str(root_path),
            raw_line=root_node.raw_line,
        )
    )
    seen_paths[os.path.normcase(os.path.normpath(str(root_path)))] = result.entries[0]

    for node in nodes[1:]:
        parent_node = nodes[node.parent_idx] if node.parent_idx is not None else nodes[0]
        is_dir = not _is_likely_file(node.raw_name.rstrip("/\\"), node.explicit_dir, node.has_children)
        node.is_dir = is_dir

        if parent_node.error or parent_node.resolved_path is None:
            node.error = f"Thư mục cha không hợp lệ ({parent_node.error or 'lỗi đường dẫn cha'})."
            if is_dir:
                result.errors.append((node.raw_name, node.error))
            else:
                result.errors.append((node.raw_name, node.error))
            continue

        segments, seg_err = _split_and_validate_child_path(node.raw_name)
        if seg_err or not segments:
            node.error = seg_err or "Tên không hợp lệ."
            display = str(parent_node.resolved_path / node.raw_name.strip())
            result.errors.append((display, node.error))
            continue

        full_path = parent_node.resolved_path.joinpath(*segments)
        node.resolved_path = full_path

        # Tạo các thư mục trung gian nếu 1 dòng chứa đường dẫn con như `src/components/App.tsx`
        if len(segments) > 1:
            mid = parent_node.resolved_path
            for seg in segments[:-1]:
                mid = mid / seg
                mid_key = os.path.normcase(os.path.normpath(str(mid)))
                if mid_key not in seen_paths:
                    entry = TreeEntry(path=mid, is_dir=True, display_path=str(mid), raw_line=node.raw_line)
                    seen_paths[mid_key] = entry
                    result.entries.append(entry)

        key = os.path.normcase(os.path.normpath(str(full_path)))
        if key in seen_paths:
            existing = seen_paths[key]
            if existing.is_dir != is_dir:
                if is_dir:
                    result.errors.append((str(full_path), "Xung đột trong cây thư mục: đường dẫn vừa khai báo là file vừa là thư mục."))
                else:
                    result.errors.append((str(full_path), "Xung đột trong cây thư mục: đường dẫn đã được khai báo là thư mục."))
            continue

        entry = TreeEntry(path=full_path, is_dir=is_dir, display_path=str(full_path), raw_line=node.raw_line)
        seen_paths[key] = entry
        result.entries.append(entry)

    return result


def _format_os_error(exc: Exception) -> str:
    if isinstance(exc, PermissionError):
        return f"Không có quyền ghi/tạo ({exc.strerror or exc})."
    if isinstance(exc, FileNotFoundError):
        return f"Không tìm thấy đường dẫn cha hoặc ổ đĩa ({exc.strerror or exc})."
    if isinstance(exc, FileExistsError):
        return f"Đã tồn tại đối tượng xung đột trên đường dẫn ({exc.strerror or exc})."
    if isinstance(exc, NotADirectoryError):
        return f"Thành phần đường dẫn cha là file, không phải thư mục ({exc.strerror or exc})."
    if isinstance(exc, IsADirectoryError):
        return f"Đường dẫn đích là thư mục, không thể tạo file trống ({exc.strerror or exc})."
    if isinstance(exc, OSError):
        return exc.strerror or str(exc)
    return str(exc)


def _norm_key(path: Path | str) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def create_tree_entries(parsed: ParseResult) -> InitReport:
    """Thực thi tạo thư mục và file trống (0 byte), không ghi đè dữ liệu hiện có."""
    root = parsed.root_path if parsed.root_path is not None else Path.cwd()
    report = InitReport(root_path=root)

    # Ghi nhận các lỗi parse/validate ngay từ đầu
    for disp, reason in parsed.errors:
        report.failed_files.append((disp, reason))

    failed_dir_keys: set[str] = set()

    dir_entries = [e for e in parsed.entries if e.is_dir]
    file_entries = [e for e in parsed.entries if not e.is_dir]

    # 1. Tạo các thư mục theo thứ tự cha -> con
    for entry in dir_entries:
        target = entry.path
        key = _norm_key(target)
        try:
            if target.exists():
                if target.is_dir():
                    report.skipped_dirs.append(target)
                else:
                    msg = "Đường dẫn đã tồn tại dưới dạng file, không thể tạo thư mục."
                    report.failed_dirs.append((str(target), msg))
                    failed_dir_keys.add(key)
                continue

            if any(_norm_key(parent) in failed_dir_keys for parent in target.parents):
                msg = "Thư mục cha không thể tạo được."
                report.failed_dirs.append((str(target), msg))
                failed_dir_keys.add(key)
                continue

            target.mkdir(parents=True, exist_ok=True)
            report.created_dirs.append(target)
        except Exception as exc:
            report.failed_dirs.append((str(target), _format_os_error(exc)))
            failed_dir_keys.add(key)

    # 2. Tạo các file rỗng (0 byte) ở chế độ exclusive 'xb'
    for entry in file_entries:
        target = entry.path
        try:
            if target.exists():
                if target.is_dir():
                    report.failed_files.append(
                        (str(target), "Đường dẫn đích đã tồn tại dưới dạng thư mục, không thể khởi tạo file empty.")
                    )
                else:
                    report.skipped_files.append(target)
                continue

            if any(_norm_key(parent) in failed_dir_keys for parent in target.parents):
                report.failed_files.append(
                    (str(target), "Không thể khởi tạo file empty vì thư mục cha tạo thất bại hoặc xung đột.")
                )
                continue

            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "xb"):
                pass

            if not target.is_file():
                report.failed_files.append(
                    (str(target), "File không tồn tại sau khi khởi tạo trống.")
                )
                continue

            report.created_files.append(target)
        except FileExistsError:
            if target.is_dir():
                report.failed_files.append(
                    (str(target), "Đường dẫn đích đã tồn tại dưới dạng thư mục, không thể khởi tạo file empty.")
                )
            else:
                report.skipped_files.append(target)
        except Exception as exc:
            report.failed_files.append((str(target), _format_os_error(exc)))

    return report


def _print_report(report: InitReport) -> None:
    print()
    print(f"{Fore.CYAN}{Style.BRIGHT}{'─' * 72}{Style.RESET_ALL}")
    print(f"{Fore.CYAN}{Style.BRIGHT}📦 KẾT QUẢ KHỞI TẠO CẤU TRÚC:{Style.RESET_ALL} {report.root_path}")
    print(f"{Fore.CYAN}{Style.BRIGHT}{'─' * 72}{Style.RESET_ALL}")

    if report.created_dirs:
        print(f"{Fore.GREEN}📁 Đã tạo mới {len(report.created_dirs)} thư mục:{Style.RESET_ALL}")
        for d in report.created_dirs:
            print(f"   {Fore.GREEN}+{Style.RESET_ALL} {d}")

    if report.created_files:
        print(f"{Fore.GREEN}📄 Đã tạo mới {len(report.created_files)} file empty (0 byte):{Style.RESET_ALL}")
        for f in report.created_files:
            print(f"   {Fore.GREEN}+{Style.RESET_ALL} {f}")

    if report.skipped_dirs:
        print(f"{Fore.LIGHTBLACK_EX}↪ Bỏ qua {len(report.skipped_dirs)} thư mục đã tồn tại:{Style.RESET_ALL}")
        for d in report.skipped_dirs:
            print(f"   {Fore.LIGHTBLACK_EX}={Style.RESET_ALL} {d}")

    if report.skipped_files:
        print(f"{Fore.YELLOW}⚠️  Bỏ qua {len(report.skipped_files)} file đã tồn tại (không ghi đè):{Style.RESET_ALL}")
        for f in report.skipped_files:
            print(f"   {Fore.YELLOW}={Style.RESET_ALL} {f}")

    if report.failed_dirs:
        print(f"{Fore.RED}{Style.BRIGHT}❌ Không thể tạo {len(report.failed_dirs)} thư mục:{Style.RESET_ALL}")
        for path_str, reason in report.failed_dirs:
            print(f"   {Fore.RED}✗{Style.RESET_ALL} {path_str} — {reason}")

    if report.failed_files:
        print(f"{Fore.RED}{Style.BRIGHT}❌ Không thể khởi tạo empty {len(report.failed_files)} file / mục:{Style.RESET_ALL}")
        for path_str, reason in report.failed_files:
            print(f"   {Fore.RED}✗{Style.RESET_ALL} {path_str} — {reason}")

    print(f"{Fore.CYAN}{Style.BRIGHT}{'─' * 72}{Style.RESET_ALL}")
    if report.has_failures:
        print(
            f"{Fore.YELLOW}⚠️  Hoàn tất nhưng có {len(report.failed_dirs)} thư mục và "
            f"{len(report.failed_files)} file/mục không thể khởi tạo.{Style.RESET_ALL}"
        )
    else:
        print(f"{Fore.GREEN}{Style.BRIGHT}✅ Khởi tạo cấu trúc thành công!{Style.RESET_ALL}")
    print()


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else list(argv)
    if args:
        print(f"{Fore.RED}❌ Lỗi: Lệnh `mod folder init-tree` không nhận tham số bổ sung: {' '.join(args)}{Style.RESET_ALL}")
        print(f"{Fore.YELLOW}💡 Cách dùng: mod folder init-tree{Style.RESET_ALL}")
        sys.exit(1)

    _print_input_menu()
    raw_text = read_multiline_tree_input()
    if raw_text is None:
        print(f"\n{Fore.LIGHTBLACK_EX}>>> Đã hủy khởi tạo folder tree (không tạo file/folder nào).{Style.RESET_ALL}\n")
        sys.exit(0)

    if not raw_text.strip():
        print(f"\n{Fore.YELLOW}⚠️  Nội dung folder tree trống; không có file/folder nào được khởi tạo.{Style.RESET_ALL}\n")
        sys.exit(0)

    parsed = parse_folder_tree(raw_text)
    if not parsed.entries and not parsed.errors:
        print(f"\n{Fore.YELLOW}⚠️  Không nhận diện được đường dẫn file/folder hợp lệ từ nội dung đã nhập.{Style.RESET_ALL}\n")
        sys.exit(0)

    if parsed.root_path is None and parsed.errors:
        print()
        print(f"{Fore.RED}{Style.BRIGHT}❌ Đường dẫn gốc không hợp lệ:{Style.RESET_ALL}")
        for path_str, reason in parsed.errors:
            print(f"   {Fore.RED}✗{Style.RESET_ALL} {path_str} — {reason}")
        print()
        sys.exit(1)

    report = create_tree_entries(parsed)
    _print_report(report)
    sys.exit(1 if report.has_failures else 0)


if __name__ == "__main__":
    main()
