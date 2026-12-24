import sys
import os
import re
import shlex
from pathlib import Path
from typing import Callable, Optional

# Enable ANSI escape sequences on Windows terminals (only when attached to an interactive console)
if sys.platform.startswith("win") and sys.stdout is not None and getattr(sys.stdout, "isatty", lambda: False)():
    os.system("")

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from configs.build_profile import filter_actions_for_profile, is_type_allowed_in_profile
from configs.commands import (
    HISTORY_ALLOWED_FLAGS_BY_COMMAND as _HISTORY_ALLOWED_FLAGS_BY_COMMAND,
    HISTORY_DEFAULT_SAFE_ACTION_FLAGS as _HISTORY_DEFAULT_SAFE_ACTION_FLAGS,
    HISTORY_SAFE_ACTIONS as _HISTORY_SAFE_ACTIONS,
    HISTORY_SAFE_GLOBAL_FLAGS as _HISTORY_SAFE_GLOBAL_FLAGS,
    HISTORY_SAFE_NO_ACTION_TYPES as _HISTORY_NO_ACTION_SAFE_TYPES,
    HISTORY_SENSITIVE_FLAG_NAMES as _HISTORY_SENSITIVE_FLAG_NAMES,
    TYPE_ACTION_MAP as _CATALOG_TYPE_ACTION_MAP,
    TYPE_DESCRIPTIONS as _CATALOG_TYPE_DESCRIPTIONS,
)
from configs.paths import MOD_HISTORY_FILE_PATH
from configs.version import get_version_info

