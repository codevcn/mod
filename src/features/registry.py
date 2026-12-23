"""
Bảng đăng ký tường minh toàn bộ Feature Modules phục vụ In-Process Dispatch và PyInstaller static analysis.
"""

from __future__ import annotations

from typing import Callable

from utils.inprocess import run_inprocess

# Các loader trả về entrypoint callable của từng feature script.
# Dùng lazy explicit imports theo từng module để startup của `mod` nhanh
# đồng thời giúp PyInstaller phân tích tĩnh nhận diện đầy đủ tất cả dependencies.

def _load_add_source_file() -> Callable:
    from features import add_source_file
    return add_source_file.main

def _load_cloudflared_wrapper() -> Callable:
    from features.cloudflare import cloudflared_wrapper
    return cloudflared_wrapper.main

def _load_compress_project() -> Callable:
    from features import compress_project
    return compress_project.main

def _load_create_files_in_folder() -> Callable:
    from features import create_files_in_folder
    return create_files_in_folder.main

def _load_create_folders_in_path() -> Callable:
    from features import create_folders_in_path
    return create_folders_in_path.main

def _load_create_linear_path() -> Callable:
    from features import create_linear_path
    return create_linear_path.main

def _load_delete_files() -> Callable:
    from features import delete_files
    return delete_files.main

def _load_dev_cli() -> Callable:
    from features.dev import dev_cli
    return dev_cli.main

def _load_doctor() -> Callable:
    from features import doctor
    return doctor.main

def _load_edit_to_command() -> Callable:
    from features import edit_to_command
    return edit_to_command.main

def _load_find_items() -> Callable:
    from features import find_items
    return find_items.main

def _load_gen_qr_image() -> Callable:
    from features import gen_qr_image
    return gen_qr_image.main

def _load_gist_cli() -> Callable:
    from features.gist import gist_cli
    return gist_cli.main

def _load_git_download() -> Callable:
    from features import git_download
    return git_download.main

def _load_git_stash() -> Callable:
    from features import git_stash
    return git_stash.main

def _load_init_folder_tree() -> Callable:
    from features import init_folder_tree
    return init_folder_tree.main

def _load_keep_files_with_ext() -> Callable:
    from features import keep_files_with_ext
    return keep_files_with_ext.main

def _load_keep_screen() -> Callable:
    from features import keep_screen
    return keep_screen.main

def _load_keep_server_awake() -> Callable:
    from features import keep_server_awake
    return keep_server_awake.main

def _load_list_features() -> Callable:
    from features import list_features
    return list_features.main

def _load_lock_keyboard() -> Callable:
    from features.lock_keyboard import lock_keyboard
    return lock_keyboard.main

def _load_manage_open_aliases() -> Callable:
    from features import manage_open_aliases
    return manage_open_aliases.main

def _load_mcp_open_config() -> Callable:
    from features import mcp_open_config
    return mcp_open_config.main

def _load_mcp_set() -> Callable:
    from features import mcp_set
    return mcp_set.main

def _load_merge_folders() -> Callable:
    from features import merge_folders
    return merge_folders.main

def _load_monitor_cli() -> Callable:
    from features.monitor import cli
    return cli.main

def _load_monitor_setup() -> Callable:
    from features.monitor import setup_cmd
    return setup_cmd.main

def _load_notify_cli() -> Callable:
    from features.notify import notify_cli
    return notify_cli.main

def _load_package_cmd() -> Callable:
    from features.release import package_cmd
    return package_cmd.main

def _load_production_cmd() -> Callable:
    from features.release import production_cmd
    return production_cmd.main

def _load_publish_cmd() -> Callable:
    from features.release import publish_cmd
    return publish_cmd.main

def _load_open_file() -> Callable:
    from features import open_file
    return open_file.main

def _load_open_main_ws() -> Callable:
    from features import open_main_ws
    return open_main_ws.main

def _load_print_cURL() -> Callable:
    from features import print_cURL
    return print_cURL.main

def _load_print_folder_tree() -> Callable:
    from features import print_folder_tree
    return print_folder_tree.main

def _load_print_os_info() -> Callable:
    from features import print_os_info
    return print_os_info.main

def _load_print_paths() -> Callable:
    from features import print_paths
    return print_paths.main

def _load_print_pc_power() -> Callable:
    from features import print_pc_power
    return print_pc_power.print_pc_power

def _load_print_useful_commands() -> Callable:
    from features import print_useful_commands
    return print_useful_commands.print_useful_commands

def _load_prompt_cli() -> Callable:
    from features import prompt_cli
    return prompt_cli.main

def _load_rename_files() -> Callable:
    from features import rename_files
    return rename_files.main

def _load_seek_features() -> Callable:
    from features import seek_features
    return seek_features.main

def _load_send_toast() -> Callable:
    from features import send_toast
    return send_toast.main

def _load_set_download_path_in_chrome() -> Callable:
    from features import set_download_path_in_chrome
    return set_download_path_in_chrome.main

def _load_setup_config_cli() -> Callable:
    from features import setup_config_cli
    return setup_config_cli.main

def _load_setup_venv_in_project() -> Callable:
    from features import setup_venv_in_project
    return setup_venv_in_project.main

