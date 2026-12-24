"""Các thao tác desktop/OS dành riêng cho Windows (tách khỏi `src/main.py`)."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

from configs import paths as cfg_paths
from configs.app_paths import resolve_note_file_path
from utils.errors import ModCLIError
from utils.process_exec import open_windows_file, resolve_executable, run_ide


def _require_trusted_exe(name: str, *, suggestion: str = "") -> str:
    exe = resolve_executable(name)
    if exe is None:
        raise ModCLIError(
            title=f"Không tìm thấy executable đáng tin cậy '{name}'",
            reason=f"Không phân giải được `{name}` tại vị trí hệ thống đáng tin cậy.",
            suggestion=suggestion or f"Kiểm tra lại bản cài đặt Windows hoặc biến môi trường cho `{name}`.",
        )
    return exe


def open_in_file_explorer(target_path: str | Path) -> None:
    """Mở an toàn thư mục hoặc tệp trong Windows File Explorer (không `shell=True`)."""
    raw = str(target_path or "")
    if not raw.strip():
        raise ModCLIError(
            title="Đường dẫn chưa được cấu hình",
            reason="Thư mục hoặc đường dẫn bạn yêu cầu mở hiện đang để trống trong `setup-config.json`.",
            suggestion="Chạy `mod setup-config` (hoặc `mod setup-config show`) để thiết lập đường dẫn cần dùng.",
        )

    resolved = Path(raw).resolve()
    if not resolved.exists():
        raise ModCLIError(
            title="Không tìm thấy đường dẫn",
            reason=f"Đường dẫn `{target_path}` không tồn tại trên hệ thống.",
            suggestion="Kiểm tra lại đường dẫn hoặc cập nhật bằng `mod setup-config`.",
        )

    folder_str = str(resolved)
    print(f"\033[92m>>> Đang mở trong File Explorer:\033[0m \033[96m{folder_str}\033[0m")
    explorer_exe = resolve_executable("explorer.exe")
    if explorer_exe is not None:
        subprocess.Popen([explorer_exe, folder_str], shell=False)
    elif sys.platform.startswith("win") and hasattr(os, "startfile"):
        os.startfile(folder_str)
    else:
        raise ModCLIError(
            title="Không tìm thấy File Explorer",
            reason="Không phân giải được `explorer.exe` đáng tin cậy.",
            suggestion="Kiểm tra biến `SystemRoot` của Windows.",
        )
    sys.exit(0)


def open_path_in_ide(target_path: str | Path, ide_prefix: str = "code") -> None:
    """Mở thư mục trong IDE qua `process_exec.run_ide` (không `shell=True`)."""
    raw = str(target_path or "")
    if not raw.strip():
        raise ModCLIError(
            title="Đường dẫn chưa được cấu hình",
            reason="Thư mục mục tiêu mở trong IDE hiện đang trống trong `setup-config.json`.",
            suggestion="Chạy `mod setup-config` để thiết lập đường dẫn cần dùng.",
        )
    resolved = Path(raw).resolve()
    print(f"\033[92m>>> Đang mở trong IDE ({ide_prefix}):\033[0m \033[96m{resolved}\033[0m")
    try:
        run_ide(ide_prefix, resolved)
    except FileNotFoundError as exc:
        raise ModCLIError(
            title=f"Không tìm thấy IDE '{ide_prefix}'",
            reason=str(exc),
            suggestion=f"Đảm bảo lệnh `{ide_prefix}` đã được cài đặt và thêm vào biến PATH.",
        )
    sys.exit(0)


def open_environment_variables_panel() -> None:
    """Mở hộp thoại Windows Environment Variables qua `System32\\rundll32.exe`."""
    exe = _require_trusted_exe("rundll32.exe")
    subprocess.run([exe, "sysdm.cpl,EditEnvironmentVariables"], shell=False)
    sys.exit(0)


def open_ssh_config() -> None:
    """Mở `~/.ssh/config` bằng Notepad đáng tin cậy (`shell=False`)."""
    ssh_path = Path(cfg_paths.SSH_CONFIG_PATH)
    if not ssh_path.exists():
        raise ModCLIError(
            title="Không tìm thấy file cấu hình SSH",
            reason=f"Tệp `{ssh_path}` chưa tồn tại trên hệ thống.",
            suggestion="Tạo file `~/.ssh/config` hoặc kiểm tra biến `SSH_CONFIG_PATH` trong `src/configs/paths.py`.",
        )

    print("\033[92m>>> Đang mở file cấu hình SSH bằng Notepad...\033[0m")
    print(f"    \033[96m{ssh_path}\033[0m")
    exe = _require_trusted_exe("notepad.exe")
    try:
        subprocess.Popen([exe, str(ssh_path)], shell=False)
    except Exception as exc:
        raise ModCLIError(
            title="Không thể khởi chạy Notepad",
            reason=f"Khởi chạy `{exe}` cho `{ssh_path}` thất bại.",
            suggestion="Kiểm tra lại quyền thực thi trên Windows.",
            details=str(exc),
        )
    sys.exit(0)


def open_note_in_notepad() -> None:
    """Mở file `note.txt` (bản người dùng trong `USER_DATA_DIR`) bằng Notepad."""
    note_path = resolve_note_file_path(Path(cfg_paths.CONTENTS_FOLDER), for_edit=True)
    exe = _require_trusted_exe("notepad.exe")
    result = subprocess.run([exe, str(note_path)], shell=False)
    sys.exit(result.returncode)


def run_unikey_app() -> None:
    """Khởi chạy UniKey an toàn từ đường dẫn cấu hình (`setup-config.json`)."""
    unikey = cfg_paths.UNIKEY_PATH
    if not unikey or not str(unikey).strip():
        raise ModCLIError(
            title="Chưa cấu hình đường dẫn UniKey",
            reason="Khóa `unikey_path` (`UNIKEY_PATH`) chưa được thiết lập trong `setup-config.json`.",
            suggestion='Chạy `mod setup-config set unikey_path "<duong_dan_UniKeyNT.exe>"` hoặc `mod setup-config`.',
        )
    try:
        open_windows_file(unikey)
    except FileNotFoundError as exc:
        raise ModCLIError(
            title="Không tìm thấy UniKeyNT.exe",
            reason=str(exc),
            suggestion='Cập nhật lại đường dẫn bằng `mod setup-config set unikey_path "<duong_dan_UniKeyNT.exe>"`.',
        )
    sys.exit(0)
