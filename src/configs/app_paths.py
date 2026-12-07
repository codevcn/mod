"""
Phân giải đường dẫn hệ thống cho Mod CLI theo 2 vùng tách biệt:
- BUNDLE_DIR (Read-Only): chứa mã nguồn/tài nguyên tĩnh đi kèm bản cài đặt hoặc repo dev.
- USER_DATA_DIR (Read-Write): %APPDATA%\\ModCLI chứa setup-config.json, .env, history, aliases, notes...
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys

APP_DATA_FOLDER_NAME = "ModCLI"


def is_frozen() -> bool:
    """Trả về True khi đang chạy trong bản đóng gói PyInstaller (--onedir/--onefile)."""
    return bool(getattr(sys, "frozen", False))


def get_bundle_root() -> Path:
    """Thư mục chứa mã nguồn và tài nguyên tĩnh (Read-Only khi đóng gói)."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def get_app_root() -> Path:
    """Thư mục gốc ứng dụng chứa file thực thi chính (hoặc root repo khi dev)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return get_bundle_root()


def get_user_data_dir() -> Path:
    """Thư mục lưu dữ liệu người dùng có quyền ghi (mặc định %APPDATA%\\ModCLI)."""
    override = os.environ.get("MOD_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()

    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA", "").strip()
        if base:
            return (Path(base) / APP_DATA_FOLDER_NAME).resolve()
        return (Path.home() / "AppData" / "Roaming" / APP_DATA_FOLDER_NAME).resolve()

    xdg_config = os.environ.get("XDG_CONFIG_HOME", "").strip()
    if xdg_config:
        return (Path(xdg_config) / "modcli").resolve()
    return (Path.home() / ".config" / "modcli").resolve()


def get_setup_config_path() -> Path:
    return get_user_data_dir() / "setup-config.json"


def get_user_env_path() -> Path:
    return get_user_data_dir() / ".env"


def resolve_env_files() -> list[Path]:
    """
    Trả về danh sách các file .env hiện có theo thứ tự ưu tiên nạp:
    1. %APPDATA%\\ModCLI\\.env (ưu tiên hàng đầu của người dùng)
    2. <project_root>\\.env (fallback cho Dev Mode, tránh phá workflow hiện tại)
    """
    candidates: list[Path] = []
    user_env = get_user_env_path()
    if user_env.is_file():
        candidates.append(user_env)

    if not is_frozen():
        repo_env = get_bundle_root() / ".env"
        if repo_env.is_file() and repo_env != user_env:
            candidates.append(repo_env)
    return candidates


def get_active_env_path() -> Path | None:
    """Trả về file .env đầu tiên tìm thấy, hoặc None nếu chưa có."""
    envs = resolve_env_files()
    return envs[0] if envs else None


def load_mod_dotenv() -> list[Path]:
    """Nạp biến môi trường từ các file .env tìm được (không ghi đè env có sẵn)."""
    loaded: list[Path] = []
    try:
        from dotenv import load_dotenv
    except ImportError:
        return loaded

    for env_path in resolve_env_files():
        load_dotenv(dotenv_path=str(env_path), override=False)
        loaded.append(env_path)
    return loaded


def resolve_mod_history_path() -> Path:
    """
    Xác định file lịch sử lệnh REPL (.mod_history).
    Luôn lưu tại USER_DATA_DIR; nếu phát hiện bản cũ ở data/credentials/.mod_history khi dev
    thì tự migrate sang USER_DATA_DIR một lần.
    """
    user_history = get_user_data_dir() / ".mod_history"
    if not is_frozen() and not user_history.exists():
        legacy_history = get_bundle_root() / "data" / "credentials" / ".mod_history"
        if legacy_history.is_file():
            try:
                user_history.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(legacy_history, user_history)
            except OSError:
                return legacy_history
    return user_history


def resolve_note_file_path(bundle_contents_dir: Path, for_edit: bool = False) -> Path:
    """
    Tìm file note.txt:
    - Khi chỉ đọc: ưu tiên bản cá nhân trong USER_DATA_DIR, fallback bản mẫu trong BUNDLE_DIR.
    - Khi chỉnh sửa (for_edit=True): đảm bảo copy bản mẫu sang USER_DATA_DIR để không sửa file Read-Only.
    """
    user_note = get_user_data_dir() / "note.txt"
    bundle_note = bundle_contents_dir / "note.txt"

    if for_edit:
        if not user_note.exists():
            user_note.parent.mkdir(parents=True, exist_ok=True)
            if bundle_note.is_file():
                shutil.copy2(bundle_note, user_note)
            else:
                user_note.write_text("", encoding="utf-8")
        return user_note

    if user_note.is_file():
        return user_note
    return bundle_note


def resolve_gdrive_config_path(legacy_feature_dir: Path | None = None, for_write: bool = False) -> Path:
    """
    Tìm file cấu hình Google Drive remote (`gdrive_configs.json` tại USER_DATA_DIR).
    Nếu chưa có ở USER_DATA_DIR mà tìm thấy bản legacy `configs.json` khi dev, tự migrate khi cần.
    """
    user_cfg = get_user_data_dir() / "gdrive_configs.json"
    if legacy_feature_dir is not None and not is_frozen() and not user_cfg.exists():
        legacy_cfg = legacy_feature_dir / "configs.json"
        if legacy_cfg.is_file():
            if for_write:
                try:
                    user_cfg.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(legacy_cfg, user_cfg)
                    return user_cfg
                except OSError:
                    return legacy_cfg
            return legacy_cfg

    if for_write:
        user_cfg.parent.mkdir(parents=True, exist_ok=True)
    return user_cfg


def resolve_open_aliases_path(configured_appdata_dir: str | Path | None = None) -> Path:
    """Đường dẫn lưu `open_aliases.json` tại USER_DATA_DIR (hỗ trợ giữ dữ liệu nếu đang tồn tại ở appdata_dir)."""
    user_aliases = get_user_data_dir() / "open_aliases.json"
    if user_aliases.exists():
        return user_aliases

    if configured_appdata_dir:
        alt_aliases = Path(configured_appdata_dir) / "open_aliases.json"
        if alt_aliases.exists():
            return alt_aliases
    return user_aliases
