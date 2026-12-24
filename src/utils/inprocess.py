"""Helper điều phối In-Process cho Mod CLI (thay thế subprocess python/py)."""

from __future__ import annotations

import importlib
import sys
from typing import Callable

# Bản đồ ownership tường minh cho các binding từ `configs.paths` (sinh & kiểm chứng từ AST).
# Không quét toàn bộ `sys.modules` và không suy đoán ownership bằng equality của giá trị.
EXPLICIT_RUNTIME_PATH_BINDINGS: tuple[tuple[str, str, str], ...] = (
    ("features.add_source_file", "SOURCE_FILES_FOLDER", "SOURCE_FILES_FOLDER"),
    ("features.compress_project", "PROJECT_ROOT", "PROJECT_ROOT"),
    ("features.create_files_in_folder", "SOURCE_FILES_FOLDER", "SOURCE_FILES_FOLDER"),
    ("features.doctor", "CONTENTS_FOLDER", "CONTENTS_FOLDER"),
    ("features.doctor", "PROJECT_ROOT", "PROJECT_ROOT"),
    ("features.gen_qr_image", "APPDATA_FOLDER", "APPDATA_FOLDER"),
    ("features.git_stash", "PROJECT_ROOT", "PROJECT_ROOT"),
    ("features.manage_open_aliases", "OPEN_ALIASES_FILE_PATH", "OPEN_ALIASES_FILE_PATH"),
    ("features.mcp_open_config", "ANTIGRAVITY_MCP_CONFIG_PATH", "ANTIGRAVITY_MCP_CONFIG_PATH"),
    ("features.mcp_open_config", "CODEX_MCP_CONFIG_PATH", "CODEX_MCP_CONFIG_PATH"),
    ("features.mcp_open_config", "CLAUDE_MCP_CONFIG_PATH", "CLAUDE_MCP_CONFIG_PATH"),
    ("features.mcp_set", "LOCAL_ABSOLUTE_FOLDER_PATH", "LOCAL_ABSOLUTE_FOLDER_PATH"),
    ("features.open_main_ws", "VSCODE_MAIN_WS_FOLDER", "VSCODE_MAIN_WS_FOLDER"),
    ("features.print_cURL", "CONTENTS_FOLDER", "CONTENTS_FOLDER"),
    ("features.print_pc_power", "APPDATA_FOLDER", "APPDATA_FOLDER"),
    ("features.print_useful_commands", "CONTENTS_FOLDER", "CONTENTS_FOLDER"),
    ("features.print_useful_commands", "APPDATA_FOLDER", "APPDATA_FOLDER"),
    ("features.prompt_cli", "TEMPLATE_REPLACER_FOLDER", "TEMPLATE_REPLACER_FOLDER"),
    ("features.seek_features", "CONTENTS_FOLDER", "CONTENTS_FOLDER"),
    ("features.send_toast", "TOAST_SOUND_AUDIO_FILE_PATH", "TOAST_SOUND_AUDIO_FILE_PATH"),
    ("features.set_download_path_in_chrome", "CHROME_USER_DATA_DIR", "CHROME_USER_DATA_DIR"),
    ("features.set_download_path_in_chrome", "DEFAULT_DOWNLOAD_DIR", "DEFAULT_DOWNLOAD_DIR"),
    ("features.skill_add", "SKILLS_FOLDER_PATH", "SKILLS_FOLDER_PATH"),
    ("features.skill_git_commit", "SKILLS_FOLDER_PATH", "SKILLS_FOLDER_PATH"),
    ("features.skill_import", "ANTIGRAVITY_SKILLS_PATH", "ANTIGRAVITY_SKILLS_PATH"),
    ("features.skill_import", "CLAUDE_SKILLS_PATH", "CLAUDE_SKILLS_PATH"),
    ("features.skill_import", "CODEX_SKILLS_PATH", "CODEX_SKILLS_PATH"),
    ("features.skill_import", "SKILLS_FOLDER_PATH", "SKILLS_FOLDER_PATH"),
    ("features.skill_invocation", "SKILLS_FOLDER_PATH", "SKILLS_FOLDER_PATH"),
    ("features.skill_invocation", "ANTIGRAVITY_SKILLS_PATH", "ANTIGRAVITY_SKILLS_PATH"),
    ("features.skill_invocation", "CODEX_SKILLS_PATH", "CODEX_SKILLS_PATH"),
    ("features.skill_invocation", "CLAUDE_SKILLS_PATH", "CLAUDE_SKILLS_PATH"),
    ("features.skill_list", "SKILLS_FOLDER_PATH", "SKILLS_FOLDER_PATH"),
    ("features.skill_list", "ANTIGRAVITY_SKILLS_PATH", "ANTIGRAVITY_SKILLS_PATH"),
    ("features.skill_list", "CODEX_SKILLS_PATH", "CODEX_SKILLS_PATH"),
    ("features.skill_list", "CLAUDE_SKILLS_PATH", "CLAUDE_SKILLS_PATH"),
    ("features.skill_remove", "SKILLS_FOLDER_PATH", "SKILLS_FOLDER_PATH"),
    ("features.skill_remove", "ANTIGRAVITY_SKILLS_PATH", "ANTIGRAVITY_SKILLS_PATH"),
    ("features.skill_remove", "CODEX_SKILLS_PATH", "CODEX_SKILLS_PATH"),
    ("features.skill_remove", "CLAUDE_SKILLS_PATH", "CLAUDE_SKILLS_PATH"),
    ("features.skill_set", "SKILLS_FOLDER_PATH", "SKILLS_FOLDER_PATH"),
    ("features.skill_set", "ANTIGRAVITY_SKILLS_PATH", "ANTIGRAVITY_SKILLS_PATH"),
    ("features.skill_set", "CODEX_SKILLS_PATH", "CODEX_SKILLS_PATH"),
    ("features.skill_set", "CLAUDE_SKILLS_PATH", "CLAUDE_SKILLS_PATH"),
    ("features.system._git", "PROJECT_ROOT", "PROJECT_ROOT"),
    ("features.system._print_content", "CONTENTS_FOLDER", "CONTENTS_FOLDER"),
    ("features.system._print_feature_description", "CONTENTS_FOLDER", "CONTENTS_FOLDER"),
    ("features.system._print_feature_description", "SRC_FOLDER", "SRC_FOLDER"),
    ("features.system._print_feature_description", "PROJECT_ROOT", "PROJECT_ROOT"),
    ("features.system._statuses", "CONTENTS_FOLDER", "CONTENTS_FOLDER"),
    ("utils.interactive_cli", "MOD_HISTORY_FILE_PATH", "MOD_HISTORY_FILE_PATH"),
    ("utils.notifications.toast_notifier", "TOAST_SOUND_AUDIO_FILE_PATH", "TOAST_SOUND_AUDIO_FILE_PATH"),
)