class Colors:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    CYAN = "\033[96m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    GRAY = "\033[90m"
    WHITE = "\033[97m"
    RED = "\033[91m"
    MAGENTA = "\033[95m"

# Danh mục Type, Action và mô tả dẫn xuất trực tiếp từ Single Source of Truth `configs.commands`.
TYPE_ACTION_MAP: dict[str, list[str]] = {k: list(v) for k, v in _CATALOG_TYPE_ACTION_MAP.items()}

TYPE_DESCRIPTIONS: dict[str, str] = dict(_CATALOG_TYPE_DESCRIPTIONS)

SORTED_TYPES = sorted(TYPE_ACTION_MAP.keys())
MAX_HISTORY_ITEMS = 200


def get_type_action_map() -> dict[str, list[str]]:
    """Trả về TYPE_ACTION_MAP đã lọc theo profile hiện hành (Dev vs Packaged)."""
    return {
        t: filter_actions_for_profile(t, acts)
        for t, acts in TYPE_ACTION_MAP.items()
        if is_type_allowed_in_profile(t)
    }

# Persist-by-allowlist cho lịch sử REPL (.mod_history) — dẫn xuất từ `configs.commands`.
# Các cờ nhạy cảm và cờ toàn cục an toàn được dẫn xuất trực tiếp từ `configs.commands`.
_HISTORY_SECRET_VALUE_RE = re.compile(
    r"(?i)(?:"
    r"gh[pousr]_[A-Za-z0-9_]{12,}|"
    r"github_pat_[A-Za-z0-9_]{12,}|"
    r"sk-[A-Za-z0-9_-]{12,}|"
    r"AIza[0-9A-Za-z_-]{12,}|"
    r"bearer\s+\S+|"
    r"://[^/\s:@]+:[^/\s@]+@|"
    r"(?:\d{1,3}\.){3}\d{1,3}:\d{1,5}:[^\s:]+:[^\s:]+"
    r")"
)


def is_safe_history_command(line: str) -> bool:
    """
    Chính sách persist-by-allowlist cho `.mod_history`:
    chỉ cho phép lưu/nạp các lệnh đã được phân loại an toàn, không chứa bí mật hay dữ liệu nhạy cảm.
    """
    clean = (line or "").strip()
    if not clean or any(ch in clean for ch in ("\r", "\n", "\x00")):
        return False
    if clean.lower() in ("q", "quit", "exit", "cls", "clear", "h", "help"):
        return False
    if _HISTORY_SECRET_VALUE_RE.search(clean):
        return False

    try:
        tokens = shlex.split(clean, posix=False)
    except ValueError:
        return False
    if tokens and tokens[0].lower() == "mod":
        tokens = tokens[1:]
    if not tokens:
        return False

    for tok in tokens:
        if tok.startswith("-"):
            # Fail-closed: từ chối mọi flag có gắn giá trị inline (`--flag=value`)
            if "=" in tok:
                return False
            flag_name = tok.strip().lower()
            if flag_name in _HISTORY_SENSITIVE_FLAG_NAMES:
                return False

    # Flag toàn cục đứng một mình
    if len(tokens) == 1 and tokens[0].lower() in _HISTORY_SAFE_GLOBAL_FLAGS:
        return True

    cmd_type = tokens[0].strip().lower()
    non_flag = [t for t in tokens if not t.startswith("-")]
    flag_names = {t.strip().lower() for t in tokens if t.startswith("-")}

    # --info / --des / --help CHỈ hợp lệ trên (type) hoặc (type, known_action) thuộc SSOT bất biến
    if flag_names and flag_names.issubset({"--info", "--des", "--help"}) and cmd_type in _CATALOG_TYPE_ACTION_MAP:
        if len(non_flag) == 1:
            return True
        if len(non_flag) == 2:
            known_actions = {a.lower() for a in _CATALOG_TYPE_ACTION_MAP.get(cmd_type, ())}
            return non_flag[1].strip().lower() in known_actions
        return False

    cmd_allowed_flags = _HISTORY_ALLOWED_FLAGS_BY_COMMAND.get(cmd_type)
    if cmd_type in _HISTORY_NO_ACTION_SAFE_TYPES:
        return len(non_flag) == 1 and flag_names.issubset(cmd_allowed_flags or frozenset({"--info", "--des", "--help"}))

    if cmd_allowed_flags is not None and len(non_flag) == 1 and cmd_type in _CATALOG_TYPE_ACTION_MAP:
        return flag_names.issubset(cmd_allowed_flags)

    safe_actions = _HISTORY_SAFE_ACTIONS.get(cmd_type)
    if not safe_actions or len(non_flag) < 2:
        return False

    action = non_flag[1].strip().lower()
    if action not in safe_actions:
        return False

    # Chỉ lưu lệnh an toàn không mang đối số dữ liệu tự do (đặc biệt tránh lưu đường dẫn/secret)
    if len(non_flag) > 2:
        return False
    return flag_names.issubset(_HISTORY_DEFAULT_SAFE_ACTION_FLAGS)


def _atomic_write_history(history_path: Path, items: list[str]) -> None:
    history_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = history_path.with_name(f".{history_path.name}.tmp.{os.getpid()}")
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
        if items:
            f.write("\n".join(items) + "\n")
    os.replace(tmp_path, history_path)


def load_history() -> list[str]:
    """Nạp `.mod_history`, lọc bỏ mọi dòng cũ không đạt allowlist và ghi đè nguyên tử nếu có dòng unsafe."""
    try:
        history_path = Path(MOD_HISTORY_FILE_PATH)
        if not history_path.exists():
            return []
        with open(history_path, "r", encoding="utf-8", errors="replace") as f:
            raw_lines = [line.strip() for line in f if line.strip()]
        safe_lines = [line for line in raw_lines if is_safe_history_command(line)]
        trimmed = safe_lines[-MAX_HISTORY_ITEMS:]
        if len(safe_lines) != len(raw_lines):
            # Loại bỏ các dòng không an toàn khỏi tệp lịch sử ngay khi nạp (không tạo backup plaintext)
            _atomic_write_history(history_path, trimmed)
        return trimmed
    except Exception:
        return []


def save_history(history: list[str]) -> None:
    """Lưu danh sách lịch sử lệnh an toàn vào file `.mod_history` bằng atomic replace."""
    try:
        history_path = Path(MOD_HISTORY_FILE_PATH)
        items = [line.strip() for line in history if is_safe_history_command(line)][-MAX_HISTORY_ITEMS:]
        _atomic_write_history(history_path, items)
    except Exception:
        pass


def append_history(history: list[str], line: str) -> None:
    """Thêm một câu lệnh vào lịch sử CHỈ khi vượt qua allowlist an toàn."""
    clean_line = line.strip()
    if not is_safe_history_command(clean_line):
        return
    if history and history[-1] == clean_line:
        return
    history.append(clean_line)
    save_history(history)

def print_types_overview():
    """Hiển thị danh sách toàn bộ các type hiện có và dòng hướng dẫn ở cuối."""
    type_action_map = get_type_action_map()
    print()
    print(f"{Colors.CYAN}{Colors.BOLD}=== DANH SÁCH CÁC NHÓM LỆNH (TYPES) HIỆN CÓ ==={Colors.RESET}")
    print(f"{Colors.GRAY}{'─' * 70}{Colors.RESET}")

    for t in sorted(type_action_map.keys()):
        desc = TYPE_DESCRIPTIONS.get(t, "")
        actions = type_action_map.get(t, [])
        print(f"  {Colors.GREEN}{Colors.BOLD}{t:<8}{Colors.RESET} {Colors.GRAY}│{Colors.RESET} {Colors.WHITE}{desc:<50}{Colors.RESET}")
        if actions:
            print(f"           {Colors.GRAY}└── actions: {Colors.CYAN}{', '.join(actions)}{Colors.RESET}")

    print(f"{Colors.GRAY}{'─' * 70}{Colors.RESET}")
    print(f"{Colors.YELLOW}{Colors.BOLD}💡 Gợi ý:{Colors.RESET} Nhập {Colors.WHITE}{Colors.BOLD}'help'{Colors.RESET} hoặc {Colors.WHITE}{Colors.BOLD}'h'{Colors.RESET} để xem toàn bộ tài liệu chi tiết.")
    print(f"          Thêm {Colors.CYAN}{Colors.BOLD}'--info'{Colors.RESET} hoặc {Colors.CYAN}{Colors.BOLD}'--help'{Colors.RESET} vào sau bất kỳ lệnh nào (vd: {Colors.WHITE}gdrive sync --help{Colors.RESET}) để tra cứu cú pháp & điều kiện.")
    print(f"          Nhấn {Colors.YELLOW}[↑]/[↓]{Colors.RESET} duyệt lịch sử, nhấn {Colors.CYAN}{Colors.BOLD}[Tab]{Colors.RESET} tự động điền {Colors.GREEN}Type{Colors.RESET} & {Colors.CYAN}Action{Colors.RESET}, nhập {Colors.RED}'q'{Colors.RESET} để thoát.")
    print()

def format_buffer_colored(buffer: str) -> str:
    """
    Phân tích cú pháp chuỗi buffer và tô màu theo thời gian thực:
    - Type hợp lệ: Xanh lá đậm (\033[92;1m)
    - Action hợp lệ: Xanh ngọc đậm (\033[96;1m)
    - Tham số / cờ phía sau: Trắng sáng (\033[97m)
    - Chưa hợp lệ / đang gõ dở: Trắng (\033[97m)
    """
    if not buffer:
        return ""

    type_action_map = get_type_action_map()
    parts = buffer.split(" ", 2)
    if len(parts) == 1:
        cmd_type = parts[0]
        type_color = f"\033[92;1m{cmd_type}\033[0m" if cmd_type.lower() in type_action_map else f"\033[97m{cmd_type}\033[0m"
        return type_color
    elif len(parts) == 2:
        cmd_type, cmd_action = parts[0], parts[1]
        type_color = f"\033[92;1m{cmd_type}\033[0m" if cmd_type.lower() in type_action_map else f"\033[97m{cmd_type}\033[0m"
        valid_actions = type_action_map.get(cmd_type.lower(), [])
        action_color = f"\033[96;1m{cmd_action}\033[0m" if cmd_action.lower() in valid_actions else f"\033[97m{cmd_action}\033[0m"
        return f"{type_color} {action_color}"
    else:
        cmd_type, cmd_action, rest = parts[0], parts[1], parts[2]
        type_color = f"\033[92;1m{cmd_type}\033[0m" if cmd_type.lower() in type_action_map else f"\033[97m{cmd_type}\033[0m"
        valid_actions = type_action_map.get(cmd_type.lower(), [])
        action_color = f"\033[96;1m{cmd_action}\033[0m" if cmd_action.lower() in valid_actions else f"\033[97m{cmd_action}\033[0m"
        return f"{type_color} {action_color} \033[97m{rest}\033[0m"

def render_input_line(prompt: str, buffer: list[str], cursor_pos: int) -> None:
    """
    Đồng bộ buffer, tô màu cú pháp và định vị con trỏ terminal chính xác.
    """
    buf_str = "".join(buffer)
    colored_text = format_buffer_colored(buf_str)

    # Xóa sạch dòng hiện tại từ đầu và vẽ lại
    sys.stdout.write("\r\033[K" + prompt + colored_text)

    # Di chuyển con trỏ lùi về vị trí cursor_pos
    offset = len(buffer) - cursor_pos
    if offset > 0:
        sys.stdout.write(f"\033[{offset}D")
    sys.stdout.flush()

def get_tab_completion(
    buffer: str,
    last_was_tab: bool,
    original_prefix: str,
    cycle_idx: int,
) -> tuple[str, str, int, bool]:
    """
    Xử lý logic Tab completion thông minh:
    - NGỮ CẢNH 1: Đang ở Token 0 (Chưa có dấu cách -> Điền/Xoay vòng Type).
    - NGỮ CẢNH 2: Đã có Type -> Đang ở Token 1 (Điền/Xoay vòng Action).
    """
    type_action_map = get_type_action_map()
    sorted_types = sorted(type_action_map.keys())

    # NGỮ CẢNH 1: Đang ở Token 0 (Chưa có dấu cách -> Điền/Xoay vòng Type)
    if " " not in buffer:
        cleaned_buf = buffer.strip().lower()
        if not last_was_tab:
            if cleaned_buf in sorted_types:
                original_prefix = ""
                candidates = sorted_types
                cycle_idx = (sorted_types.index(cleaned_buf) + 1) % len(sorted_types)
                return f"{candidates[cycle_idx]}", original_prefix, cycle_idx, True
            else:
                original_prefix = cleaned_buf
                cycle_idx = 0
        else:
            cycle_idx += 1

        candidates = [t for t in sorted_types if t.startswith(original_prefix)]
        if not candidates:
            return buffer, original_prefix, cycle_idx, False

        cycle_idx = cycle_idx % len(candidates)
        return f"{candidates[cycle_idx]}", original_prefix, cycle_idx, True

    # NGỮ CẢNH 2: Đã có Type -> Đang ở Token 1 (Điền/Xoay vòng Action)
    else:
        parts = buffer.split(" ")
        cmd_type = parts[0].strip().lower()
        valid_actions = sorted(type_action_map.get(cmd_type, []))
        if not valid_actions:
            return buffer, original_prefix, cycle_idx, False

        action_part = parts[1].strip().lower() if len(parts) > 1 else ""
        rest_of_args = (" " + " ".join(parts[2:])) if len(parts) > 2 else ""

        if not last_was_tab:
            if action_part in valid_actions:
                original_prefix = ""
                candidates = valid_actions
                cycle_idx = (valid_actions.index(action_part) + 1) % len(valid_actions)
                return f"{cmd_type} {candidates[cycle_idx]}{rest_of_args}", original_prefix, cycle_idx, True
            else:
                original_prefix = action_part
                cycle_idx = 0
        else:
            cycle_idx += 1

        candidates = [a for a in valid_actions if a.startswith(original_prefix)]
        if not candidates:
            return buffer, original_prefix, cycle_idx, False

        cycle_idx = cycle_idx % len(candidates)
        selected_action = candidates[cycle_idx]
        return f"{cmd_type} {selected_action}{rest_of_args}", original_prefix, cycle_idx, True

def autocomplete_input(prompt: str, history: list[str]) -> Optional[str]:
    """
    Đọc input từ người dùng trên Windows với hỗ trợ:
    - Tab Autocomplete & Cycle
    - In-line Cursor Navigation (Left, Right, Home, End, Delete, Backspace, Insert)
    - Command History (Up, Down) với Draft Preservation
    - Real-time Syntax Highlighting
    Fallback sang input() nếu không phải Windows hoặc không import được msvcrt.
    """
    if not sys.platform.startswith("win") or not sys.stdin.isatty():
        try:
            return input(prompt)
        except (EOFError, KeyboardInterrupt):
            return None

    import msvcrt

    buffer: list[str] = []
    cursor_pos: int = 0
    last_was_tab: bool = False
    original_prefix: str = ""
    cycle_idx: int = 0
    history_index: int = len(history)
    saved_draft: str = ""

    render_input_line(prompt, buffer, cursor_pos)

    while True:
        try:
            ch = msvcrt.getwch()
        except KeyboardInterrupt:
            print()
            return None

        # 1. Handle Enter (\r or \n)
        if ch in ("\r", "\n"):
            print()
            return "".join(buffer).strip()

        # 2. Handle Ctrl+C / Ctrl+D
        elif ch in ("\x03", "\x04"):
            print()
            return None

        # 3. Handle Esc (\x1b)
        elif ch == "\x1b":
            last_was_tab = False
            if buffer:
                buffer.clear()
                cursor_pos = 0
                render_input_line(prompt, buffer, cursor_pos)
            else:
                print()
                return None

        # 4. Handle Backspace (\x08 or \x7f)
        elif ch in ("\x08", "\x7f"):
            last_was_tab = False
            if cursor_pos > 0:
                buffer.pop(cursor_pos - 1)
                cursor_pos -= 1
                render_input_line(prompt, buffer, cursor_pos)

        # 5. Handle Tab (\t or \x09)
        elif ch in ("\t", "\x09"):
            current_str = "".join(buffer)
            new_str, original_prefix, cycle_idx, matched = get_tab_completion(
                current_str, last_was_tab, original_prefix, cycle_idx
            )
            if matched:
                buffer = list(new_str)
                cursor_pos = len(buffer)
                last_was_tab = True
                render_input_line(prompt, buffer, cursor_pos)

        # 6. Handle Special Keys (Prefix \x00 or \xe0: Arrows, Home, End, Delete)
        elif ch in ("\x00", "\xe0"):
            last_was_tab = False
            sc = msvcrt.getwch()

            # Up Arrow: \x48 / 'H'
            if sc in ("H", "\x48"):
                if history:
                    if history_index == len(history):
                        saved_draft = "".join(buffer)
                    if history_index > 0:
                        history_index -= 1
                        buffer = list(history[history_index])
                        cursor_pos = len(buffer)
                        render_input_line(prompt, buffer, cursor_pos)

            # Down Arrow: \x50 / 'P'
            elif sc in ("P", "\x50"):
                if history:
                    if history_index < len(history) - 1:
                        history_index += 1
                        buffer = list(history[history_index])
                        cursor_pos = len(buffer)
                        render_input_line(prompt, buffer, cursor_pos)
                    elif history_index == len(history) - 1:
                        history_index = len(history)
                        buffer = list(saved_draft)
                        cursor_pos = len(buffer)
                        render_input_line(prompt, buffer, cursor_pos)

            # Left Arrow: \x4B / 'K'
            elif sc in ("K", "\x4B"):
                cursor_pos = max(0, cursor_pos - 1)
                render_input_line(prompt, buffer, cursor_pos)

            # Right Arrow: \x4D / 'M'
            elif sc in ("M", "\x4D"):
                cursor_pos = min(len(buffer), cursor_pos + 1)
                render_input_line(prompt, buffer, cursor_pos)

            # Home: \x47 / 'G'
            elif sc in ("G", "\x47"):
                cursor_pos = 0
                render_input_line(prompt, buffer, cursor_pos)

            # End: \x4F / 'O'
            elif sc in ("O", "\x4F"):
                cursor_pos = len(buffer)
                render_input_line(prompt, buffer, cursor_pos)

            # Delete: \x53 / 'S'
            elif sc in ("S", "\x53"):
                if cursor_pos < len(buffer):
                    buffer.pop(cursor_pos)
                    render_input_line(prompt, buffer, cursor_pos)

        # 7. Normal printable characters
        elif ch.isprintable():
            last_was_tab = False
            buffer.insert(cursor_pos, ch)
            cursor_pos += 1
            render_input_line(prompt, buffer, cursor_pos)

def run_interactive_session(
    dispatch_callback: Callable[[list[str], bool, bool], None],
    print_help_callback: Callable[[], None],
    print_version_callback: Optional[Callable[[], None]] = None,
    monitor_callback: Optional[Callable[[list[str], bool, int, int, str], None]] = None,
):
    """
    Vòng lặp tương tác chính khi user chạy lệnh `mod` không có tham số.
    """
    print(f"\n{Colors.GRAY}Đã bắt đầu phiên tương tác.{Colors.RESET}")
    print_types_overview()
    history = load_history()

    prompt = f"{Colors.GREEN}{Colors.BOLD}mod > {Colors.RESET}"

    while True:
        try:
            user_input = autocomplete_input(prompt, history)
        except KeyboardInterrupt:
            print(f"\n{Colors.GRAY}Đã thoát phiên tương tác.{Colors.RESET}")
            return

        if user_input is None:
            print(f"\n{Colors.GRAY}Đã thoát phiên tương tác.{Colors.RESET}")
            return

        user_input = user_input.strip()
        if not user_input:
            continue

        if user_input.lower() in ("exit", "q", "quit"):
            print(f"{Colors.GRAY}Đã thoát phiên tương tác.{Colors.RESET}")
            return

        if user_input.lower() in ("-v", "--version", "version"):
            if print_version_callback:
                try:
                    print_version_callback()
                except SystemExit:
                    pass
            else:
                print(get_version_info())
            print()
            continue

        if user_input.lower() in ("h", "help", "--help", "-h"):
            try:
                print_help_callback()
            except SystemExit:
                pass
            print()
            continue

        if user_input.lower() in ("type", "types", "list", "ls"):
            print_types_overview()
            continue

        if user_input.lower() in ("cls", "clear"):
            os.system("cls" if os.name == "nt" else "clear")
            print_types_overview()
            continue

        # Ghi vào lịch sử
        append_history(history, user_input)

        # Phân tách lệnh thành danh sách tham số
        try:
            args = shlex.split(user_input, posix=False)
        except Exception:
            args = user_input.split()

        # Nếu người dùng gõ cả chữ 'mod' ở đầu lệnh, tự loại bỏ
        if args and args[0].lower() == "mod":
            args = args[1:]

        if not args:
            continue

        # Hỗ trợ gõ 'mod --help' hoặc 'mod -h' trong REPL tương đương help.txt
        if len(args) == 1 and args[0].lower() in ("-h", "--help"):
            try:
                print_help_callback()
            except SystemExit:
                pass
            print()
            continue

        # Tách dispatcher flags (--info / --des / --help khi đi kèm lệnh)
        info_flag = False
        feature_args = []

        for arg in args:
            if arg in ("--info", "--des", "--help"):
                info_flag = True
            else:
                feature_args.append(arg)

        print()
        import time as _time
        _t0 = _time.perf_counter_ns()
        _exit_code = 0
        _status = "ok"
        try:
            dispatch_callback(feature_args, info_flag)
        except SystemExit as _exc:
            if _exc.code is None:
                _exit_code = 0
            elif isinstance(_exc.code, int):
                _exit_code = _exc.code
            else:
                _exit_code = 1
            _status = "ok" if _exit_code == 0 else "error"
        except KeyboardInterrupt:
            _exit_code = 130
            _status = "cancelled"
            print(f"\n{Colors.YELLOW}>>> Lệnh đã bị hủy bởi người dùng.{Colors.RESET}")
        except Exception as e:
            _exit_code = 1
            _status = "invalid_usage" if type(e).__name__ in ("InvalidTypeError", "InvalidActionError", "MissingActionError") else "error"
            print(f"{Colors.RED}❌ Lỗi: {e}{Colors.RESET}")
        finally:
            if monitor_callback is not None:
                try:
                    _dur_ms = max(0, (_time.perf_counter_ns() - _t0) // 1_000_000)
                    monitor_callback(args, info_flag, _dur_ms, _exit_code, _status)
                except Exception:
                    pass
        print()
