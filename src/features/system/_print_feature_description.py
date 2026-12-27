import re
import sys
import os
import argparse
from pathlib import Path

# Enable ANSI escape sequences on Windows terminals
if sys.platform.startswith("win"):
    os.system("")

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from configs.build_profile import (
    filter_actions_for_profile,
    is_action_allowed_in_profile,
    is_packaged_mode,
    is_type_allowed_in_profile,
)
from configs.paths import CONTENTS_FOLDER, SRC_FOLDER, PROJECT_ROOT
from utils.errors import (
    InvalidActionError,
    InvalidTypeError,
    ModCLIError,
    VALID_TYPES,
    handle_cli_error,
)
from utils.interactive_cli import TYPE_ACTION_MAP

try:
    import yaml
except ImportError:
    yaml = None  # type: ignore[assignment]

# ANSI color codes
CYAN_BOLD = "\033[96;1m"
GREEN_BOLD = "\033[92;1m"
YELLOW = "\033[93m"
WHITE = "\033[97m"
DIM = "\033[90m"
GRAY = "\033[90m"
RESET = "\033[0m"


def render_raw_if_any(action: dict) -> bool:
    """Nếu action có raw_file hoặc raw_text, đọc và in trực tiếp."""
    if "raw_file" in action and action.get("raw_file"):
        raw_rel = action.get("raw_file")
        candidate_paths = [
            Path(SRC_FOLDER) / raw_rel,
            Path(PROJECT_ROOT) / raw_rel,
            Path(raw_rel),
        ]
        for cp in candidate_paths:
            if cp.is_file():
                with open(cp, "r", encoding="utf-8", errors="replace") as f:
                    print(f"\n{f.read().strip()}\n")
                return True
        handle_cli_error(
            ModCLIError(
                title="Không tìm thấy tệp tài liệu hướng dẫn",
                reason=f"Không tìm thấy tệp tài liệu `{raw_rel}` được tham chiếu trong `app_features.yml`.",
                suggestion="Kiểm tra lại đường dẫn `raw_file` trong `src/contents/app_features.yml`.",
            )
        )

    if "raw_text" in action and action.get("raw_text"):
        print(f"\n{action.get('raw_text').strip()}\n")
        return True

    return False


def render_action_block(action: dict):
    """Cấp 3: In chi tiết 1 action theo định dạng bảng ANSI."""
    title = action.get("title", "Không có tiêu đề")
    act_id = action.get("id", "")
    id_badge = f" [{act_id}]" if act_id else ""

    print()
    print(f"{CYAN_BOLD}--- Tính năng: {title}{id_badge} ---{RESET}")
    print(f"{GREEN_BOLD}+) Lệnh:{RESET}\t{YELLOW}{action.get('command', 'Không có')}{RESET}")
    print(f"{GREEN_BOLD}+) Tóm tắt:{RESET}\t{WHITE}{action.get('summary', 'Không có')}{RESET}")
    print(f"{GREEN_BOLD}+) Chi tiết:{RESET}\t{DIM}{action.get('details', 'Không có')}{RESET}")

    if action.get("parameters"):
        print(f"{GREEN_BOLD}+) Tham số:{RESET}\t{WHITE}{action.get('parameters')}{RESET}")
    if action.get("flags"):
        print(f"{GREEN_BOLD}+) Flags:{RESET}\t{WHITE}{action.get('flags')}{RESET}")
    if action.get("conditions"):
        print(f"{GREEN_BOLD}+) Điều kiện:{RESET}\t{DIM}{action.get('conditions')}{RESET}")
    print()


def render_type_overview(type_data: dict):
    """Cấp 2: In danh sách toàn bộ các action trong nhóm lệnh."""
    type_name = type_data.get("name", "").upper()
    desc = type_data.get("description", "")
    actions = type_data.get("actions", [])

    print()
    print(f"{CYAN_BOLD}=== NHÓM LỆNH: {type_name} ({desc}) ==={RESET}")
    print(f"{GRAY}{'─' * 70}{RESET}")

    for a in actions:
        title = a.get("title", "")
        act_id = a.get("id", "")
        badge = f" [{act_id}]" if act_id else ""
        cmd = a.get("command", "")
        summary = a.get("summary", "")

        print(f"  {GREEN_BOLD}• {title}{badge}{RESET}")
        print(f"    {DIM}Lệnh:   {RESET} {YELLOW}{cmd}{RESET}")
        print(f"    {DIM}Tóm tắt:{RESET} {WHITE}{summary}{RESET}")
        print()

    print(f"{CYAN_BOLD}💡 Xem chi tiết từng lệnh:{RESET} Gõ {WHITE}mod {type_data.get('name')} <action> --info{RESET} {DIM}(hoặc --help){RESET}")
    print(f"{GRAY}{'─' * 70}{RESET}")
    print()


