"""
Cấu hình đường dẫn tập trung cho Mod CLI.

Kiến trúc phân giải đường dẫn:
1. Tài nguyên nội bộ Read-Only (BUNDLE_DIR / CONTENTS_FOLDER...) lấy theo `app_paths`.
2. Dữ liệu người dùng Read-Write (`setup-config.json`, `.env`, `.mod_history`, `open_aliases.json`)
   nằm tại `%APPDATA%\\ModCLI`.
3. Đường dẫn tùy biến cá nhân nạp động từ `%APPDATA%\\ModCLI\\setup-config.json` (quản lý qua `mod setup-config`),
   không hardcode đường dẫn riêng của máy phát triển.
"""

from pathlib import Path

from configs.app_paths import (
    get_app_root,
    get_bundle_root,
    get_setup_config_path,
    get_user_data_dir,
    resolve_mod_history_path,
    resolve_open_aliases_path,
)
from configs.setup_config import resolve_all_effective_paths

# === 1. Đường dẫn nội bộ (Read-Only Bundle / App Root) ===
_BUNDLE_ROOT = get_bundle_root()
PROJECT_ROOT = str(get_app_root())
BUNDLE_ROOT = str(_BUNDLE_ROOT)
SRC_FOLDER = str(_BUNDLE_ROOT / "src")
FEATURES_FOLDER = str(_BUNDLE_ROOT / "src" / "features")
CONTENTS_FOLDER = str(_BUNDLE_ROOT / "src" / "contents")
TOAST_SOUND_AUDIO_FILE_PATH = str(_BUNDLE_ROOT / "data" / "media" / "audio" / "burnttoast-notification-sound.mp3")

# === 2. Thư mục dữ liệu & cấu hình người dùng (Read-Write trong %APPDATA%\ModCLI) ===
USER_DATA_DIR = str(get_user_data_dir())
SETUP_CONFIG_FILE_PATH = str(get_setup_config_path())
MOD_HISTORY_FILE_PATH = str(resolve_mod_history_path())

# === 3. Nạp đường dẫn cấu hình từ setup-config.json (auto-create khi chưa có) ===
_EFFECTIVE_PATHS, _PATH_SOURCES = resolve_all_effective_paths(auto_create=True)

APPDATA_FOLDER = _EFFECTIVE_PATHS["appdata_dir"]
OPEN_ALIASES_FILE_PATH = str(resolve_open_aliases_path(APPDATA_FOLDER))
DEFAULT_DOWNLOAD_DIR = _EFFECTIVE_PATHS["downloads_dir"]
CHROME_USER_DATA_DIR = _EFFECTIVE_PATHS["chrome_user_data_dir"]

# === 4. Đường dẫn Developer / AI Agent (cấu hình qua `mod setup-config`) ===
SKILLS_FOLDER_PATH = _EFFECTIVE_PATHS["skills_dir"]
LOCAL_ABSOLUTE_FOLDER_PATH = _EFFECTIVE_PATHS["mcp_dir"]
VSCODE_WORKSPACES_FOLDER = _EFFECTIVE_PATHS["workspaces_dir"]
VSCODE_MAIN_WS_FOLDER = _EFFECTIVE_PATHS["vscode_main_ws_dir"]
SOURCE_FILES_FOLDER = _EFFECTIVE_PATHS["source_files_dir"]
TESTING_FOLDER = _EFFECTIVE_PATHS["testing_dir"]
TESTING_JS_TS_FOLDER = _EFFECTIVE_PATHS["testing_js_ts_dir"]
TESTING_PY_FOLDER = _EFFECTIVE_PATHS["testing_py_dir"]
BROWSER_EXTENSIONS_FOLDER = _EFFECTIVE_PATHS["browser_extensions_dir"]
TEMPLATE_REPLACER_FOLDER = _EFFECTIVE_PATHS["template_replacer_dir"]
NESTJS_TEMPLATE_FOLDER = _EFFECTIVE_PATHS["nestjs_template_dir"]
EXPRESS_TS_TEMPLATE_FOLDER = _EFFECTIVE_PATHS["express_ts_template_dir"]
UNIKEY_PATH = _EFFECTIVE_PATHS["unikey_path"]

# === 5. Đường dẫn MCP Config & Skills của AI Agents / SSH ===
SSH_CONFIG_PATH = _EFFECTIVE_PATHS["ssh_config_path"]
ANTIGRAVITY_MCP_CONFIG_PATH = _EFFECTIVE_PATHS["antigravity_mcp_config_path"]
CODEX_MCP_CONFIG_PATH = _EFFECTIVE_PATHS["codex_mcp_config_path"]
CLAUDE_MCP_CONFIG_PATH = _EFFECTIVE_PATHS["claude_mcp_config_path"]
ANTIGRAVITY_SKILLS_PATH = _EFFECTIVE_PATHS["antigravity_skills_path"]
CODEX_SKILLS_PATH = _EFFECTIVE_PATHS["codex_skills_path"]
CLAUDE_SKILLS_PATH = _EFFECTIVE_PATHS["claude_skills_path"]
