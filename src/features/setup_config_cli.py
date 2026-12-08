"""
setup_config_cli.py - Quản lý cấu hình người dùng tại `%APPDATA%\\ModCLI\\setup-config.json`:
  mod setup-config [show|set|unset|reset|edit|path|secrets|wizard]
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

if sys.platform.startswith("win"):
    os.system("")

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SRC_DIR = Path(__file__).resolve().parents[1]
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from configs.app_paths import (
    get_active_env_path,
    get_setup_config_path,
    get_user_data_dir,
    get_user_env_path,
)
from configs.setup_config import (
    CONFIG_FIELDS,
    FIELD_BY_KEY,
    get_builtin_defaults,
    load_setup_config,
    normalize_config_key,
    resolve_all_effective_paths,
    save_setup_config,
)
from utils.errors import ModCLIError, handle_cli_error

C_RESET = "\033[0m"
C_BOLD = "\033[1m"
C_GREEN = "\033[92m"
C_YELLOW = "\033[93m"
C_CYAN = "\033[96m"
C_RED = "\033[91m"
C_GRAY = "\033[90m"
C_WHITE = "\033[97m"

SECRET_FIELDS = (
    ("GITHUB_GIST_TOKEN", "GitHub Personal Access Token (quyền `gist`, dùng cho `mod gist`)"),
    ("TELEGRAM_BOT_TOKEN", "Telegram Bot Token (dùng cho `mod notify --channel telegram`)"),
    ("TELEGRAM_CHAT_ID", "Telegram Chat ID nhận thông báo"),
    ("NTFY_DEFAULT_TOPIC", "Ntfy topic mặc định (tùy chọn)"),
)

FILE_PATH_KEYS = frozenset(
    {
        "unikey_path",
        "ssh_config_path",
        "antigravity_mcp_config_path",
        "codex_mcp_config_path",
        "claude_mcp_config_path",
    }
)
SET_CREATE_FLAGS = frozenset({"--mkdir", "--create", "-m", "-c"})


def _read_env_dict(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values
    for raw_line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        values[key.strip()] = val.strip().strip('"').strip("'")
    return values


def _write_env_dict(env_path: Path, updates: dict[str, str]) -> None:
    env_path.parent.mkdir(parents=True, exist_ok=True)
    existing_lines = (
        env_path.read_text(encoding="utf-8", errors="replace").splitlines()
        if env_path.is_file()
        else []
    )
    remaining = dict(updates)
    new_lines: list[str] = []

    for line in existing_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            new_lines.append(line)
            continue
        k = stripped.split("=", 1)[0].strip()
        if k in remaining:
            val = remaining.pop(k)
            if val:
                new_lines.append(f'{k}="{val}"')
        else:
            new_lines.append(line)

    for k, val in remaining.items():
        if val:
            new_lines.append(f'{k}="{val}"')

    env_path.write_text("\n".join(new_lines).rstrip() + "\n", encoding="utf-8")


def _format_source_badge(source: str, value: str) -> str:
    if not value:
        return f"{C_GRAY}[CHƯA ĐẶT]{C_RESET}"
    exists = Path(value).exists()
    state = f"{C_GREEN}TỒN TẠI{C_RESET}" if exists else f"{C_YELLOW}CHƯA TẠO{C_RESET}"
    src_map = {
        "env": f"{C_CYAN}ENV{C_RESET}",
        "config": f"{C_GREEN}USER{C_RESET}",
        "derived": f"{C_YELLOW}SUY DIỄN{C_RESET}",
        "default": f"{C_GRAY}MẶC ĐỊNH{C_RESET}",
    }
    return f"[{src_map.get(source, source)} │ {state}]"


def _normalize_user_path_value(raw_val: str) -> str:
    val = raw_val.strip().strip('"').strip("'")
    if not val:
        return ""
    if val.startswith("~"):
        return str(Path(val).expanduser())
    return os.path.normpath(val)


def action_path() -> int:
    cfg_path = get_setup_config_path()
    active_env = get_active_env_path()
    user_env = get_user_env_path()

    print(f"\n{C_CYAN}{C_BOLD}📁 VỊ TRÍ FILE CẤU HÌNH & DỮ LIỆU NGƯỜI DÙNG{C_RESET}")
    print(f"{C_GRAY}{'─' * 72}{C_RESET}")
    print(f"  USER_DATA_DIR    : {C_WHITE}{get_user_data_dir()}{C_RESET}")
    cfg_state = f"{C_GREEN}TỒN TẠI{C_RESET}" if cfg_path.is_file() else f"{C_YELLOW}CHƯA TẠO{C_RESET}"
    print(f"  setup-config.json: {C_WHITE}{cfg_path}{C_RESET} [{cfg_state}]")
    env_display = str(active_env) if active_env else f"{user_env} (chưa tạo)"
    print(f"  File .env active : {C_WHITE}{env_display}{C_RESET}")
    print(f"{C_GRAY}{'─' * 72}{C_RESET}\n")
    return 0


def action_show(args: list[str]) -> int:
    keyword: str | None = None
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ("-k", "--key", "--keyword"):
            if i + 1 >= len(args):
                raise ModCLIError(
                    title=f"Thiếu từ khóa sau cờ '{arg}'",
                    reason="Cần truyền từ khóa lọc sau cờ tìm kiếm.",
                    suggestion=f"Ví dụ: `mod setup-config show {arg} skill`",
                )
            keyword = args[i + 1].strip().lower()
            i += 2
        elif arg.startswith(("-k=", "--key=", "--keyword=")):
            keyword = arg.split("=", 1)[1].strip().lower()
            i += 1
        elif not arg.startswith("-") and keyword is None:
            keyword = arg.strip().lower()
            i += 1
        else:
            raise ModCLIError(
                title=f"Tham số không hợp lệ: '{arg}'",
                reason="`mod setup-config show` chỉ hỗ trợ cờ `-k` / `--key` / `--keyword`.",
                suggestion="Ví dụ: `mod setup-config show -k skill`",
            )

    effective, sources = resolve_all_effective_paths(auto_create=True)
    cfg_path = get_setup_config_path()

    fields = [
        f for f in CONFIG_FIELDS
        if not keyword
        or keyword in f.key.lower()
        or keyword in f.legacy_var.lower()
        or keyword in effective.get(f.key, "").lower()
    ]

    print(f"\n{C_CYAN}{C_BOLD}⚙️  CẤU HÌNH MOD CLI (setup-config.json){C_RESET}")
    print(f"{C_GRAY}   Tệp lưu trữ: {cfg_path}{C_RESET}")
    print(f"{C_GRAY}{'─' * 78}{C_RESET}")

    if not fields:
        print(f"  {C_YELLOW}ℹ️  Không tìm thấy khóa nào khớp với '{keyword}'.{C_RESET}\n")
        return 0

    for spec in fields:
        val = effective.get(spec.key, "")
        badge = _format_source_badge(sources.get(spec.key, "unset"), val)
        print(f"  {C_YELLOW}{C_BOLD}{spec.key:<28}{C_RESET} {C_GRAY}({spec.legacy_var}){C_RESET} {badge}")
        print(f"     └─ {C_WHITE}{val if val else '(chưa thiết lập)'}{C_RESET}")

    print(f"{C_GRAY}{'─' * 78}{C_RESET}")
    print(f"💡 Cập nhật nhanh: {C_CYAN}mod setup-config set <key> \"<value>\"{C_RESET} hoặc {C_CYAN}mod setup-config{C_RESET}\n")
    return 0


def _ensure_target_directory(target_path: str, is_file_key: bool) -> tuple[bool, Path]:
    """Tạo thư mục đích (hoặc thư mục cha nếu là khóa đường dẫn tệp) khi chưa tồn tại."""
    raw = Path(target_path)
    dir_to_create = raw.parent if is_file_key else raw

    if dir_to_create.is_file():
        raise ModCLIError(
            title="Không thể tạo thư mục do trùng tên tệp",
            reason=f"Đường dẫn `{dir_to_create}` đang là một tệp tin tồn tại trên đĩa.",
            suggestion="Chọn đường dẫn thư mục khác hoặc đổi tên tệp hiện có trước khi dùng `--mkdir` / `--create`.",
        )

    existed = dir_to_create.is_dir()
    try:
        dir_to_create.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ModCLIError(
            title="Không thể tạo thư mục",
            reason=f"Tạo thư mục `{dir_to_create}` thất bại: {exc}",
            suggestion="Kiểm tra lại ổ đĩa, ký tự hợp lệ và quyền ghi của thư mục.",
        ) from exc
    return (not existed), dir_to_create


def _parse_set_args(args: list[str]) -> tuple[str, str, bool]:
    """Tách `<key>`, `<value>` và cờ tạo thư mục (`--mkdir`/`--create`/`-m`/`-c`)."""
    positionals: list[str] = []
    create_missing = False

    for arg in args:
        low = arg.lower()
        if low in SET_CREATE_FLAGS:
            create_missing = True
        elif arg.startswith("-"):
            raise ModCLIError(
                title=f"Cờ không hợp lệ cho 'mod setup-config set': '{arg}'",
                reason="Subcommand `set` chỉ hỗ trợ cờ tạo thư mục `--mkdir`, `--create`, `-m` hoặc `-c`.",
                suggestion='Ví dụ: `mod setup-config set mcp_dir "D:/D-Documents/MCP" --mkdir`',
            )
        else:
            positionals.append(arg)

    if len(positionals) < 2:
        raise ModCLIError(
            title="Thiếu tham số cho 'mod setup-config set'",
            reason="Cần truyền đủ `<key>` và `<value>`.",
            suggestion='Ví dụ: `mod setup-config set skills_dir "D:/D-Documents/SKILLs" --mkdir`',
        )
    if len(positionals) > 2:
        raise ModCLIError(
            title="Thừa tham số cho 'mod setup-config set'",
            reason=f"Chỉ nhận `<key>` và `<value>`, nhưng nhận dư: {' '.join(positionals[2:])}",
            suggestion='Nếu đường dẫn có khoảng trắng, hãy bọc trong ngoặc kép: `mod setup-config set skills_dir "D:/My Skills" --mkdir`',
        )

    return positionals[0], positionals[1], create_missing


def action_set(args: list[str]) -> int:
    raw_key, raw_val, create_missing = _parse_set_args(args)
    key = normalize_config_key(raw_key)
    if not key:
        sample_keys = ", ".join(f"`{f.key}`" for f in CONFIG_FIELDS[:6])
        raise ModCLIError(
            title=f"Khóa cấu hình không tồn tại: '{raw_key}'",
            reason=f"`{raw_key}` không thuộc danh sách khóa hợp lệ trong `setup-config.json`.",
            suggestion=f"Một số khóa hợp lệ: {sample_keys}... Gõ `mod setup-config show` để xem toàn bộ danh sách.",
        )

    normalized_val = _normalize_user_path_value(raw_val)
    is_file_key = key in FILE_PATH_KEYS

    created_dir: Path | None = None
    if create_missing and normalized_val:
        was_created, target_dir = _ensure_target_directory(normalized_val, is_file_key=is_file_key)
        if was_created:
            created_dir = target_dir

    payload = load_setup_config(auto_create=True)
    payload["paths"][key] = normalized_val
    cfg_path = save_setup_config(payload)

    print(f"{C_GREEN}{C_BOLD}✅ Đã cập nhật:{C_RESET} {C_CYAN}{key}{C_RESET} = {C_WHITE}{normalized_val or '(trống)'}{C_RESET}")
    print(f"{C_GRAY}   Lưu tại: {cfg_path}{C_RESET}")

    if created_dir is not None:
        label = "thư mục cha" if is_file_key else "thư mục"
        print(f"{C_GREEN}📁 Đã tạo {label}:{C_RESET} {C_WHITE}{created_dir}{C_RESET}")

    if normalized_val and not is_file_key and not Path(normalized_val).exists():
        print(f"{C_YELLOW}⚠️  Lưu ý: Thư mục `{normalized_val}` hiện chưa tồn tại trên đĩa (thêm `--mkdir` / `--create` để tạo tự động).{C_RESET}")
    elif normalized_val and is_file_key and not Path(normalized_val).exists():
        print(f"{C_YELLOW}⚠️  Lưu ý: Tệp `{normalized_val}` hiện chưa tồn tại trên đĩa.{C_RESET}")
    return 0


def action_unset(args: list[str]) -> int:
    if len(args) < 1:
        raise ModCLIError(
            title="Thiếu tên khóa cần xóa giá trị",
            reason="Cần truyền `<key>` cho `mod setup-config unset <key>`.",
            suggestion="Ví dụ: `mod setup-config unset skills_dir`",
        )

    raw_key = args[0]
    key = normalize_config_key(raw_key)
    if not key:
        raise ModCLIError(
            title=f"Khóa cấu hình không tồn tại: '{raw_key}'",
            reason=f"`{raw_key}` không thuộc `setup-config.json`.",
            suggestion="Gõ `mod setup-config show` để xem tên khóa hợp lệ.",
        )

    payload = load_setup_config(auto_create=True)
    payload["paths"][key] = ""
    save_setup_config(payload)
    print(f"{C_GREEN}✅ Đã xóa giá trị tùy chỉnh của `{key}` (đưa về mặc định/trống).{C_RESET}")
    return 0


def action_reset(args: list[str]) -> int:
    force_yes = any(a in ("-y", "--yes") for a in args)
    if not force_yes:
        ans = input("⚠️  Khôi phục toàn bộ `setup-config.json` về mặc định sạch? [y/N]: ").strip().lower()
        if ans != "y":
            print(">>> Đã hủy thao tác reset.")
            return 0

    payload = {"schema_version": 1, "paths": get_builtin_defaults()}
    cfg_path = save_setup_config(payload)
    print(f"{C_GREEN}{C_BOLD}✅ Đã khôi phục cấu hình mặc định tại:{C_RESET} {cfg_path}")
    return 0


def action_edit() -> int:
    load_setup_config(auto_create=True)
    cfg_path = get_setup_config_path()
    try:
        subprocess.Popen(["notepad.exe", str(cfg_path)])
    except OSError as exc:
        raise ModCLIError(
            title="Không thể mở Notepad",
            reason=f"Không thể khởi chạy `notepad.exe` để mở `{cfg_path}`.",
            suggestion="Mở thủ công file cấu hình tại đường dẫn trên.",
            details=str(exc),
        ) from exc
    print(f"{C_GREEN}>>> Đã mở `{cfg_path}` trong Notepad.{C_RESET}")
    return 0


def _prompt_secret_wizard() -> None:
    user_env_path = get_user_env_path()
    active_env_path = get_active_env_path()
    current_env = _read_env_dict(active_env_path) if active_env_path else {}

    print(f"\n{C_CYAN}{C_BOLD}🔐 CẤU HÌNH API SECRETS (.env){C_RESET}")
    print(f"{C_GRAY}   Đích lưu: {user_env_path}{C_RESET}")
    print(f"{C_GRAY}   Nhấn [Enter] để giữ nguyên, nhập `clear` để xóa.{C_RESET}\n")

    updates = dict(current_env)
    changed = False
    for key, desc in SECRET_FIELDS:
        cur = current_env.get(key, "")
        masked = f"{cur[:4]}...{cur[-4:]}" if len(cur) >= 10 else ("(đã đặt)" if cur else "(chưa đặt)")
        print(f"  • {C_YELLOW}{key}{C_RESET} — {C_GRAY}{desc}{C_RESET}")
        raw = input(f"    Giá trị mới [{masked}]: ").strip()
        if not raw:
            continue
        changed = True
        updates[key] = "" if raw.lower() == "clear" else raw

    if changed:
        _write_env_dict(user_env_path, updates)
        print(f"\n{C_GREEN}✅ Đã cập nhật secrets tại:{C_RESET} {user_env_path}")
    else:
        print(f"\n{C_GRAY}ℹ️  Không có thay đổi nào ở .env.{C_RESET}")


def _prompt_field_group(title: str, category: str, paths_dict: dict[str, str], defaults: dict[str, str]) -> bool:
    print(f"\n{C_CYAN}{C_BOLD}{title}{C_RESET}")
    print(f"{C_GRAY}   Nhấn [Enter] để giữ nguyên, nhập `clear` để xóa trống.{C_RESET}\n")
    changed = False

    for spec in CONFIG_FIELDS:
        if spec.category != category:
            continue
        cur = paths_dict.get(spec.key, "") or defaults.get(spec.key, "")
        display_cur = cur if cur else "trống"
        print(f"  • {C_YELLOW}{spec.key}{C_RESET} — {C_GRAY}{spec.description}{C_RESET}")
        raw = input(f"    Đường dẫn [{display_cur}]: ").strip()
        if not raw:
            continue
        changed = True
        if raw.lower() in ("clear", "-"):
            paths_dict[spec.key] = ""
            continue
        normalized = _normalize_user_path_value(raw)
        paths_dict[spec.key] = normalized
        if normalized and spec.key not in FILE_PATH_KEYS and not Path(normalized).exists():
            mk = input(f"    {C_YELLOW}Thư mục chưa tồn tại. Tạo ngay `{normalized}`? [y/N]: {C_RESET}").strip().lower()
            if mk == "y":
                _, created = _ensure_target_directory(normalized, is_file_key=False)
                print(f"    {C_GREEN}✓ Đã tạo thư mục: {created}{C_RESET}")
    return changed


def action_wizard() -> int:
    payload = load_setup_config(auto_create=True)
    defaults = get_builtin_defaults()
    paths_dict = dict(payload["paths"])

    print(f"\n{C_CYAN}{C_BOLD}🛠️  MOD CLI — SETUP CONFIGURATION WIZARD{C_RESET}")
    print(f"{C_GRAY}   File cấu hình: {get_setup_config_path()}{C_RESET}")

    changed = _prompt_field_group("▸ Phần 1: Đường dẫn Cơ bản (End User)", "core", paths_dict, defaults)

    ans_dev = input(f"\n{C_BOLD}Bạn có muốn cấu hình đường dẫn Developer / AI Agents (`skill`, `mcp`, `code`) không? [y/N]: {C_RESET}").strip().lower()
    if ans_dev == "y":
        if _prompt_field_group("▸ Phần 2: Đường dẫn Developer & AI Agents (Tùy chọn)", "dev", paths_dict, defaults):
            changed = True
        ans_agent = input(f"\n{C_BOLD}Tùy chỉnh đường dẫn config mặc định của AI Agent / SSH (~/.ssh, ~/.gemini...)? [y/N]: {C_RESET}").strip().lower()
        if ans_agent == "y":
            if _prompt_field_group("▸ Phần 3: Đường dẫn Config AI Agents & SSH", "agent", paths_dict, defaults):
                changed = True

    if changed or not get_setup_config_path().is_file():
        payload["paths"] = paths_dict
        cfg_path = save_setup_config(payload)
        print(f"\n{C_GREEN}{C_BOLD}✅ Đã lưu `setup-config.json` tại:{C_RESET} {cfg_path}")
    else:
        print(f"\n{C_GRAY}ℹ️  Giữ nguyên các đường dẫn hiện tại.{C_RESET}")

    ans_sec = input(f"\n{C_BOLD}Bạn có muốn thiết lập API Tokens (.env cho GitHub Gist / Telegram) không? [y/N]: {C_RESET}").strip().lower()
    if ans_sec == "y":
        _prompt_secret_wizard()

    print(f"\n{C_GRAY}💡 Chạy `mod setup-config show` để kiểm tra lại toàn bộ cấu hình bất cứ lúc nào.{C_RESET}\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)

    try:
        if not args:
            return action_wizard()

        sub = args[0].lower()
        rest = args[1:]

        if sub in ("show", "list", "ls"):
            return action_show(rest)
        if sub == "set":
            return action_set(rest)
        if sub == "unset":
            return action_unset(rest)
        if sub == "reset":
            return action_reset(rest)
        if sub == "edit":
            return action_edit()
        if sub in ("path", "paths"):
            return action_path()
        if sub in ("secrets", "secret", "env"):
            _prompt_secret_wizard()
            return 0
        if sub == "wizard":
            return action_wizard()

        raise ModCLIError(
            title=f"Tham số không hợp lệ cho 'mod setup-config': '{args[0]}'",
            reason="Các subcommand hợp lệ: `show`, `set`, `unset`, `reset`, `edit`, `path`, `secrets`, `wizard` (hoặc bỏ trống để chạy wizard).",
            suggestion="Ví dụ: `mod setup-config show` hoặc `mod setup-config set skills_dir \"D:/SKILLs\"`.",
        )
    except KeyboardInterrupt:
        print(f"\n{C_YELLOW}⚠️  Đã hủy thiết lập cấu hình.{C_RESET}")
        return 1
    except ModCLIError as exc:
        handle_cli_error(exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