def render_global_overview(data: dict):
    """Cấp 1: In thông tin toàn cục của Mod CLI."""
    mod_tool = data.get("mod_tool", {})
    dispatcher_flags = mod_tool.get("dispatcher_flags", [])
    types = mod_tool.get("types", [])

    print()
    print(f"{CYAN_BOLD}{'=' * 68}{RESET}")
    print(f"{CYAN_BOLD}🚀 Mod CLI (mod) — Bộ Công Cụ Tự Động Hóa & Tiện Ích Đa Năng{RESET}")
    print(f"{CYAN_BOLD}{'=' * 68}{RESET}")
    print(f"{GREEN_BOLD}+) Cú pháp chung:{RESET} {YELLOW}mod <type> <action> [tham_số...] [flags]{RESET}")
    print(f"{GREEN_BOLD}+) Chế độ tương tác:{RESET} {WHITE}Chạy 'mod' không tham số để vào REPL + Tab Autocomplete.{RESET}")
    print()
    print(f"{YELLOW}Các cờ điều phối toàn cục (Dispatcher Flags):{RESET}")
    for df in dispatcher_flags:
        flag_str = df.get("flag", "")
        desc = df.get("description", "")
        print(f"  {GREEN_BOLD}{flag_str:<22}{RESET} : {WHITE}{desc}{RESET}")
    print()
    print(f"{YELLOW}Danh sách nhóm lệnh (Types):{RESET}")
    for t in types:
        t_name = t.get("name", "")
        if not is_type_allowed_in_profile(t_name):
            continue
        t_desc = t.get("description", "")
        print(f"  {GREEN_BOLD}{t_name:<10}{RESET} : {WHITE}{t_desc}{RESET}")
    print()
    print(f"{CYAN_BOLD}💡 Tra cứu chi tiết:{RESET} Gõ {WHITE}mod <type> --info{RESET} hoặc {WHITE}mod <type> <action> --info{RESET} {DIM}(hỗ trợ --help){RESET}")
    print(f"{CYAN_BOLD}{'=' * 68}{RESET}")
    print()


def _extract_bracket_subcommands(sub_cmd_without_mod: list[str]) -> set[str]:
    """
    Trích xuất các subcommand liệt kê trong ngoặc `[a|b <arg>|c]` ngay sau `<type>`.
    Ví dụ: `setup-config [show|set <k> <v>|unset]` -> `{"show", "set", "unset"}`.
    """
    if len(sub_cmd_without_mod) < 2:
        return set()
    tail = " ".join(sub_cmd_without_mod[1:]).strip()
    if not tail.startswith("["):
        return set()

    depth = 0
    end_idx = -1
    for i, ch in enumerate(tail):
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                end_idx = i
                break
    if end_idx <= 1:
        return set()

    inner = tail[1:end_idx]
    branches: list[str] = []
    cur: list[str] = []
    b_depth = 0
    for ch in inner:
        if ch in "[<(":
            b_depth += 1
        elif ch in "]>)":
            b_depth = max(0, b_depth - 1)
        if ch == "|" and b_depth == 0:
            branches.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if cur:
        branches.append("".join(cur).strip())

    names: set[str] = set()
    for br in branches:
        if not br:
            continue
        first = br.split()[0].strip()
        if first and not first.startswith(("<", "[", "-")):
            names.add(first.lower())
    return names