_DYNAMIC_BINDINGS: list[tuple[str, str, str]] = []


def register_runtime_path_binding(module_name: str, attr_name: str, config_key: str | None = None) -> None:
    """Đăng ký tường minh 1 binding đường dẫn runtime để cập nhật khi reload cấu hình."""
    entry = (module_name, attr_name, config_key or attr_name)
    if entry not in _DYNAMIC_BINDINGS and entry not in EXPLICIT_RUNTIME_PATH_BINDINGS:
        _DYNAMIC_BINDINGS.append(entry)


def unregister_runtime_path_binding(module_name: str, attr_name: str, config_key: str | None = None) -> None:
    """Gỡ đăng ký binding động (phục vụ teardown/test)."""
    entry = (module_name, attr_name, config_key or attr_name)
    if entry in _DYNAMIC_BINDINGS:
        _DYNAMIC_BINDINGS.remove(entry)


def refresh_runtime_path_bindings() -> None:
    """
    Nạp lại `configs.paths` và CHỈ cập nhật các binding đã khai báo tường minh trong
    `EXPLICIT_RUNTIME_PATH_BINDINGS` (cùng dynamic registrations).
    Tuyệt đối không ghi đè biến unrelated trùng tên hay trùng giá trị.
    """
    import configs.paths as paths_mod

    importlib.reload(paths_mod)
    new_values = paths_mod.__dict__

    all_bindings = (*EXPLICIT_RUNTIME_PATH_BINDINGS, *_DYNAMIC_BINDINGS)
    for mod_name, attr_name, config_key in all_bindings:
        if config_key not in new_values:
            continue
        target_names = ("main", "__main__") if mod_name == "main" else (mod_name,)
        for tname in target_names:
            mod = sys.modules.get(tname)
            if mod is None or mod is paths_mod or not hasattr(mod, "__dict__"):
                continue
            if tname == "__main__" and not str(getattr(mod, "__file__", "")).replace("\\", "/").endswith("/src/main.py"):
                continue
            mod.__dict__[attr_name] = new_values[config_key]


def run_inprocess(
    runner: Callable[[], object],
    prog_name: str,
    args: list[str] | None = None,
    *,
    refresh_paths_after: bool = False,
) -> int:
    """
    Thực thi hàm entrypoint của feature ngay trong tiến trình hiện tại:
    - Tạm thời gán `sys.argv = [prog_name, *args]` để `sys.argv` / `argparse` hoạt động chuẩn.
    - Bắt `SystemExit` trả về mã thoát nguyên thay vì chấm dứt phiên REPL.
    """
    old_argv = sys.argv[:]
    sys.argv = [prog_name, *(args or [])]
    try:
        result = runner()
        if isinstance(result, int):
            return result
        return 0
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        if isinstance(code, int):
            return code
        if str(code).strip():
            print(code, file=sys.stderr)
        return 1
    finally:
        sys.argv = old_argv
        if refresh_paths_after:
            try:
                refresh_runtime_path_bindings()
            except Exception:
                pass
