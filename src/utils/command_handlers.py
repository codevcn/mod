"""
Declarative Command Dispatcher & Handler Registry cho Mod CLI.

Tách toàn bộ điều phối lệnh ra khỏi `src/main.py` và tra cứu trực tiếp từ
Single Source of Truth `src/configs/commands.py` (không dùng chuỗi `if/elif` trung tâm).
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Callable

from configs import paths as cfg_paths
from configs.build_profile import filter_actions_for_profile, is_packaged_mode
from configs.commands import CommandSpec, resolve_command_spec
from features.registry import run_feature
from utils import desktop_ops
from utils.errors import (
    InvalidActionError,
    InvalidTypeError,
    MissingActionError,
    ModCLIError,
)

DEFAULT_IDE_PREFIX = "code"

CommandHandler = Callable[[CommandSpec, str | None, list[str], list[str]], None]

# (Git download aliases derived directly from CommandSpec.action_aliases in configs.commands)


def print_feature_description(cmd_type: str | None, action: str | None) -> None:
    """In tài liệu mô tả chi tiết cho `--info` / `--help` của lệnh."""
    args: list[str] = []
    if cmd_type:
        args.extend(["--type", cmd_type])
    if action:
        args.extend(["--action", action])
    sys.exit(run_feature("system_print_feature_description", args))


def _valid_actions(spec: CommandSpec) -> list[str]:
    return [act.name for act in spec.actions]


def _require_action(
    spec: CommandSpec,
    action: str | None,
    *,
    case_insensitive: bool = False,
    aliases: dict[str, str] | None = None,
    extra_accepted: set[str] | frozenset[str] = frozenset(),
) -> str:
    valid = _valid_actions(spec)
    if action is None:
        raise MissingActionError(spec.name, valid)
    candidate = action.lower() if case_insensitive else action
    normalized = aliases.get(candidate, candidate) if aliases else candidate
    if normalized not in valid and candidate not in extra_accepted and normalized not in extra_accepted:
        raise InvalidActionError(spec.name, action, valid)
    return normalized


def _simple_feature_handler(feature_key: str, *, pass_all_after_type: bool = True, refresh_paths_after: bool = False) -> CommandHandler:
    def _handler(spec: CommandSpec, action: str | None, remaining: list[str], feature_args: list[str]) -> None:
        if not spec.packaged_allowed and is_packaged_mode():
            raise InvalidTypeError(spec.name)
        args = feature_args[1:] if pass_all_after_type else remaining
        sys.exit(run_feature(feature_key, args, refresh_paths_after=refresh_paths_after))

    return _handler


def _simple_action_handler(feature_key: str, *, case_insensitive: bool = False) -> CommandHandler:
    def _handler(spec: CommandSpec, action: str | None, remaining: list[str], _feature_args: list[str]) -> None:
        resolved = _require_action(spec, action, case_insensitive=case_insensitive)
        sys.exit(run_feature(feature_key, [resolved, *remaining]))

    return _handler


# --- Command-specific handlers ---

def _handle_compress(spec: CommandSpec, action: str | None, _remaining: list[str], feature_args: list[str]) -> None:
    valid = _valid_actions(spec)
    if is_packaged_mode() and spec.packaged_requires_action:
        if action is None:
            raise MissingActionError(spec.name, valid)
        if action not in valid:
            raise InvalidActionError(spec.name, action, valid)
    elif action is not None and action not in valid:
        raise InvalidActionError(spec.name, action, valid)
    sys.exit(run_feature("compress_project", feature_args[1:]))


def _handle_edit(spec: CommandSpec, action: str | None, _remaining: list[str], _feature_args: list[str]) -> None:
    actions_map: dict[str, Callable[[], None]] = {
        "to": lambda: sys.exit(run_feature("edit_to_command")),
        "note": desktop_ops.open_note_in_notepad,
        "ssh": desktop_ops.open_ssh_config,
        "ssh-conf": desktop_ops.open_ssh_config,
        "agy-mcp-conf": lambda: sys.exit(run_feature("mcp_open_config", ["anti"])),
        "codex-mcp-conf": lambda: sys.exit(run_feature("mcp_open_config", ["codex"])),
        "claude-mcp-conf": lambda: sys.exit(run_feature("mcp_open_config", ["claude"])),
    }
    resolved = _require_action(spec, action, aliases=dict(spec.action_aliases))
    actions_map[resolved]()


def _handle_py(spec: CommandSpec, action: str | None, _remaining: list[str], _feature_args: list[str]) -> None:
    _require_action(spec, action)
    sys.exit(run_feature("setup_venv_in_project"))


def _handle_gdrive(_spec: CommandSpec, action: str | None, remaining: list[str], _feature_args: list[str]) -> None:
    args = [action, *remaining] if action is not None else list(remaining)
    sys.exit(run_feature("sync_to_gdrive", args))


def _handle_tunnel(_spec: CommandSpec, action: str | None, remaining: list[str], _feature_args: list[str]) -> None:
    args = [action, *remaining] if action is not None else list(remaining)
    sys.exit(run_feature("cloudflared_wrapper", args))


def _handle_mcp(spec: CommandSpec, action: str | None, remaining: list[str], _feature_args: list[str]) -> None:
    resolved = _require_action(spec, action)
    if resolved == "open-config":
        sys.exit(run_feature("mcp_open_config", remaining))
    sys.exit(run_feature("mcp_set", [resolved, *remaining]))


def _handle_skill(spec: CommandSpec, action: str | None, remaining: list[str], _feature_args: list[str]) -> None:
    resolved = _require_action(spec, action, case_insensitive=True, aliases=dict(spec.action_aliases))
    if resolved == "open":
        if any(a in ("-c", "--code") for a in remaining):
            desktop_ops.open_path_in_ide(cfg_paths.SKILLS_FOLDER_PATH, DEFAULT_IDE_PREFIX)
        else:
            desktop_ops.open_in_file_explorer(cfg_paths.SKILLS_FOLDER_PATH)
        return

    skill_loader_map: dict[str, str] = {
        "remove": "skill_remove",
        "off-invocation": "skill_invocation",
        "on-invocation": "skill_invocation",
        "git-commit": "skill_git_commit",
        "import": "skill_import",
        "add": "skill_add",
        "list": "skill_list",
        "list-project": "skill_list",
        "find": "skill_list",
    }
    feature_key = skill_loader_map.get(resolved, "skill_set")
    sys.exit(run_feature(feature_key, [action or resolved, *remaining]))


def _handle_keep(_spec: CommandSpec, _action: str | None, _remaining: list[str], _feature_args: list[str]) -> None:
    sys.exit(run_feature("keep_screen"))


def _handle_toast(_spec: CommandSpec, action: str | None, remaining: list[str], _feature_args: list[str]) -> None:
    args = [action, *remaining] if action is not None else list(remaining)
    sys.exit(run_feature("send_toast", args))


def _handle_dev(spec: CommandSpec, action: str | None, remaining: list[str], _feature_args: list[str]) -> None:
    valid = [a for a in _valid_actions(spec) if a not in ("aroid-ctrl", "aroid-scrcpy", "scrcpy-quit")]
    if action is None:
        raise MissingActionError(spec.name, valid)
    if action not in _valid_actions(spec):
        raise InvalidActionError(spec.name, action, valid)
    sys.exit(run_feature("dev_cli", [action, *remaining]))


def _handle_aroidkeep(_spec: CommandSpec, _action: str | None, _remaining: list[str], feature_args: list[str]) -> None:
    sys.exit(run_feature("dev_cli", ["aroid-keep", *feature_args[1:]]))


def _handle_code(spec: CommandSpec, action: str | None, remaining: list[str], _feature_args: list[str]) -> None:
    if action is None:
        desktop_ops.open_path_in_ide(cfg_paths.PROJECT_ROOT, DEFAULT_IDE_PREFIX)
        return
    if action == "ws":
        sys.exit(run_feature("open_main_ws", [DEFAULT_IDE_PREFIX, *remaining]))
    path_targets = {
        "test": cfg_paths.TESTING_FOLDER,
        "ts-template": cfg_paths.EXPRESS_TS_TEMPLATE_FOLDER,
        "js": cfg_paths.TESTING_JS_TS_FOLDER,
        "ts": cfg_paths.TESTING_JS_TS_FOLDER,
        "nestjs": cfg_paths.NESTJS_TEMPLATE_FOLDER,
        "py": cfg_paths.TESTING_PY_FOLDER,
        "ext": cfg_paths.BROWSER_EXTENSIONS_FOLDER,
    }
    target = path_targets.get(action)
    if target is None:
        raise InvalidActionError(spec.name, action, _valid_actions(spec))
    desktop_ops.open_path_in_ide(target, DEFAULT_IDE_PREFIX)


def _handle_git(spec: CommandSpec, action: str | None, remaining: list[str], _feature_args: list[str]) -> None:
    valid = filter_actions_for_profile("git", _valid_actions(spec))
    if not action:
        raise MissingActionError(spec.name, valid)
    clean_act = action.lower()
    canonical_act = spec.action_aliases.get(clean_act, clean_act)
    if canonical_act in ("dl-folder", "dl-file"):
        sys.exit(run_feature("git_download", [action, *remaining]))
    if not is_packaged_mode() and canonical_act in ("stash", "drop"):
        sys.exit(run_feature("git_stash", [action, *remaining]))
    if not is_packaged_mode() and canonical_act in ("commit", "remote"):
        sys.exit(run_feature("system_git", [action, *remaining]))
    raise InvalidActionError(spec.name, action, valid)


def _handle_run(spec: CommandSpec, action: str | None, remaining: list[str], _feature_args: list[str]) -> None:
    resolved = _require_action(spec, action)
    runners: dict[str, Callable[[], None]] = {
        "unikey": desktop_ops.run_unikey_app,
        "gen-qr": lambda: sys.exit(run_feature("gen_qr_image")),
        "keep-awake": lambda: sys.exit(run_feature("keep_server_awake", remaining)),
        "keep-screen": lambda: sys.exit(run_feature("keep_screen")),
        "lock-keyboard": lambda: sys.exit(run_feature("lock_keyboard", remaining)),
        "srt-count-line": lambda: sys.exit(run_feature("srt_count_line", remaining)),
    }
    runners[resolved]()


def _handle_file(spec: CommandSpec, action: str | None, remaining: list[str], _feature_args: list[str]) -> None:
    resolved = _require_action(spec, action, aliases=dict(spec.action_aliases))
    if resolved in ("open", "open-src"):
        if any(a in ("-c", "--code") for a in remaining):
            desktop_ops.open_path_in_ide(cfg_paths.SOURCE_FILES_FOLDER, DEFAULT_IDE_PREFIX)
        else:
            desktop_ops.open_in_file_explorer(cfg_paths.SOURCE_FILES_FOLDER)
        return
    file_loaders = {
        "create": "create_files_in_folder",
        "add-src": "add_source_file",
        "rename": "rename_files",
        "delete": "delete_files",
        "keep": "keep_files_with_ext",
    }
    sys.exit(run_feature(file_loaders[resolved], remaining))


def _handle_folder(spec: CommandSpec, action: str | None, remaining: list[str], _feature_args: list[str]) -> None:
    resolved = _require_action(spec, action)
    folder_loaders = {
        "create": "create_folders_in_path",
        "cr-linear": "create_linear_path",
        "dld-path": "set_download_path_in_chrome",
        "init-tree": "init_folder_tree",
        "merge": "merge_folders",
        "tree": "print_folder_tree",
    }
    sys.exit(run_feature(folder_loaders[resolved], remaining))


def _open_with_optional_ide(target_path: str | Path, has_code_flag: bool) -> None:
    if has_code_flag:
        desktop_ops.open_path_in_ide(target_path, DEFAULT_IDE_PREFIX)
    else:
        desktop_ops.open_in_file_explorer(target_path)


def _handle_open(spec: CommandSpec, action: str | None, remaining: list[str], _feature_args: list[str]) -> None:
    all_open_args = ([action] if action else []) + remaining
    has_code_flag = "-c" in all_open_args or "--code" in all_open_args
    clean_action = action if action not in ("-f", "--file", "-c", "--code", None) else None

    if clean_action is None:
        _open_with_optional_ide(cfg_paths.PROJECT_ROOT, has_code_flag)
        return

    direct_actions: dict[str, Callable[[], None]] = {
        "agy-mcp-conf": lambda: sys.exit(run_feature("mcp_open_config", ["anti"])),
        "agy-skills": lambda: desktop_ops.open_in_file_explorer(cfg_paths.ANTIGRAVITY_SKILLS_PATH),
        "codex-mcp-conf": lambda: sys.exit(run_feature("mcp_open_config", ["codex"])),
        "codex-skills": lambda: desktop_ops.open_in_file_explorer(cfg_paths.CODEX_SKILLS_PATH),
        "clau-mcp-conf": lambda: sys.exit(run_feature("mcp_open_config", ["claude"])),
        "clau-skills": lambda: desktop_ops.open_in_file_explorer(cfg_paths.CLAUDE_SKILLS_PATH),
        "env": desktop_ops.open_environment_variables_panel,
        "file": lambda: sys.exit(run_feature("open_file", remaining)),
        "ws": lambda: desktop_ops.open_in_file_explorer(cfg_paths.VSCODE_WORKSPACES_FOLDER),
        "appdata": lambda: desktop_ops.open_in_file_explorer(cfg_paths.APPDATA_FOLDER),
        "mcp": lambda: desktop_ops.open_in_file_explorer(cfg_paths.LOCAL_ABSOLUTE_FOLDER_PATH),
        "skills": lambda: _open_with_optional_ide(cfg_paths.SKILLS_FOLDER_PATH, has_code_flag),
        "src-files": lambda: _open_with_optional_ide(cfg_paths.SOURCE_FILES_FOLDER, has_code_flag),
        "add": lambda: sys.exit(run_feature("manage_open_aliases", ["add", *remaining])),
        "list": lambda: sys.exit(run_feature("manage_open_aliases", ["list", *remaining])),
        "rm": lambda: sys.exit(run_feature("manage_open_aliases", ["rm", *remaining])),
        "ssh-conf": desktop_ops.open_ssh_config,
    }
    canonical_action = spec.action_aliases.get(clean_action, clean_action)
    direct = direct_actions.get(canonical_action)
    if direct is not None:
        direct()
        return

    # Alias đã lưu trong open_aliases.json
    aliases_file = Path(cfg_paths.OPEN_ALIASES_FILE_PATH)
    alias_path_str = None
    if aliases_file.exists():
        try:
            with open(aliases_file, "r", encoding="utf-8") as f:
                alias_dict = json.load(f)
                if isinstance(alias_dict, dict) and clean_action in alias_dict:
                    alias_path_str = alias_dict[clean_action]
        except Exception:
            pass

    if alias_path_str:
        target_folder = Path(alias_path_str).resolve()
        if target_folder.exists() and target_folder.is_dir():
            _open_with_optional_ide(target_folder, has_code_flag)
            return
        raise ModCLIError(
            title="Thư mục Alias không tồn tại",
            reason=f"Thư mục gán cho alias '{clean_action}' không còn tồn tại trên máy tính:\n  {alias_path_str}",
            suggestion=f"Vui lòng kiểm tra lại đường dẫn hoặc cập nhật bằng: mod open add {clean_action} <đường_dẫn_mới>",
        )

    custom_path = Path(clean_action).resolve()
    if custom_path.exists():
        _open_with_optional_ide(custom_path, has_code_flag)
        return
    if "/" in clean_action or "\\" in clean_action or clean_action.startswith("."):
        raise ModCLIError(
            title="Đường dẫn không tồn tại",
            reason=f"Đường dẫn `{clean_action}` không tồn tại trên hệ thống.",
            suggestion="Vui lòng kiểm tra lại tính chính xác của đường dẫn cần mở.",
        )
    raise InvalidActionError(spec.name, clean_action, _valid_actions(spec))


def _handle_print(spec: CommandSpec, action: str | None, remaining: list[str], _feature_args: list[str]) -> None:
    resolved = _require_action(spec, action)

    def _print_ws() -> None:
        ws_path = cfg_paths.VSCODE_WORKSPACES_FOLDER
        if not ws_path or not str(ws_path).strip():
            raise ModCLIError(
                title="Chưa cấu hình đường dẫn VS Code Workspaces",
                reason="Khóa `workspaces_dir` (`VSCODE_WORKSPACES_FOLDER`) hiện chưa được thiết lập.",
                suggestion='Chạy `mod setup-config set workspaces_dir "<duong_dan_workspaces>"` hoặc `mod setup-config`.',
            )
        sys.exit(run_feature("system_print_root_folder", [ws_path]))

    def _print_dir() -> None:
        # Bảo toàn contract baseline của `mod print dir`: in thư mục chứa `src/main.py`
        # (tương đương `os.path.dirname(os.path.abspath(main.__file__))` trong Dev Mode).
        print(str(Path(__file__).resolve().parents[1]))
        sys.exit(0)

    print_actions: dict[str, Callable[[], None]] = {
        "os": lambda: sys.exit(run_feature("print_os_info")),
        "ws": _print_ws,
        "dir": _print_dir,
        "note": lambda: sys.exit(run_feature("print_useful_commands", remaining)),
        "curl": lambda: sys.exit(run_feature("print_cURL")),
        "stts": lambda: sys.exit(run_feature("system_statuses")),
        "pc-power": lambda: sys.exit(run_feature("print_pc_power", remaining)),
    }
    print_actions[resolved]()


COMMAND_HANDLERS: dict[str, CommandHandler] = {
    "aroidkeep": _handle_aroidkeep,
    "code": _handle_code,
    "compress": _handle_compress,
    "dev": _handle_dev,
    "doctor": _simple_feature_handler("doctor"),
    "edit": _handle_edit,
    "file": _handle_file,
    "find": _simple_action_handler("find_items"),
    "folder": _handle_folder,
    "gdrive": _handle_gdrive,
    "gist": _simple_action_handler("gist_cli"),
    "git": _handle_git,
    "keep": _handle_keep,
    "list": _simple_feature_handler("list_features"),
    "lock-keyboard": _simple_feature_handler("lock_keyboard"),
    "ls": _simple_feature_handler("list_features"),
    "mcp": _handle_mcp,
    "monitor": _simple_action_handler("monitor_cli", case_insensitive=True),
    "notify": _simple_action_handler("notify_cli"),
    "open": _handle_open,
    "package": _simple_feature_handler("package_cmd"),
    "paths": _simple_feature_handler("print_paths"),
    "print": _handle_print,
    "production": _simple_feature_handler("production_cmd"),
    "prompt": _simple_action_handler("prompt_cli", case_insensitive=True),
    "proxy": _simple_action_handler("test_proxy"),
    "publish": _simple_feature_handler("publish_cmd"),
    "py": _handle_py,
    "run": _handle_run,
    "seek": _simple_feature_handler("seek_features"),
    "setup-config": _simple_feature_handler("setup_config_cli", refresh_paths_after=True),
    "skill": _handle_skill,
    "toast": _handle_toast,
    "tunnel": _handle_tunnel,
    "update": _simple_feature_handler("update_cli"),
}


def dispatch_command(feature_args: list[str], info_flag: bool = False) -> None:
    """Điều phối lệnh declaratively qua `configs.commands` + `COMMAND_HANDLERS`."""
    type_included = feature_args[0] if len(feature_args) > 0 else None
    action_included = feature_args[1] if len(feature_args) > 1 else None
    remaining_args = feature_args[2:]

    if info_flag:
        pos_args = [a for a in feature_args if not a.startswith("-")]
        cmd_type = pos_args[0] if len(pos_args) > 0 else None
        cmd_action = pos_args[1] if len(pos_args) > 1 else None
        print_feature_description(cmd_type, cmd_action)

    if not type_included:
        raise InvalidTypeError("")

    spec = resolve_command_spec(type_included)
    if spec is None:
        raise InvalidTypeError(type_included)

    if not spec.packaged_allowed and is_packaged_mode():
        raise InvalidTypeError(type_included)

    handler = COMMAND_HANDLERS.get(spec.handler_key)
    if handler is None:
        raise InvalidTypeError(type_included)

    handler(spec, action_included, remaining_args, feature_args)
