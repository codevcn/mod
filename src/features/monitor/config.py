"""
Quản lý con trỏ cấu hình monitor riêng biệt tại `%APPDATA%\\ModCLI\\monitor-config.json`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from configs.app_paths import get_user_data_dir

MONITOR_CONFIG_FILENAME = "monitor-config.json"
MONITOR_CONFIG_SCHEMA_VERSION = 1
DEFAULT_MONITOR_SUBDIR = "monitor"
DEFAULT_DB_FILENAME = "mod_monitor.db"
DEFAULT_REPORTS_SUBDIR = "reports"


def get_monitor_config_path() -> Path:
    """Trả về đường dẫn tệp con trỏ cấu hình monitor trong `USER_DATA_DIR`."""
    return get_user_data_dir() / MONITOR_CONFIG_FILENAME


def get_default_monitor_dir() -> Path:
    """Thư mục mặc định gợi ý khi người dùng chạy `mod monitor setup` lần đầu."""
    return get_user_data_dir() / DEFAULT_MONITOR_SUBDIR


def get_reports_dir(monitor_dir: Path | str) -> Path:
    """Thư mục mặc định lưu báo cáo xuất file: `<monitor_dir>\\reports`."""
    return Path(monitor_dir) / DEFAULT_REPORTS_SUBDIR


def load_monitor_config() -> dict[str, Any] | None:
    """Đọc `monitor-config.json`. Trả về `None` nếu chưa cấu hình hoặc tệp không hợp lệ."""
    cfg_path = get_monitor_config_path()
    if not cfg_path.is_file():
        return None
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    db_path = str(data.get("db_path") or "").strip()
    monitor_dir = str(data.get("monitor_dir") or "").strip()
    if not db_path:
        return None
    if not monitor_dir:
        monitor_dir = str(Path(db_path).resolve().parent)
    return {
        "schema_version": int(data.get("schema_version", MONITOR_CONFIG_SCHEMA_VERSION)),
        "enabled": bool(data.get("enabled", True)),
        "monitor_dir": monitor_dir,
        "db_path": db_path,
        "setup_at": str(data.get("setup_at") or ""),
        "created_by_version": str(data.get("created_by_version") or ""),
    }


def load_enabled_monitor_config() -> dict[str, Any] | None:
    """Kiểm tra siêu nhẹ và trả về config chỉ khi monitor đã setup VÀ đang bật."""
    cfg_path = get_monitor_config_path()
    if not cfg_path.is_file():
        return None
    cfg = load_monitor_config()
    if cfg is None or not cfg.get("enabled", False):
        return None
    return cfg


def is_monitor_enabled() -> bool:
    """Trả về True chỉ khi user đã chạy `mod monitor setup` và trạng thái đang bật."""
    return load_enabled_monitor_config() is not None


def save_monitor_config(payload: dict[str, Any]) -> Path:
    """Ghi cấu hình con trỏ monitor ra `%APPDATA%\\ModCLI\\monitor-config.json`."""
    cfg_path = get_monitor_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    clean_payload = {
        "schema_version": MONITOR_CONFIG_SCHEMA_VERSION,
        "enabled": bool(payload.get("enabled", True)),
        "monitor_dir": str(payload.get("monitor_dir", "")),
        "db_path": str(payload.get("db_path", "")),
        "setup_at": str(payload.get("setup_at", "")),
        "created_by_version": str(payload.get("created_by_version", "")),
    }
    cfg_path.write_text(
        json.dumps(clean_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return cfg_path
