"""
Quản lý profile thực thi của Mod CLI: Dev Mode vs Packaged Mode (--onedir).

Ở Packaged Mode (`sys.frozen` hoặc `MOD_PACKAGED_MODE=1`):
- Loại bỏ lệnh `mod compress` không truyền subcommand (nén repo gốc `mod`);
  chỉ giữ `mod compress folder` và `mod compress init-ignore`.
- Loại bỏ các lệnh gắn với git repo của tool: `mod git stash`, `mod git drop`,
  `mod git commit`, `mod git remote`; chỉ giữ `dl-folder` và `dl-file`.
"""

from __future__ import annotations

import os

from configs.app_paths import is_frozen
from configs.commands import (
    PACKAGED_EXCLUDED_ACTIONS_BY_TYPE as _EXCLUDED_ACTIONS_BY_TYPE,
    PACKAGED_EXCLUDED_TYPES as _CATALOG_EXCLUDED_TYPES,
)

PACKAGED_EXCLUDED_TYPES: frozenset[str] = _CATALOG_EXCLUDED_TYPES

PACKAGED_EXCLUDED_GIT_ACTIONS: frozenset[str] = _EXCLUDED_ACTIONS_BY_TYPE.get("git", frozenset())


def is_packaged_mode() -> bool:
    """Trả về True khi chạy dưới bản đóng gói hoặc đang giả lập Packaged Mode để test."""
    flag = os.environ.get("MOD_PACKAGED_MODE", "").strip().lower()
    if flag in ("1", "true", "yes", "on"):
        return True
    if flag in ("0", "false", "no", "off"):
        return False
    return is_frozen()


def is_type_allowed_in_profile(cmd_type: str) -> bool:
    """Kiểm tra nhóm lệnh (type) có được kích hoạt ở profile hiện tại không."""
    if not is_packaged_mode():
        return True
    return (cmd_type or "").strip().lower() not in PACKAGED_EXCLUDED_TYPES


def filter_actions_for_profile(cmd_type: str, actions: list[str]) -> list[str]:
    """Lọc danh sách action của một type theo profile hiện hành."""
    if not is_packaged_mode():
        return list(actions)

    if not is_type_allowed_in_profile(cmd_type):
        return []

    if cmd_type == "git":
        return [a for a in actions if a not in PACKAGED_EXCLUDED_GIT_ACTIONS]
    return list(actions)


def is_action_allowed_in_profile(cmd_type: str, action: str | None) -> bool:
    """Kiểm tra cặp (cmd_type, action) có được kích hoạt ở profile hiện tại không."""
    if not is_packaged_mode():
        return True

    if not is_type_allowed_in_profile(cmd_type):
        return False

    if cmd_type == "compress" and action is None:
        return False

    if cmd_type == "git" and action is not None:
        return action.lower() not in PACKAGED_EXCLUDED_GIT_ACTIONS

    return True
