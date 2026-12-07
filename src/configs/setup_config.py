"""
Quản lý cấu hình người dùng tại `%APPDATA%\\ModCLI\\setup-config.json`.
Thay thế việc hardcode đường dẫn cá nhân trực tiếp trong `configs/paths.py`.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
from typing import Any

from configs.app_paths import get_setup_config_path, get_user_data_dir

SCHEMA_VERSION = 1


@dataclass(frozen=True)
class ConfigFieldSpec:
    """Định nghĩa metadata cho một khóa cấu hình đường dẫn trong setup-config.json."""

    key: str
    legacy_var: str
    category: str  # "core" | "dev" | "agent"
    description: str
    env_var: str = ""
    derived_from: tuple[str, str] | None = None


def _default_downloads_dir() -> str:
    return str((Path.home() / "Downloads").resolve())


def _default_chrome_user_data_dir() -> str:
    if sys_platform_win := os.name == "nt":
        _ = sys_platform_win
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app:
            return str(Path(local_app) / "Google" / "Chrome" / "User Data")
    return str(Path.home() / "AppData" / "Local" / "Google" / "Chrome" / "User Data")


CONFIG_FIELDS: tuple[ConfigFieldSpec, ...] = (
    # --- Core (End-user) ---
    ConfigFieldSpec(
        key="appdata_dir",
        legacy_var="APPDATA_FOLDER",
        category="core",
        description="Thư mục lưu dữ liệu xuất ra của Mod CLI (ảnh QR, note xuất Notepad, cấu hình)",
        env_var="MOD_APPDATA_DIR",
    ),
    ConfigFieldSpec(
        key="downloads_dir",
        legacy_var="DEFAULT_DOWNLOAD_DIR",
        category="core",
        description="Thư mục tải xuống mặc định (dùng cho đồng bộ download Chrome/GDrive)",
        env_var="MOD_DOWNLOADS_DIR",
    ),
    ConfigFieldSpec(
        key="chrome_user_data_dir",
        legacy_var="CHROME_USER_DATA_DIR",
        category="core",
        description="Thư mục User Data của Google Chrome (dùng cho 'mod folder dld-path')",
    ),
    # --- Dev / Optional Paths ---
    ConfigFieldSpec(
        key="skills_dir",
        legacy_var="SKILLS_FOLDER_PATH",
        category="dev",
        description="Kho lưu trữ AI Skills tập trung (dùng cho 'mod skill ...')",
    ),
    ConfigFieldSpec(
        key="mcp_dir",
        legacy_var="LOCAL_ABSOLUTE_FOLDER_PATH",
        category="dev",
        description="Kho lưu trữ MCP Server templates (dùng cho 'mod mcp set')",
    ),
    ConfigFieldSpec(
        key="workspaces_dir",
        legacy_var="VSCODE_WORKSPACES_FOLDER",
        category="dev",
        description="Thư mục chứa các file VS Code Workspace",
    ),
    ConfigFieldSpec(
        key="vscode_main_ws_dir",
        legacy_var="VSCODE_MAIN_WS_FOLDER",
        category="dev",
        description="Thư mục workspace chính (mặc định: <workspaces_dir>/main-ws)",
        derived_from=("workspaces_dir", "main-ws"),
    ),
    ConfigFieldSpec(
        key="source_files_dir",
        legacy_var="SOURCE_FILES_FOLDER",
        category="dev",
        description="Kho file template mẫu (dùng cho 'mod file create/add-src/open-src')",
    ),
    ConfigFieldSpec(
        key="testing_dir",
        legacy_var="TESTING_FOLDER",
        category="dev",
        description="Thư mục testing tổng hợp",
    ),
    ConfigFieldSpec(
        key="testing_js_ts_dir",
        legacy_var="TESTING_JS_TS_FOLDER",
        category="dev",
        description="Thư mục testing JS/TS (mặc định: <testing_dir>/js-ts)",
        derived_from=("testing_dir", "js-ts"),
    ),
    ConfigFieldSpec(
        key="testing_py_dir",
        legacy_var="TESTING_PY_FOLDER",
        category="dev",
        description="Thư mục testing Python (mặc định: <testing_dir>/py)",
        derived_from=("testing_dir", "py"),
    ),
    ConfigFieldSpec(
        key="browser_extensions_dir",
        legacy_var="BROWSER_EXTENSIONS_FOLDER",
        category="dev",
        description="Thư mục chứa Browser Extensions cá nhân",
    ),
    ConfigFieldSpec(
        key="template_replacer_dir",
        legacy_var="TEMPLATE_REPLACER_FOLDER",
        category="dev",
        description="Thư mục Template Replacer Extension",
    ),
    ConfigFieldSpec(
        key="nestjs_template_dir",
        legacy_var="NESTJS_TEMPLATE_FOLDER",
        category="dev",
        description="Thư mục dự án mẫu NestJS",
    ),
    ConfigFieldSpec(
        key="express_ts_template_dir",
        legacy_var="EXPRESS_TS_TEMPLATE_FOLDER",
        category="dev",
        description="Thư mục dự án mẫu Express TypeScript",
    ),
    ConfigFieldSpec(
        key="unikey_path",
        legacy_var="UNIKEY_PATH",
        category="dev",
        description="Đường dẫn tới file chạy UniKeyNT.exe (dùng cho 'mod run unikey')",
    ),
    # --- AI Agents & SSH (Tự động theo Home, có thể ghi đè) ---
    ConfigFieldSpec(
        key="ssh_config_path",
        legacy_var="SSH_CONFIG_PATH",
        category="agent",
        description="File cấu hình SSH (~/.ssh/config)",
    ),
    ConfigFieldSpec(
        key="antigravity_mcp_config_path",
        legacy_var="ANTIGRAVITY_MCP_CONFIG_PATH",
        category="agent",
        description="File cấu hình MCP của Google Antigravity",
    ),
    ConfigFieldSpec(
        key="codex_mcp_config_path",
        legacy_var="CODEX_MCP_CONFIG_PATH",
        category="agent",
        description="File cấu hình MCP của OpenAI Codex",
    ),
    ConfigFieldSpec(
        key="claude_mcp_config_path",
        legacy_var="CLAUDE_MCP_CONFIG_PATH",
        category="agent",
        description="File cấu hình MCP của Claude Code",
    ),
    ConfigFieldSpec(
        key="antigravity_skills_path",
        legacy_var="ANTIGRAVITY_SKILLS_PATH",
        category="agent",
        description="Thư mục Global Skills của Google Antigravity",
    ),
    ConfigFieldSpec(
        key="codex_skills_path",
        legacy_var="CODEX_SKILLS_PATH",
        category="agent",
        description="Thư mục Global Skills của OpenAI Codex",
    ),
    ConfigFieldSpec(
        key="claude_skills_path",
        legacy_var="CLAUDE_SKILLS_PATH",
        category="agent",
        description="Thư mục Global Skills của Claude Code",
    ),
)

FIELD_BY_KEY: dict[str, ConfigFieldSpec] = {f.key: f for f in CONFIG_FIELDS}
FIELD_BY_LEGACY_VAR: dict[str, ConfigFieldSpec] = {f.legacy_var: f for f in CONFIG_FIELDS}


def get_builtin_defaults() -> dict[str, str]:
    """Trả về map mặc định sạch, không chứa bất kỳ đường dẫn cứng cá nhân nào."""
    home = Path.home()
    return {
        "appdata_dir": str(get_user_data_dir()),
        "downloads_dir": _default_downloads_dir(),
        "chrome_user_data_dir": _default_chrome_user_data_dir(),
        "skills_dir": "",
        "mcp_dir": "",
        "workspaces_dir": "",
        "vscode_main_ws_dir": "",
        "source_files_dir": "",
        "testing_dir": "",
        "testing_js_ts_dir": "",
        "testing_py_dir": "",
        "browser_extensions_dir": "",
        "template_replacer_dir": "",
        "nestjs_template_dir": "",
        "express_ts_template_dir": "",
        "unikey_path": "",
        "ssh_config_path": str(home / ".ssh" / "config"),
        "antigravity_mcp_config_path": str(home / ".gemini" / "config" / "mcp_config.json"),
        "codex_mcp_config_path": str(home / ".codex" / "config.toml"),
        "claude_mcp_config_path": str(home / ".claude.json"),
        "antigravity_skills_path": str(home / ".gemini" / "config" / "skills"),
        "codex_skills_path": str(home / ".codex" / "skills"),
        "claude_skills_path": str(home / ".claude" / "skills"),
    }


def normalize_config_key(raw_key: str) -> str | None:
    """Chấp nhận cả tên key trong JSON (`skills_dir`) hoặc tên biến UPPERCASE (`SKILLS_FOLDER_PATH`)."""
    cleaned = raw_key.strip()
    if cleaned.lower() in FIELD_BY_KEY:
        return cleaned.lower()
    if cleaned.upper() in FIELD_BY_LEGACY_VAR:
        return FIELD_BY_LEGACY_VAR[cleaned.upper()].key
    return None


def _build_default_payload() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "paths": get_builtin_defaults(),
    }


def load_setup_config(auto_create: bool = False) -> dict[str, Any]:
    """Đọc file setup-config.json; tự trộn thêm các khóa mới nếu thiếu."""
    cfg_path = get_setup_config_path()
    defaults = _build_default_payload()

    if not cfg_path.is_file():
        if auto_create:
            save_setup_config(defaults)
        return defaults

    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
        if not isinstance(raw, dict):
            return defaults
    except (OSError, json.JSONDecodeError):
        return defaults

    merged_paths = dict(defaults["paths"])
    user_paths = raw.get("paths")
    if isinstance(user_paths, dict):
        for k, v in user_paths.items():
            if k in merged_paths and isinstance(v, str):
                merged_paths[k] = v

    return {
        "schema_version": raw.get("schema_version", SCHEMA_VERSION),
        "paths": merged_paths,
    }


def save_setup_config(payload: dict[str, Any]) -> Path:
    """Lưu cấu hình ra %APPDATA%\\ModCLI\\setup-config.json."""
    cfg_path = get_setup_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    clean_payload = {
        "schema_version": SCHEMA_VERSION,
        "paths": {k: str(v) for k, v in payload.get("paths", {}).items() if k in FIELD_BY_KEY},
    }
    cfg_path.write_text(json.dumps(clean_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return cfg_path


def resolve_all_effective_paths(auto_create: bool = False) -> tuple[dict[str, str], dict[str, str]]:
    """
    Giải quyết giá trị cuối cùng cho toàn bộ cấu hình:
    Ưu tiên: Biến môi trường > setup-config.json > giá trị suy diễn (derived_from) > mặc định gốc.

    Returns:
        (effective_by_key, source_by_key) với source thuộc {"env", "config", "derived", "default", "unset"}
    """
    cfg = load_setup_config(auto_create=auto_create)
    configured_paths: dict[str, str] = cfg.get("paths", {})
    defaults = get_builtin_defaults()

    effective: dict[str, str] = {}
    sources: dict[str, str] = {}

    # Lượt 1: giải quyết các field trực tiếp
    for spec in CONFIG_FIELDS:
        if spec.env_var and os.environ.get(spec.env_var, "").strip():
            effective[spec.key] = os.environ[spec.env_var].strip()
            sources[spec.key] = "env"
            continue

        cfg_val = configured_paths.get(spec.key, "").strip()
        if cfg_val:
            default_val = defaults.get(spec.key, "")
            effective[spec.key] = cfg_val
            sources[spec.key] = "default" if cfg_val == default_val else "config"
            continue

        default_val = defaults.get(spec.key, "")
        effective[spec.key] = default_val
        sources[spec.key] = "default" if default_val else "unset"

    # Lượt 2: các field suy diễn từ folder cha nếu chưa gán trực tiếp
    for spec in CONFIG_FIELDS:
        if sources[spec.key] == "unset" and spec.derived_from:
            parent_key, child_name = spec.derived_from
            parent_val = effective.get(parent_key, "").strip()
            if parent_val:
                effective[spec.key] = str(Path(parent_val) / child_name)
                sources[spec.key] = "derived"

    return effective, sources


def ensure_configured_path(legacy_var_or_key: str, feature_hint: str = "") -> str:
    """
    Kiểm tra một đường dẫn cấu hình tùy chọn trước khi thực thi lệnh phụ thuộc nó.
    Nếu chưa đặt trong setup-config.json, ném ModCLIError kèm gợi ý chạy `mod setup-config`.
    """
    key = normalize_config_key(legacy_var_or_key)
    if not key:
        raise ValueError(f"Unknown config key: {legacy_var_or_key}")

    effective, _ = resolve_all_effective_paths(auto_create=False)
    val = effective.get(key, "").strip()
    if not val:
        spec = FIELD_BY_KEY[key]
        hint_prefix = f"Tính năng {feature_hint} cần " if feature_hint else "Cần "
        from utils.errors import ModCLIError

        raise ModCLIError(
            title=f"Chưa cấu hình đường dẫn '{key}'",
            reason=f"{hint_prefix}thiết lập `{spec.description}` (`{spec.legacy_var}`) trong `setup-config.json`.",
            suggestion=(
                f"Chạy lệnh: `mod setup-config set {key} \"<duong_dan_cua_ban>\"`\n"
                f"💡 Hoặc mở trình hướng dẫn tương tác bằng lệnh: `mod setup-config`."
            ),
        )
    return val