def _load_skill_add() -> Callable:
    from features import skill_add
    return skill_add.main

def _load_skill_git_commit() -> Callable:
    from features import skill_git_commit
    return skill_git_commit.main

def _load_skill_import() -> Callable:
    from features import skill_import
    return skill_import.main

def _load_skill_invocation() -> Callable:
    from features import skill_invocation
    return skill_invocation.main

def _load_skill_list() -> Callable:
    from features import skill_list
    return skill_list.main

def _load_skill_remove() -> Callable:
    from features import skill_remove
    return skill_remove.main

def _load_skill_set() -> Callable:
    from features import skill_set
    return skill_set.main

def _load_srt_count_line() -> Callable:
    from features import srt_count_line
    return srt_count_line.main

def _load_sync_to_gdrive() -> Callable:
    from features.sync_to_gdrive import sync_to_gdrive
    return sync_to_gdrive.main

def _load_test_proxy() -> Callable:
    from features import test_proxy
    return test_proxy.main

def _load_update_cli() -> Callable:
    from features import update_cli
    return update_cli.main

def _load_system_git() -> Callable:
    from features.system import _git
    return _git.main

def _load_system_print_content() -> Callable:
    from features.system import _print_content
    return _print_content.main

def _load_system_print_feature_description() -> Callable:
    from features.system import _print_feature_description
    return _print_feature_description.main

def _load_system_print_root_folder() -> Callable:
    from features.system import _print_root_folder
    return _print_root_folder.main

def _load_system_statuses() -> Callable:
    from features.system import _statuses
    return _statuses.main


FEATURE_LOADERS: dict[str, Callable[[], Callable]] = {
    "add_source_file": _load_add_source_file,
    "cloudflared_wrapper": _load_cloudflared_wrapper,
    "compress_project": _load_compress_project,
    "create_files_in_folder": _load_create_files_in_folder,
    "create_folders_in_path": _load_create_folders_in_path,
    "create_linear_path": _load_create_linear_path,
    "delete_files": _load_delete_files,
    "dev_cli": _load_dev_cli,
    "doctor": _load_doctor,
    "edit_to_command": _load_edit_to_command,
    "find_items": _load_find_items,
    "gen_qr_image": _load_gen_qr_image,
    "gist_cli": _load_gist_cli,
    "git_download": _load_git_download,
    "git_stash": _load_git_stash,
    "init_folder_tree": _load_init_folder_tree,
    "keep_files_with_ext": _load_keep_files_with_ext,
    "keep_screen": _load_keep_screen,
    "keep_server_awake": _load_keep_server_awake,
    "list_features": _load_list_features,
    "lock_keyboard": _load_lock_keyboard,
    "manage_open_aliases": _load_manage_open_aliases,
    "mcp_open_config": _load_mcp_open_config,
    "mcp_set": _load_mcp_set,
    "merge_folders": _load_merge_folders,
    "monitor_cli": _load_monitor_cli,
    "monitor_setup": _load_monitor_setup,
    "notify_cli": _load_notify_cli,
    "open_file": _load_open_file,
    "open_main_ws": _load_open_main_ws,
    "package_cmd": _load_package_cmd,
    "print_cURL": _load_print_cURL,
    "print_folder_tree": _load_print_folder_tree,
    "print_os_info": _load_print_os_info,
    "print_paths": _load_print_paths,
    "print_pc_power": _load_print_pc_power,
    "print_useful_commands": _load_print_useful_commands,
    "production_cmd": _load_production_cmd,
    "prompt_cli": _load_prompt_cli,
    "publish_cmd": _load_publish_cmd,
    "rename_files": _load_rename_files,
    "seek_features": _load_seek_features,
    "send_toast": _load_send_toast,
    "set_download_path_in_chrome": _load_set_download_path_in_chrome,
    "setup_config_cli": _load_setup_config_cli,
    "setup_venv_in_project": _load_setup_venv_in_project,
    "skill_add": _load_skill_add,
    "skill_git_commit": _load_skill_git_commit,
    "skill_import": _load_skill_import,
    "skill_invocation": _load_skill_invocation,
    "skill_list": _load_skill_list,
    "skill_remove": _load_skill_remove,
    "skill_set": _load_skill_set,
    "srt_count_line": _load_srt_count_line,
    "sync_to_gdrive": _load_sync_to_gdrive,
    "test_proxy": _load_test_proxy,
    "update_cli": _load_update_cli,
    "system_git": _load_system_git,
    "system_print_content": _load_system_print_content,
    "system_print_feature_description": _load_system_print_feature_description,
    "system_print_root_folder": _load_system_print_root_folder,
    "system_statuses": _load_system_statuses,
}


def run_feature(
    feature_key: str,
    args: list[str] | None = None,
    *,
    refresh_paths_after: bool = False,
) -> int:
    """Chạy một tính năng trong-tiến-trình (In-Process) thông qua bảng registry tường minh."""
    loader = FEATURE_LOADERS.get(feature_key)
    if loader is None:
        raise KeyError(f"Unknown feature key: {feature_key}")
    runner = loader()
    return run_inprocess(
        runner,
        f"{feature_key}.py",
        args,
        refresh_paths_after=refresh_paths_after,
    )