def is_command_match(command_str: str, cmd_type: str, cmd_action: str | None) -> bool:
    """
    Kiểm tra xem command_str (có thể chứa alias '|') có khớp với cmd_type và cmd_action không.
    """
    if not command_str:
        return False

    sub_cmds = [c.strip() for c in command_str.split("|")]

    for sub_cmd in sub_cmds:
        tokens = sub_cmd.split()
        if tokens and tokens[0] == "mod":
            tokens = tokens[1:]

        yaml_type = tokens[0] if len(tokens) > 0 else None
        yaml_action = (
            tokens[1]
            if len(tokens) > 1
            and not tokens[1].startswith("<")
            and not tokens[1].startswith("[")
            and not tokens[1].startswith("-")
            else None
        )

        if cmd_action:
            if yaml_type == cmd_type and yaml_action == cmd_action:
                return True
            if yaml_type == cmd_type and cmd_action.lower() in _extract_bracket_subcommands(tokens):
                return True
            # Khớp chuỗi alias chính xác theo ranh giới từ
            if re.search(rf"(?<!\S)mod\s+{re.escape(cmd_type)}\s+{re.escape(cmd_action)}(?!\S)", sub_cmd):
                return True
        else:
            if yaml_type == cmd_type and yaml_action is None:
                return True

    return False


# Chuẩn hóa alias cho type và (type, action) -> tên action chuẩn trong app_features.yml
TYPE_ALIASES = {
    "path": "paths",
    "ls": "list",
}

ACTION_ALIASES = {
    ("dev", "aroid-ctrl"): "aroid-control",
    ("dev", "aroid-scrcpy"): "aroid-control",
    ("dev", "scrcpy-quit"): "scrcpy-exit",
    ("edit", "clau-mcp-conf"): "claude-mcp-conf",
    ("edit", "ssh-conf"): "ssh",
    ("file", "open-source"): "open-src",
    ("gdrive", "link"): "url",
    ("gdrive", "ls"): "list",
    ("git", "dld-file"): "dl-file",
    ("git", "dld-folder"): "dl-folder",
    ("git", "download-file"): "dl-file",
    ("git", "download-folder"): "dl-folder",
    ("git", "drop-stash"): "drop",
    ("git", "stashes"): "stash",
    ("open", "aliases"): "list",
    ("open", "del"): "rm",
    ("open", "ls"): "list",
    ("open", "mcps"): "mcp",
    ("open", "remove"): "rm",
    ("open", "skill"): "skills",
    ("open", "source-file"): "src-files",
    ("open", "source-files"): "src-files",
    ("open", "src-file"): "src-files",
    ("setup-config", "env"): "secrets",
    ("setup-config", "list"): "show",
    ("setup-config", "ls"): "show",
    ("setup-config", "paths"): "path",
    ("setup-config", "secret"): "secrets",
    ("skill", "commit"): "git-commit",
    ("skill", "list-prj"): "list-project",
    ("skill", "ls"): "list",
    ("skill", "ls-prj"): "list-project",
    ("skill", "ls-project"): "list-project",
    ("skill", "off-invo"): "off-invocation",
    ("skill", "on-invo"): "on-invocation",
    ("skill", "p"): "project",
    ("skill", "prj"): "project",
    ("skill", "rm"): "remove",
    ("skill", "search"): "find",
}


def print_feature_description(cmd_type: str | None, action: str | None):
    if yaml is None:
        handle_cli_error(
            ModCLIError(
                title="Thiếu thư viện PyYAML",
                reason="Chưa cài đặt thư viện `pyyaml` cần thiết để đọc catalog tính năng.",
                suggestion="Chạy `pip install -r requirements.txt` hoặc `pip install pyyaml`.",
            )
        )

    yaml_path = os.path.join(CONTENTS_FOLDER, "app_features.yml")
    if not os.path.exists(yaml_path):
        handle_cli_error(
            ModCLIError(
                title="Không tìm thấy tệp catalog tính năng",
                reason=f"Không tìm thấy `{yaml_path}`.",
                suggestion="Khôi phục tệp `src/contents/app_features.yml` hoặc kiểm tra cấu hình `CONTENTS_FOLDER`.",
            )
        )

    try:
        with open(yaml_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        types = data.get("mod_tool", {}).get("types", [])

        # CẤP 1: Tra cứu toàn cục (mod --info)
        if not cmd_type and not action:
            render_global_overview(data)
            sys.exit(0)

        cmd_type_norm = cmd_type.lower() if cmd_type else cmd_type
        if cmd_type_norm in TYPE_ALIASES:
            cmd_type = TYPE_ALIASES[cmd_type_norm]
        else:
            cmd_type = cmd_type_norm

        if cmd_type and not is_type_allowed_in_profile(cmd_type):
            handle_cli_error(InvalidTypeError(cmd_type_norm or cmd_type))

        if action:
            action_norm = action.lower()
            action = ACTION_ALIASES.get((cmd_type, action_norm), action_norm)

        # Tìm type trong danh sách
        target_type = None
        for t in types:
            if t.get("name") == cmd_type:
                target_type = t
                break

        if not target_type:
            if cmd_type_norm not in VALID_TYPES:
                handle_cli_error(InvalidTypeError(cmd_type_norm))
            handle_cli_error(
                ModCLIError(
                    title=f"Chưa có tài liệu cho nhóm lệnh '{cmd_type}'",
                    reason=f"Nhóm lệnh `{cmd_type}` hợp lệ nhưng chưa được khai báo trong `app_features.yml`.",
                    suggestion=f"Bổ sung định nghĩa cho `{cmd_type}` trong `src/contents/app_features.yml` hoặc gõ `mod --help`.",
                )
            )

        actions = target_type.get("actions", [])
        if is_packaged_mode():
            if cmd_type == "compress":
                actions = [a for a in actions if a.get("command", "").strip() != "mod compress [output_path]"]
            elif cmd_type == "git":
                actions = [
                    a
                    for a in actions
                    if any(
                        is_command_match(a.get("command", ""), "git", kept)
                        for kept in filter_actions_for_profile("git", TYPE_ACTION_MAP.get("git", []))
                    )
                ]

        # CẤP 2: Tra cứu cấp nhóm lệnh (mod <type> --info)
        if cmd_type and not action:
            if not is_packaged_mode():
                for a in actions:
                    if is_command_match(a.get("command", ""), cmd_type, None):
                        if render_raw_if_any(a):
                            sys.exit(0)
                        if len(actions) == 1:
                            render_action_block(a)
                            sys.exit(0)

            filtered_type = dict(target_type)
            filtered_type["actions"] = actions
            render_type_overview(filtered_type)
            sys.exit(0)

        if not is_action_allowed_in_profile(cmd_type, action):
            valid_actions = filter_actions_for_profile(cmd_type, TYPE_ACTION_MAP.get(cmd_type, []))
            handle_cli_error(InvalidActionError(cmd_type, action, valid_actions))

        # CẤP 3: Tra cứu cấp action cụ thể (mod <type> <action> --info)
        target_action = None
        for a in actions:
            if is_command_match(a.get("command", ""), cmd_type, action):
                target_action = a
                break

        if target_action:
            if render_raw_if_any(target_action):
                sys.exit(0)
            render_action_block(target_action)
            sys.exit(0)

        valid_actions = filter_actions_for_profile(cmd_type, TYPE_ACTION_MAP.get(cmd_type, []))
        if action in valid_actions:
            handle_cli_error(
                ModCLIError(
                    title=f"Chưa có tài liệu riêng cho 'mod {cmd_type} {action}'",
                    reason=f"Action `{action}` có trong nhóm `{cmd_type}` nhưng chưa được tách mục mô tả riêng trong `app_features.yml`.",
                    suggestion=f"Chạy `mod {cmd_type} --info` để xem tài liệu tổng quan của nhóm `{cmd_type}`.",
                )
            )
        handle_cli_error(InvalidActionError(cmd_type, action, valid_actions))

    except Exception as e:
        handle_cli_error(
            ModCLIError(
                title="Lỗi đọc tài liệu tính năng YAML",
                reason="Không thể phân tích cú pháp từ `src/contents/app_features.yml`.",
                suggestion="Kiểm tra lại cú pháp YAML trong `src/contents/app_features.yml`.",
                details=str(e),
            )
        )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Print feature description.")
    parser.add_argument("--type", type=str, default=None, help="Command type")
    parser.add_argument("--action", type=str, default=None, help="Command action")
    args = parser.parse_args(argv)

    print_feature_description(args.type, args.action)


if __name__ == "__main__":
    main()
