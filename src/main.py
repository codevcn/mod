import os
import subprocess
import sys
from pathlib import Path
from configs.paths import (
    PROJECT_ROOT,
    FEATURES_FOLDER,
    TEMPLATE_REPLACER_FOLDER,
    VSCODE_WORKSPACES_FOLDER,
    APPDATA_FOLDER,
    LOCAL_ABSOLUTE_FOLDER_PATH,
    SKILLS_FOLDER_PATH,
    SSH_CONFIG_PATH,
    ANTIGRAVITY_SKILLS_PATH,
    CODEX_SKILLS_PATH,
    CLAUDE_SKILLS_PATH,
    OPEN_ALIASES_FILE_PATH,
    SOURCE_FILES_FOLDER,
    BROWSER_EXTENSIONS_FOLDER,
    TESTING_FOLDER,
    TESTING_JS_TS_FOLDER,
    TESTING_PY_FOLDER,
    NESTJS_TEMPLATE_FOLDER,
    EXPRESS_TS_TEMPLATE_FOLDER,
    UNIKEY_PATH,
)
from configs.version import get_version_info
from utils.errors import (
    handle_cli_error,
    InvalidTypeError,
    InvalidActionError,
    MissingActionError,
    ModCLIError,
)
from utils.interactive_cli import run_interactive_session

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# --- Types ---
MOD_TYPE_OPEN = "open"
MOD_TYPE_CODE = "code"
MOD_TYPE_RUN = "run"
MOD_TYPE_PRINT = "print"
MOD_TYPE_GIT = "git"
MOD_TYPE_GDRIVE = "gdrive"
MOD_TYPE_PY = "py"
MOD_TYPE_EDIT = "edit"
MOD_TYPE_FILE = "file"
MOD_TYPE_FOLDER = "folder"
MOD_TYPE_TUNNEL = "tunnel"
MOD_TYPE_PROXY = "proxy"
MOD_TYPE_MCP = "mcp"
MOD_TYPE_SKILL = "skill"
MOD_TYPE_TOAST = "toast"
MOD_TYPE_COMPRESS = "compress"
MOD_TYPE_GIST = "gist"
MOD_TYPE_NOTIFY = "notify"
MOD_TYPE_DEV = "dev"
MOD_TYPE_AROIDKEEP = "aroidkeep"
MOD_TYPE_PATHS = "paths"
MOD_TYPE_KEEP = "keep"
MOD_TYPE_LOCK_KEYBOARD = "lock-keyboard"
MOD_TYPE_FIND = "find"
MOD_TYPE_DOCTOR = "doctor"
MOD_TYPE_SEEK = "seek"
MOD_TYPE_LIST = "list"
MOD_TYPE_LS = "ls"


# --- Actions ---
# dev
MOD_DEV_AROID_CONTROL = "aroid-control"
MOD_DEV_AROID_CTRL = "aroid-ctrl"
MOD_DEV_AROID_SCRCPY = "aroid-scrcpy"
MOD_DEV_AROID_KEEP = "aroid-keep"
MOD_DEV_AROID_SHUT = "aroid-shut"
MOD_DEV_SCRCPY_EXIT = "scrcpy-exit"
MOD_DEV_SCRCPY_QUIT = "scrcpy-quit"
# notify
MOD_NOTIFY_SEND = "send"
MOD_NOTIFY_TEST = "test"
MOD_NOTIFY_CHANNELS = "channels"
MOD_NOTIFY_CONFIG = "config"

# gist
MOD_GIST_CREATE = "create"
MOD_GIST_LIST = "list"
MOD_GIST_GET = "get"
MOD_GIST_UPDATE = "update"
MOD_GIST_DELETE = "delete"
MOD_GIST_RESET = "reset"
MOD_GIST_AUDIT = "audit"
MOD_GIST_RATE = "rate"


# open
MOD_OPEN_ADD = "add"
MOD_OPEN_LIST = "list"
MOD_OPEN_RM = "rm"
MOD_OPEN_AGY_MCP_CONF = "agy-mcp-conf"
MOD_OPEN_AGY_SKILLS = "agy-skills"
MOD_OPEN_APPDATA = "appdata"
MOD_OPEN_CLAU_MCP_CONF = "clau-mcp-conf"
MOD_OPEN_CLAU_SKILLS = "clau-skills"
MOD_OPEN_CODEX_MCP_CONF = "codex-mcp-conf"
MOD_OPEN_CODEX_SKILLS = "codex-skills"
MOD_OPEN_ENV = "env"
MOD_OPEN_FILE = "file"
MOD_OPEN_MCP = "mcp"
MOD_OPEN_PROMPTS_FOLDER = "proms"
MOD_OPEN_SKILLS = "skills"
MOD_OPEN_SRC_FILES = "src-files"
MOD_OPEN_SSH_CONF = "ssh-conf"
MOD_OPEN_VSCODE_WORKSPACE = "ws"
# code
MOD_CODE_VSCODE_WORKSPACE = "ws"
MOD_CODE_TEST = "test"
MOD_CODE_TYPESCRIPT_TEMPLATE = "ts-template"
MOD_CODE_JS = "js"
MOD_CODE_TS = "ts"
MOD_CODE_NESTJS = "nestjs"
MOD_CODE_PY = "py"
MOD_CODE_EXTENSIONS = "ext"
# run
MOD_RUN_UNIKEY_APP = "unikey"
MOD_GEN_QR_IMAGE = "gen-qr"
MOD_KEEP_AWAKE = "keep-awake"
MOD_RUN_KEEP_SCREEN = "keep-screen"
MOD_RUN_LOCK_KEYBOARD = "lock-keyboard"
MOD_SRT_COUNT_LINE = "srt-count-line"
# file
MOD_FILE_CREATE = "create"
MOD_FILE_ADD_SRC = "add-src"
MOD_FILE_OPEN = "open"
MOD_FILE_OPEN_SRC = "open-src"
MOD_FILE_RENAME = "rename"
MOD_FILE_DELETE = "delete"
MOD_FILE_KEEP = "keep"
# folder
MOD_FOLDER_CREATE = "create"
MOD_FOLDER_CR_LINEAR = "cr-linear"
MOD_FOLDER_DLD_PATH = "dld-path"
MOD_FOLDER_MERGE = "merge"
MOD_FOLDER_TREE = "tree"
# edit
MOD_EDIT_PROMPTS = "proms"
MOD_EDIT_TO_COMMAND = "to"
MOD_EDIT_NOTE = "note"
MOD_EDIT_SSH = "ssh"
MOD_EDIT_SSH_CONF = "ssh-conf"
MOD_EDIT_AGY_MCP_CONF = "agy-mcp-conf"
MOD_EDIT_CODEX_MCP_CONF = "codex-mcp-conf"
MOD_EDIT_CLAUDE_MCP_CONF = "claude-mcp-conf"
# git
MOD_GIT_COMMIT_AND_PUSH = "commit"
MOD_GIT_DL_FOLDER = "dl-folder"
MOD_GIT_DL_FILE = "dl-file"
MOD_GIT_STASH = "stash"
MOD_GIT_DROP = "drop"
# print
MOD_PRINT_OS_INFO = "os"
MOD_PRINT_STATUSES_INFO = "stts"
MOD_PRINT_VSCODE_WORKSPACES = "ws"
MOD_PRINT_CURL = "curl"
MOD_PRINT_DIRECTORY = "dir"
MOD_PRINT_NOTE = "note"
MOD_PRINT_PC_POWER = "pc-power"
# py
MOD_PY_ENV = "env"
# proxy
MOD_PROXY_TEST = "test"
# mcp
MOD_MCP_SET = "set"
MOD_MCP_OPEN_CONFIG = "open-config"
# skill
MOD_SKILL_OPEN = "open"
MOD_SKILL_SET = "set"
MOD_SKILL_REMOVE = "remove"
MOD_SKILL_OFF_INVO = "off-invocation"
MOD_SKILL_ON_INVO = "on-invocation"
MOD_SKILL_LIST = "list"
MOD_SKILL_LIST_PROJECT = "list-project"
MOD_SKILL_PROJECT = "project"
MOD_SKILL_FIND = "find"
MOD_SKILL_GIT_COMMIT = "git-commit"
MOD_SKILL_IMPORT = "import"
# compress
MOD_COMPRESS_FOLDER = "folder"
MOD_COMPRESS_INIT_IGNORE = "init-ignore"
# find
MOD_FIND_FILE = "file"
MOD_FIND_FOLDER = "folder"



# --- Warnings (deprecated, replaced by utils.errors) ---

MOD_SRC_FOLDER = Path(__file__).resolve().parent
MOD_ROOT_FOLDER = PROJECT_ROOT
MOD_FEATURES_FOLDER_PATH = FEATURES_FOLDER
MOD_SYSTEM_FEATURES_FOLDER_PATH = str(Path(MOD_FEATURES_FOLDER_PATH) / "system")
MOD_CONTENT_FOLDER_PATH = str(Path(MOD_SRC_FOLDER) / "contents")

TEMPLATE_REPLACER_FOLDER_PATH = TEMPLATE_REPLACER_FOLDER

# --- Functions ---


def get_feature_path(*parts: str) -> str:
    return str(Path(MOD_FEATURES_FOLDER_PATH, *parts))


def get_system_feature_path(filename: str) -> str:
    return str(Path(MOD_SYSTEM_FEATURES_FOLDER_PATH, filename))


def get_content_path(filename: str) -> str:
    return str(Path(MOD_CONTENT_FOLDER_PATH, filename))


def gdrive_execute(action, remaining_args):
    cmd_args = [
        "python",
        get_feature_path("sync-to-gdrive", "sync_to_gdrive.py"),
    ]
    if action is not None:
        cmd_args.append(action)
    cmd_args.extend(remaining_args)

    subprocess.run(
        cmd_args,
        check=True,
        shell=True,
    )
    sys.exit(0)


def print_content(content_filename):
    subprocess.run(
        [
            "python",
            get_system_feature_path("_print_content.py"),
            content_filename,
        ],
        check=True,
        shell=True,
    )
    sys.exit(0)


def print_statuses_info():
    subprocess.run(
        ["python", get_system_feature_path("_statuses.py")],
        check=True,
        shell=True,
    )
    sys.exit(0)


def print_help():
    print_content("help.txt")


def print_version():
    print(get_version_info())
    sys.exit(0)


def print_cURL():
    subprocess.run(
        ["python", get_feature_path("print_cURL.py")],
        check=True,
        shell=True,
    )
    sys.exit(0)



def open_vscode_extensions_in_vscode(ide_prefix):
    subprocess.run([ide_prefix, BROWSER_EXTENSIONS_FOLDER], shell=True)
    sys.exit(0)


def open_testing_folder_in_vscode(ide_prefix):
    subprocess.run([ide_prefix, TESTING_FOLDER], shell=True)
    sys.exit(0)


def print_mod_files_root_dir():
    print(os.path.dirname(os.path.abspath(__file__)))
    sys.exit(0)


def print_useful_commands(remaining_args: list[str]):
    cmd_args = [
        "python",
        get_feature_path("print_useful_commands.py"),
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(cmd_args, shell=True)
    sys.exit(result.returncode)


def cmd_git_download(action: str, remaining_args: list[str]):
    cmd_args = [
        "python",
        get_feature_path("git_download.py"),
        action,
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(cmd_args, check=False)
    sys.exit(result.returncode)


def cmd_git_stash(action: str, remaining_args: list[str]):
    cmd_args = [
        "python",
        get_feature_path("git_stash.py"),
        action,
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(cmd_args, check=False)
    sys.exit(result.returncode)


def run_git_command(git_type, remaining_args):
    cmd_args = [
        "python",
        get_system_feature_path("_git.py"),
        git_type,
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(
        cmd_args,
        check=False,
    )
    sys.exit(result.returncode)


def open_in_file_explorer(target_path: str):
    """Mở an toàn thư mục hoặc tệp trong Windows File Explorer."""
    resolved = Path(target_path).resolve()
    if not resolved.exists():
        raise ModCLIError(
            title="Không tìm thấy đường dẫn",
            reason=f"Đường dẫn `{target_path}` không tồn tại trên hệ thống.",
            suggestion="Vui lòng kiểm tra lại đường dẫn hoặc cấu hình trong `src/configs/paths.py`.",
        )

    folder_str = str(resolved)
    print(f"\033[92m>>> Đang mở trong File Explorer:\033[0m \033[96m{folder_str}\033[0m")
    try:
        subprocess.Popen(["explorer.exe", folder_str])
    except Exception:
        if hasattr(os, "startfile"):
            os.startfile(folder_str)
        else:
            subprocess.run(["explorer", os.path.normpath(folder_str)])

    sys.exit(0)


def open_mod_file_in_system_folder():
    folder_path = (
        MOD_ROOT_FOLDER
        if MOD_ROOT_FOLDER
        else os.path.dirname(os.path.abspath(__file__))
    )
    open_in_file_explorer(folder_path)


def open_appdata_folder():
    open_in_file_explorer(APPDATA_FOLDER)


def open_mcp_folder():
    open_in_file_explorer(LOCAL_ABSOLUTE_FOLDER_PATH)


def open_skills_folder():
    open_in_file_explorer(SKILLS_FOLDER_PATH)


def open_antigravity_skills_folder():
    open_in_file_explorer(ANTIGRAVITY_SKILLS_PATH)


def open_codex_skills_folder():
    open_in_file_explorer(CODEX_SKILLS_PATH)


def open_claude_skills_folder():
    open_in_file_explorer(CLAUDE_SKILLS_PATH)


def open_prompts_folder():
    open_in_file_explorer(f"{TEMPLATE_REPLACER_FOLDER_PATH}/Prompts")


def open_vscode_workspaces_in_system_folder():
    open_in_file_explorer(VSCODE_WORKSPACES_FOLDER)


def open_source_files_folder():
    open_in_file_explorer(SOURCE_FILES_FOLDER)


def open_environment_variables_panel():
    subprocess.run(["rundll32.exe", "sysdm.cpl,EditEnvironmentVariables"], shell=True)
    sys.exit(0)


def open_agent_mcp_config(agent_alias: str):
    cmd_args = [
        "python",
        get_feature_path("mcp_open_config.py"),
        agent_alias,
    ]
    result = subprocess.run(cmd_args)
    sys.exit(result.returncode)


def open_ssh_config():
    ssh_path = Path(SSH_CONFIG_PATH)
    if not ssh_path.exists():
        raise ModCLIError(
            title="Không tìm thấy file cấu hình SSH",
            reason=f"Tệp `{ssh_path}` chưa tồn tại trên hệ thống.",
            suggestion="Tạo file `~/.ssh/config` hoặc kiểm tra biến `SSH_CONFIG_PATH` trong `src/configs/paths.py`.",
        )

    print("\033[92m>>> Đang mở file cấu hình SSH bằng Notepad...\033[0m")
    print(f"    \033[96m{ssh_path}\033[0m")
    try:
        subprocess.Popen(["notepad.exe", str(ssh_path)])
    except Exception as e:
        raise ModCLIError(
            title="Không thể khởi chạy Notepad",
            reason=f"Khởi chạy `notepad.exe` cho `{ssh_path}` thất bại.",
            suggestion="Kiểm tra lại quyền thực thi hoặc `notepad.exe` trong PATH của Windows.",
            details=str(e),
        )
    sys.exit(0)


def open_target_file(remaining_args: list[str]):
    cmd_args = [
        "python",
        get_feature_path("open_file.py"),
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(cmd_args, check=False)
    sys.exit(result.returncode)


def open_working_vscode(ide_prefix: str, remaining_args: list[str]):
    if not ide_prefix:
        raise Exception("IDE prefix is missing.")
    cmd_args = [
        "python",
        get_feature_path("open_main_ws.py"),
        ide_prefix,
    ]
    cmd_args.extend(remaining_args)
    subprocess.run(
        cmd_args,
        check=True,
        shell=True,
    )
    sys.exit(0)


def print_vscode_workspaces(workspace_path):
    subprocess.run(
        [
            "python",
            get_system_feature_path("_print_root_folder.py"),
            workspace_path,
        ],
        check=True,
    )
    sys.exit(0)


def open_path_in_ide(target_path: str, ide_prefix: str):
    resolved = Path(target_path).resolve()
    print(f"\033[92m>>> Đang mở trong IDE ({ide_prefix}):\033[0m \033[96m{resolved}\033[0m")
    subprocess.run([ide_prefix, str(resolved)], shell=True)
    sys.exit(0)


def manage_open_aliases(subaction: str, remaining_args: list[str]):
    cmd_args = [
        "python",
        get_feature_path("manage_open_aliases.py"),
        subaction,
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(cmd_args, shell=True)
    sys.exit(result.returncode)


def open_mod_files_in_vscode(ide_prefix):
    print(f"\033[92m>>> Đang mở trong IDE ({ide_prefix}):\033[0m \033[96m{MOD_ROOT_FOLDER}\033[0m")
    subprocess.run([ide_prefix, f"{MOD_ROOT_FOLDER}"], shell=True)
    sys.exit(0)


def open_template_nestjs_folder_in_vscode(ide_prefix):
    subprocess.run([ide_prefix, NESTJS_TEMPLATE_FOLDER], shell=True)
    sys.exit(0)


def print_os_info():
    subprocess.run(
        ["python", get_feature_path("print_os_info.py")],
        check=True,
        shell=True,
    )
    sys.exit(0)


def print_pc_power(remaining_args: list[str]):
    cmd_args = [
        "python",
        get_feature_path("print_pc_power.py"),
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(cmd_args, shell=True)
    sys.exit(result.returncode)


def run_Unikey_app():
    subprocess.run(["start", UNIKEY_PATH], shell=True)
    sys.exit(0)


def open_typescript_template_in_cursor(ide_prefix):
    subprocess.run([ide_prefix, EXPRESS_TS_TEMPLATE_FOLDER], shell=True)
    sys.exit(0)


def open_testing_javascript_typescript_folder_in_vscode(ide_prefix):
    subprocess.run([ide_prefix, TESTING_JS_TS_FOLDER], shell=True)
    sys.exit(0)


def open_testing_python_folder_in_vscode(ide_prefix):
    subprocess.run([ide_prefix, TESTING_PY_FOLDER], shell=True)
    sys.exit(0)


def create_files_in_folder(remaining_args: list[str]):
    cmd_args = [
        "py",
        get_feature_path("create_files_in_folder.py"),
    ]
    cmd_args.extend(remaining_args)
    subprocess.run(
        cmd_args,
        shell=True,
    )
    sys.exit(0)


def add_source_file(remaining_args: list[str]):
    cmd_args = [
        "py",
        get_feature_path("add_source_file.py"),
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(cmd_args)
    sys.exit(result.returncode)


def set_download_path_in_chrome(remaining_args: list[str]):
    cmd_args = [
        "py",
        get_feature_path("set_download_path_in_chrome.py"),
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(cmd_args)
    sys.exit(result.returncode)


def create_folders_in_path(remaining_args: list[str]):
    cmd_args = [
        "py",
        get_feature_path("create_folders_in_path.py"),
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(cmd_args)
    sys.exit(result.returncode)


def create_linear_path(remaining_args: list[str]):
    cmd_args = [
        "python",
        get_feature_path("create_linear_path.py"),
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(cmd_args, shell=True)
    sys.exit(result.returncode)


def merge_folders(remaining_args: list[str]):
    cmd_args = [
        "py",
        get_feature_path("merge_folders.py"),
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(cmd_args, shell=True)
    sys.exit(result.returncode)


def edit_prompts():
    subprocess.run(
        [f"{TEMPLATE_REPLACER_FOLDER_PATH}/edit-prompts.cmd"],
        shell=True,
    )
    sys.exit(0)


def rename_files(remaining_args: list[str]):
    cmd_args = [
        "py",
        get_feature_path("rename_files.py"),
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(cmd_args)
    sys.exit(result.returncode)


def delete_files(remaining_args: list[str]):
    cmd_args = [
        "py",
        get_feature_path("delete_files.py"),
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(cmd_args)
    sys.exit(result.returncode)


def keep_files(remaining_args: list[str]):
    cmd_args = [
        "py",
        get_feature_path("keep_files_with_ext.py"),
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(cmd_args)
    sys.exit(result.returncode)


def print_feature_description(cmd_type: str | None, action: str | None):
    cmd_args = [
        "python",
        get_system_feature_path("_print_feature_description.py"),
    ]
    if cmd_type:
        cmd_args.extend(["--type", cmd_type])
    if action:
        cmd_args.extend(["--action", action])

    result = subprocess.run(cmd_args, check=False)
    sys.exit(result.returncode)


def cmd_tunnel(action, remaining_args):
    cmd_args = [
        "python",
        get_feature_path("cloudflare", "cloudflared_wrapper.py"),
    ]
    if action is not None:
        cmd_args.append(action)
    cmd_args.extend(remaining_args)

    proc = subprocess.Popen(cmd_args)
    while True:
        try:
            return_code = proc.wait()
            break
        except KeyboardInterrupt:
            # Chờ wrapper xử lý graceful shutdown thay vì ném KeyboardInterrupt làm main.py in trùng log
            continue
    sys.exit(return_code)


def cmd_proxy(action, remaining_args):
    cmd_args = [
        "python",
        get_feature_path("test_proxy.py"),
    ]
    if action is not None:
        if action != MOD_PROXY_TEST:
            raise InvalidActionError(MOD_TYPE_PROXY, action, [MOD_PROXY_TEST])
    cmd_args.extend(remaining_args)

    result = subprocess.run(
        cmd_args,
        check=False,
    )
    sys.exit(result.returncode)


def py_setup_venv():
    cmd_args = [
        "python",
        get_feature_path("setup_venv_in_project.py"),
    ]

    result = subprocess.run(cmd_args)
    sys.exit(result.returncode)


def edit_to_command():
    cmd_args = [
        "python",
        get_feature_path("edit_to_command.py"),
    ]
    result = subprocess.run(cmd_args)
    sys.exit(result.returncode)


def edit_useful_commands():
    cmd_args = [
        "notepad",
        get_content_path("note.txt"),
    ]
    result = subprocess.run(cmd_args)
    sys.exit(result.returncode)


def gen_qr_image():
    cmd_args = [
        "python",
        get_feature_path("gen_qr_image.py"),
    ]
    result = subprocess.run(cmd_args)
    sys.exit(result.returncode)


def keep_server_awake(remaining_args):
    cmd_args = [
        "python",
        get_feature_path("keep_server_awake.py"),
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(cmd_args)
    sys.exit(result.returncode)


def keep_screen():
    cmd_args = [
        "python",
        get_feature_path("keep_screen.py"),
    ]
    result = subprocess.run(cmd_args)
    sys.exit(result.returncode)


def lock_keyboard(remaining_args: list[str]):
    cmd_args = [
        "python",
        get_feature_path("lock_keyboard", "lock_keyboard.py"),
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(cmd_args, check=False)
    sys.exit(result.returncode)


def srt_count_lines(remaining_args):
    cmd_args = [
        "python",
        get_feature_path("srt_count_line.py"),
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(cmd_args)
    sys.exit(result.returncode)


def print_folder_tree(remaining_args):
    cmd_args = [
        "python",
        get_feature_path("print_folder_tree.py"),
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(cmd_args, shell=True)
    sys.exit(result.returncode)


def cmd_mcp(action, remaining_args):
    if action == MOD_MCP_OPEN_CONFIG:
        cmd_args = [
            "python",
            get_feature_path("mcp_open_config.py"),
        ]
        cmd_args.extend(remaining_args)
    else:
        cmd_args = [
            "python",
            get_feature_path("mcp_set.py"),
        ]
        if action is not None:
            cmd_args.append(action)
        cmd_args.extend(remaining_args)

    result = subprocess.run(
        cmd_args,
        check=False,
    )
    sys.exit(result.returncode)


def cmd_skill(action, remaining_args, default_ide_prefix="code"):
    act_lower = action.lower() if action else ""
    if act_lower == "open":
        has_code_flag = any(a in ("-c", "--code") for a in remaining_args)
        if has_code_flag:
            open_path_in_ide(SKILLS_FOLDER_PATH, default_ide_prefix)
        else:
            open_skills_folder()
        sys.exit(0)
    elif act_lower in ("remove", "rm"):
        feature_file = "skill_remove.py"
    elif act_lower in ("off-invocation", "off-invo", "on-invocation", "on-invo"):
        feature_file = "skill_invocation.py"
    elif act_lower in ("git-commit", "commit"):
        feature_file = "skill_git_commit.py"
    elif act_lower == "import":
        feature_file = "skill_import.py"
    elif act_lower in ("list", "ls", "list-project", "list-prj", "ls-prj", "ls-project", "find", "search"):
        feature_file = "skill_list.py"
    else:
        feature_file = "skill_set.py"

    cmd_args = [
        "python",
        get_feature_path(feature_file),
        action,
    ]
    cmd_args.extend(remaining_args)

    result = subprocess.run(
        cmd_args,
        check=False,
    )
    sys.exit(result.returncode)


def cmd_paths(args: list[str]):
    cmd_args = [
        "python",
        get_feature_path("print_paths.py"),
    ]
    cmd_args.extend(args)
    result = subprocess.run(
        cmd_args,
        check=False,
    )
    sys.exit(result.returncode)


def cmd_seek(args: list[str]):
    cmd_args = [
        "python",
        get_feature_path("seek_features.py"),
    ]
    cmd_args.extend(args)
    result = subprocess.run(
        cmd_args,
        check=False,
    )
    sys.exit(result.returncode)


def cmd_list(args: list[str]):
    cmd_args = [
        "python",
        get_feature_path("list_features.py"),
    ]
    cmd_args.extend(args)
    result = subprocess.run(
        cmd_args,
        check=False,
    )
    sys.exit(result.returncode)


def cmd_find(action: str, remaining_args: list[str]):
    cmd_args = [
        "python",
        get_feature_path("find_items.py"),
        action,
    ]
    cmd_args.extend(remaining_args)
    result = subprocess.run(
        cmd_args,
        check=False,
    )
    sys.exit(result.returncode)


def cmd_doctor(args: list[str]):
    cmd_args = [
        "python",
        get_feature_path("doctor.py"),
    ]
    cmd_args.extend(args)
    result = subprocess.run(
        cmd_args,
        check=False,
    )
    sys.exit(result.returncode)


def cmd_toast(title, remaining_args):
    cmd_args = [
        "python",
        get_feature_path("send_toast.py"),
    ]
    if title is not None:
        cmd_args.append(title)
    cmd_args.extend(remaining_args)

    result = subprocess.run(
        cmd_args,
        check=False,
    )
    sys.exit(result.returncode)


def cmd_compress(remaining_args):
    cmd_args = [
        "python",
        get_feature_path("compress_project.py"),
    ]
    cmd_args.extend(remaining_args)

    proc = subprocess.Popen(cmd_args)
    try:
        returncode = proc.wait()
    except KeyboardInterrupt:
        # Chờ tiến trình con kịp đóng file zip và dọn sạch file .tmp trước khi thoát
        try:
            returncode = proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.terminate()
            returncode = proc.wait()
    sys.exit(returncode)


def cmd_gist(action, remaining_args):
    cmd_args = [
        "python",
        get_feature_path("gist", "gist_cli.py"),
    ]
    if action is not None:
        cmd_args.append(action)
    cmd_args.extend(remaining_args)

    result = subprocess.run(
        cmd_args,
        check=False,
    )
    sys.exit(result.returncode)


def cmd_notify(action, remaining_args):
    cmd_args = [
        "python",
        get_feature_path("notify", "notify_cli.py"),
    ]
    if action is not None:
        cmd_args.append(action)
    cmd_args.extend(remaining_args)

    result = subprocess.run(
        cmd_args,
        check=False,
    )
    sys.exit(result.returncode)


def cmd_dev(action, remaining_args):
    cmd_args = [
        "python",
        get_feature_path("dev", "dev_cli.py"),
    ]
    if action is not None:
        cmd_args.append(action)
    cmd_args.extend(remaining_args)

    result = subprocess.run(
        cmd_args,
        check=False,
    )
    sys.exit(result.returncode)



def dispatch_command(
    feature_args: list[str],
    info_flag: bool = False,
):
    type_included = feature_args[0] if len(feature_args) > 0 else None
    action_included = feature_args[1] if len(feature_args) > 1 else None
    remaining_args = feature_args[2:]

    # --- Feature description: mod <type> <action> --info ---
    if info_flag:
        pos_args = [a for a in feature_args if not a.startswith("-")]
        cmd_type = pos_args[0] if len(pos_args) > 0 else None
        cmd_action = pos_args[1] if len(pos_args) > 1 else None
        print_feature_description(cmd_type, cmd_action)

    # --- IDE prefix (Mặc định: VSCode) ---
    default_ide_prefix: str = "code"

    # --- Dispatch ---
    if type_included == MOD_TYPE_GIST:
        valid_actions = [
            MOD_GIST_AUDIT,
            MOD_GIST_CREATE,
            MOD_GIST_DELETE,
            MOD_GIST_GET,
            MOD_GIST_LIST,
            MOD_GIST_RATE,
            MOD_GIST_RESET,
            MOD_GIST_UPDATE,
        ]

        if action_included is None:
            raise MissingActionError(type_included, valid_actions)
        elif action_included not in valid_actions:
            raise InvalidActionError(type_included, action_included, valid_actions)
        cmd_gist(action_included, remaining_args)
    elif type_included == MOD_TYPE_COMPRESS:
        valid_actions = [MOD_COMPRESS_FOLDER, MOD_COMPRESS_INIT_IGNORE]
        if action_included is not None and action_included not in valid_actions:
            raise InvalidActionError(type_included, action_included, valid_actions)
        cmd_compress(feature_args[1:])


    elif type_included == MOD_TYPE_EDIT:
        valid_actions = [
            MOD_EDIT_AGY_MCP_CONF,
            MOD_EDIT_CLAUDE_MCP_CONF,
            MOD_EDIT_CODEX_MCP_CONF,
            MOD_EDIT_NOTE,
            MOD_EDIT_PROMPTS,
            MOD_EDIT_SSH,
            MOD_EDIT_SSH_CONF,
            MOD_EDIT_TO_COMMAND,
        ]
        if action_included == MOD_EDIT_PROMPTS:
            edit_prompts()
        elif action_included == MOD_EDIT_TO_COMMAND:
            edit_to_command()
        elif action_included == MOD_EDIT_NOTE:
            edit_useful_commands()
        elif action_included in (MOD_EDIT_SSH, MOD_EDIT_SSH_CONF):
            open_ssh_config()
        elif action_included == MOD_EDIT_AGY_MCP_CONF:
            open_agent_mcp_config("anti")
        elif action_included == MOD_EDIT_CODEX_MCP_CONF:
            open_agent_mcp_config("codex")
        elif action_included in (MOD_EDIT_CLAUDE_MCP_CONF, "clau-mcp-conf"):
            open_agent_mcp_config("claude")
        elif action_included is None:
            raise MissingActionError(type_included, valid_actions)
        else:
            raise InvalidActionError(type_included, action_included, valid_actions)
    elif type_included == MOD_TYPE_PY:
        valid_actions = [MOD_PY_ENV]
        if action_included == MOD_PY_ENV:
            py_setup_venv()
        elif action_included is None:
            raise MissingActionError(type_included, valid_actions)
        else:
            raise InvalidActionError(type_included, action_included, valid_actions)
    elif type_included == MOD_TYPE_GDRIVE:
        gdrive_execute(action_included, remaining_args)
    elif type_included == MOD_TYPE_TUNNEL:
        cmd_tunnel(action_included, remaining_args)
    elif type_included == MOD_TYPE_PROXY:
        valid_actions = [MOD_PROXY_TEST]
        if action_included is None:
            raise MissingActionError(type_included, valid_actions)
        if action_included != MOD_PROXY_TEST:
            raise InvalidActionError(type_included, action_included, valid_actions)
        cmd_proxy(action_included, remaining_args)
    elif type_included == MOD_TYPE_MCP:
        valid_actions = [MOD_MCP_OPEN_CONFIG, MOD_MCP_SET]
        if action_included is None:
            raise MissingActionError(type_included, valid_actions)
        if action_included not in valid_actions:
            raise InvalidActionError(type_included, action_included, valid_actions)
        cmd_mcp(action_included, remaining_args)
    elif type_included == MOD_TYPE_SKILL:
        valid_actions = [
            MOD_SKILL_OPEN,
            MOD_SKILL_SET,
            MOD_SKILL_REMOVE,
            MOD_SKILL_OFF_INVO,
            MOD_SKILL_ON_INVO,
            MOD_SKILL_LIST,
            MOD_SKILL_LIST_PROJECT,
            MOD_SKILL_PROJECT,
            MOD_SKILL_FIND,
            MOD_SKILL_GIT_COMMIT,
            MOD_SKILL_IMPORT,
        ]
        if action_included is None:
            raise MissingActionError(type_included, valid_actions)
        clean_act = action_included.lower()
        if clean_act == "rm":
            clean_act = MOD_SKILL_REMOVE
        elif clean_act == "off-invo":
            clean_act = MOD_SKILL_OFF_INVO
        elif clean_act == "on-invo":
            clean_act = MOD_SKILL_ON_INVO
        elif clean_act == "ls":
            clean_act = MOD_SKILL_LIST
        elif clean_act in ("list-prj", "ls-prj", "ls-project"):
            clean_act = MOD_SKILL_LIST_PROJECT
        elif clean_act in ("prj", "p"):
            clean_act = MOD_SKILL_PROJECT
        elif clean_act in ("search",):
            clean_act = MOD_SKILL_FIND
        elif clean_act == "commit":
            clean_act = MOD_SKILL_GIT_COMMIT
        if clean_act not in valid_actions:
            raise InvalidActionError(type_included, action_included, valid_actions)
        cmd_skill(action_included, remaining_args, default_ide_prefix)
    elif type_included in (MOD_TYPE_PATHS, "path"):
        cmd_paths(feature_args[1:])
    elif type_included == MOD_TYPE_KEEP:
        keep_screen()
    elif type_included == MOD_TYPE_LOCK_KEYBOARD:
        lock_keyboard(feature_args[1:])
    elif type_included == MOD_TYPE_SEEK:
        cmd_seek(feature_args[1:])
    elif type_included in (MOD_TYPE_LIST, MOD_TYPE_LS):
        cmd_list(feature_args[1:])
    elif type_included == MOD_TYPE_FIND:
        valid_actions = [MOD_FIND_FILE, MOD_FIND_FOLDER]
        if action_included is None:
            raise MissingActionError(type_included, valid_actions)
        if action_included not in valid_actions:
            raise InvalidActionError(type_included, action_included, valid_actions)
        cmd_find(action_included, remaining_args)
    elif type_included == MOD_TYPE_DOCTOR:
        cmd_doctor(feature_args[1:])
    elif type_included == MOD_TYPE_TOAST:
        cmd_toast(action_included, remaining_args)
    elif type_included == MOD_TYPE_NOTIFY:
        valid_actions = [
            MOD_NOTIFY_CHANNELS,
            MOD_NOTIFY_CONFIG,
            MOD_NOTIFY_SEND,
            MOD_NOTIFY_TEST,
        ]
        if action_included is None:
            raise MissingActionError(type_included, valid_actions)
        elif action_included not in valid_actions:
            raise InvalidActionError(type_included, action_included, valid_actions)
        cmd_notify(action_included, remaining_args)
    elif type_included == MOD_TYPE_DEV:
        valid_actions = [
            MOD_DEV_AROID_CONTROL,
            MOD_DEV_AROID_KEEP,
            MOD_DEV_AROID_SHUT,
            MOD_DEV_SCRCPY_EXIT,
        ]
        accepted_actions = set(valid_actions) | {
            MOD_DEV_AROID_CTRL,
            MOD_DEV_AROID_SCRCPY,
            MOD_DEV_SCRCPY_QUIT,
        }
        if action_included is None:
            raise MissingActionError(type_included, valid_actions)
        elif action_included not in accepted_actions:
            raise InvalidActionError(type_included, action_included, valid_actions)
        cmd_dev(action_included, remaining_args)
    elif type_included == MOD_TYPE_AROIDKEEP:
        cmd_dev(MOD_DEV_AROID_KEEP, feature_args[1:])
    elif type_included == MOD_TYPE_CODE:

        valid_actions = [
            MOD_CODE_VSCODE_WORKSPACE, MOD_CODE_TEST, MOD_CODE_TYPESCRIPT_TEMPLATE,
            MOD_CODE_JS, MOD_CODE_TS, MOD_CODE_NESTJS, MOD_CODE_PY, MOD_CODE_EXTENSIONS
        ]
        if action_included is None:
            open_mod_files_in_vscode(default_ide_prefix)
        elif action_included == MOD_CODE_VSCODE_WORKSPACE:
            open_working_vscode(default_ide_prefix, remaining_args)
        elif action_included == MOD_CODE_TEST:
            open_testing_folder_in_vscode(default_ide_prefix)
        elif action_included == MOD_CODE_TYPESCRIPT_TEMPLATE:
            open_typescript_template_in_cursor(default_ide_prefix)
        elif action_included in (MOD_CODE_JS, MOD_CODE_TS):
            open_testing_javascript_typescript_folder_in_vscode(default_ide_prefix)
        elif action_included == MOD_CODE_NESTJS:
            open_template_nestjs_folder_in_vscode(default_ide_prefix)
        elif action_included == MOD_CODE_PY:
            open_testing_python_folder_in_vscode(default_ide_prefix)
        elif action_included == MOD_CODE_EXTENSIONS:
            open_vscode_extensions_in_vscode(default_ide_prefix)
        else:
            raise InvalidActionError(type_included, action_included, valid_actions)
    elif type_included == MOD_TYPE_GIT:
        valid_actions = [
            MOD_GIT_COMMIT_AND_PUSH,
            "remote",
            MOD_GIT_DL_FOLDER,
            MOD_GIT_DL_FILE,
            MOD_GIT_STASH,
            MOD_GIT_DROP,
        ]
        if not action_included:
            raise MissingActionError(type_included, valid_actions)
        clean_act = action_included.lower()
        if clean_act in (MOD_GIT_DL_FOLDER, "dld-folder", "download-folder"):
            cmd_git_download(action_included, remaining_args)
        elif clean_act in (MOD_GIT_DL_FILE, "dld-file", "download-file"):
            cmd_git_download(action_included, remaining_args)
        elif clean_act in (MOD_GIT_STASH, "stashes"):
            cmd_git_stash(action_included, remaining_args)
        elif clean_act in (MOD_GIT_DROP, "drop-stash"):
            cmd_git_stash(action_included, remaining_args)
        elif clean_act in ("commit", "remote"):
            run_git_command(action_included, remaining_args)
        else:
            raise InvalidActionError(type_included, action_included, valid_actions)
    elif type_included == MOD_TYPE_RUN:
        valid_actions = [
            MOD_RUN_UNIKEY_APP, MOD_GEN_QR_IMAGE, MOD_KEEP_AWAKE,
            MOD_RUN_KEEP_SCREEN, MOD_RUN_LOCK_KEYBOARD, MOD_SRT_COUNT_LINE
        ]
        if action_included == MOD_RUN_UNIKEY_APP:
            run_Unikey_app()
        elif action_included == MOD_GEN_QR_IMAGE:
            gen_qr_image()
        elif action_included == MOD_KEEP_AWAKE:
            keep_server_awake(remaining_args)
        elif action_included == MOD_RUN_KEEP_SCREEN:
            keep_screen()
        elif action_included == MOD_RUN_LOCK_KEYBOARD:
            lock_keyboard(remaining_args)
        elif action_included == MOD_SRT_COUNT_LINE:
            srt_count_lines(remaining_args)
        elif action_included is None:
            raise MissingActionError(type_included, valid_actions)
        else:
            raise InvalidActionError(type_included, action_included, valid_actions)
    elif type_included == MOD_TYPE_FILE:
        valid_actions = [
            MOD_FILE_CREATE,
            MOD_FILE_ADD_SRC,
            MOD_FILE_OPEN,
            MOD_FILE_OPEN_SRC,
            MOD_FILE_RENAME,
            MOD_FILE_DELETE,
            MOD_FILE_KEEP,
        ]
        if action_included == MOD_FILE_CREATE:
            create_files_in_folder(remaining_args)
        elif action_included in (MOD_FILE_OPEN, MOD_FILE_OPEN_SRC, "open-source"):
            has_code_flag = any(a in ("-c", "--code") for a in remaining_args)
            if has_code_flag:
                open_path_in_ide(SOURCE_FILES_FOLDER, default_ide_prefix)
            else:
                open_source_files_folder()
            sys.exit(0)
        elif action_included == MOD_FILE_ADD_SRC:
            add_source_file(remaining_args)
        elif action_included == MOD_FILE_RENAME:
            rename_files(remaining_args)
        elif action_included == MOD_FILE_DELETE:
            delete_files(remaining_args)
        elif action_included == MOD_FILE_KEEP:
            keep_files(remaining_args)
        elif action_included is None:
            raise MissingActionError(type_included, valid_actions)
        else:
            raise InvalidActionError(type_included, action_included, valid_actions)
    elif type_included == MOD_TYPE_FOLDER:
        valid_actions = [
            MOD_FOLDER_CR_LINEAR,
            MOD_FOLDER_CREATE,
            MOD_FOLDER_DLD_PATH,
            MOD_FOLDER_MERGE,
            MOD_FOLDER_TREE,
        ]
        if action_included == MOD_FOLDER_CREATE:
            create_folders_in_path(remaining_args)
        elif action_included == MOD_FOLDER_CR_LINEAR:
            create_linear_path(remaining_args)
        elif action_included == MOD_FOLDER_DLD_PATH:
            set_download_path_in_chrome(remaining_args)
        elif action_included == MOD_FOLDER_MERGE:
            merge_folders(remaining_args)
        elif action_included == MOD_FOLDER_TREE:
            print_folder_tree(remaining_args)
        elif action_included is None:
            raise MissingActionError(type_included, valid_actions)
        else:
            raise InvalidActionError(type_included, action_included, valid_actions)
    elif type_included == MOD_TYPE_OPEN:
        valid_actions = [
            MOD_OPEN_ADD,
            MOD_OPEN_LIST,
            MOD_OPEN_RM,
            MOD_OPEN_AGY_MCP_CONF,
            MOD_OPEN_AGY_SKILLS,
            MOD_OPEN_APPDATA,
            MOD_OPEN_CLAU_MCP_CONF,
            MOD_OPEN_CLAU_SKILLS,
            MOD_OPEN_CODEX_MCP_CONF,
            MOD_OPEN_CODEX_SKILLS,
            MOD_OPEN_ENV,
            MOD_OPEN_FILE,
            MOD_OPEN_MCP,
            MOD_OPEN_PROMPTS_FOLDER,
            MOD_OPEN_SKILLS,
            MOD_OPEN_SRC_FILES,
            MOD_OPEN_SSH_CONF,
            MOD_OPEN_VSCODE_WORKSPACE,
        ]
        all_open_args = (
            [action_included] if action_included else []
        ) + remaining_args

        has_code_flag = "-c" in all_open_args or "--code" in all_open_args
        clean_action = (
            action_included
            if action_included not in ("-f", "--file", "-c", "--code", None)
            else None
        )

        if clean_action is None:
            if has_code_flag:
                open_mod_files_in_vscode(default_ide_prefix)
            else:
                open_mod_file_in_system_folder()
        elif clean_action == MOD_OPEN_AGY_MCP_CONF:
            open_agent_mcp_config("anti")
        elif clean_action == MOD_OPEN_AGY_SKILLS:
            open_antigravity_skills_folder()
        elif clean_action == MOD_OPEN_CODEX_MCP_CONF:
            open_agent_mcp_config("codex")
        elif clean_action == MOD_OPEN_CODEX_SKILLS:
            open_codex_skills_folder()
        elif clean_action == MOD_OPEN_CLAU_MCP_CONF:
            open_agent_mcp_config("claude")
        elif clean_action == MOD_OPEN_CLAU_SKILLS:
            open_claude_skills_folder()
        elif clean_action == MOD_OPEN_ENV:
            open_environment_variables_panel()
        elif clean_action == MOD_OPEN_FILE:
            open_target_file(remaining_args)
        elif clean_action == MOD_OPEN_VSCODE_WORKSPACE:
            open_vscode_workspaces_in_system_folder()
        elif clean_action == MOD_OPEN_PROMPTS_FOLDER:
            open_prompts_folder()
        elif clean_action == MOD_OPEN_APPDATA:
            open_appdata_folder()
        elif clean_action in (MOD_OPEN_MCP, "mcps"):
            open_mcp_folder()
        elif clean_action in (MOD_OPEN_SKILLS, "skill"):
            if has_code_flag:
                open_path_in_ide(SKILLS_FOLDER_PATH, default_ide_prefix)
            else:
                open_skills_folder()
        elif clean_action in (MOD_OPEN_SRC_FILES, "src-file", "source-files", "source-file"):
            if has_code_flag:
                open_path_in_ide(SOURCE_FILES_FOLDER, default_ide_prefix)
            else:
                open_source_files_folder()
        elif clean_action == MOD_OPEN_ADD:
            manage_open_aliases("add", remaining_args)
        elif clean_action in (MOD_OPEN_LIST, "ls", "aliases"):
            manage_open_aliases("list", remaining_args)
        elif clean_action in (MOD_OPEN_RM, "remove", "del"):
            manage_open_aliases("rm", remaining_args)
        elif clean_action == MOD_OPEN_SSH_CONF:
            open_ssh_config()
        else:
            # 1. Kiểm tra xem clean_action có phải là một folder alias đã lưu không
            aliases_file = Path(OPEN_ALIASES_FILE_PATH)
            alias_path_str = None
            if aliases_file.exists():
                try:
                    import json
                    with open(aliases_file, "r", encoding="utf-8") as f:
                        alias_dict = json.load(f)
                        if isinstance(alias_dict, dict) and clean_action in alias_dict:
                            alias_path_str = alias_dict[clean_action]
                except Exception:
                    pass

            if alias_path_str:
                target_folder = Path(alias_path_str).resolve()
                if target_folder.exists() and target_folder.is_dir():
                    if has_code_flag:
                        open_path_in_ide(str(target_folder), default_ide_prefix)
                    else:
                        open_in_file_explorer(str(target_folder))
                else:
                    raise ModCLIError(
                        title="Thư mục Alias không tồn tại",
                        reason=f"Thư mục gán cho alias '{clean_action}' không còn tồn tại trên máy tính:\n  {alias_path_str}",
                        suggestion=f"Vui lòng kiểm tra lại đường dẫn hoặc cập nhật bằng: mod open add {clean_action} <đường_dẫn_mới>",
                    )
            else:
                # 2. Custom path check (relative or absolute)
                custom_path = Path(clean_action).resolve()
                if custom_path.exists():
                    if has_code_flag:
                        open_path_in_ide(str(custom_path), default_ide_prefix)
                    else:
                        open_in_file_explorer(str(custom_path))
                else:
                    if "/" in clean_action or "\\" in clean_action or clean_action.startswith("."):
                        raise ModCLIError(
                            title="Đường dẫn không tồn tại",
                            reason=f"Đường dẫn `{clean_action}` không tồn tại trên hệ thống.",
                            suggestion="Vui lòng kiểm tra lại tính chính xác của đường dẫn cần mở.",
                        )
                    else:
                        raise InvalidActionError(type_included, clean_action, valid_actions)
    elif type_included == MOD_TYPE_PRINT:
        valid_actions = [
            MOD_PRINT_OS_INFO, MOD_PRINT_VSCODE_WORKSPACES, MOD_PRINT_DIRECTORY,
            MOD_PRINT_NOTE, MOD_PRINT_CURL, MOD_PRINT_STATUSES_INFO,
            MOD_PRINT_PC_POWER
        ]
        if action_included == MOD_PRINT_OS_INFO:
            print_os_info()
        elif action_included == MOD_PRINT_VSCODE_WORKSPACES:
            print_vscode_workspaces(VSCODE_WORKSPACES_FOLDER)
        elif action_included == MOD_PRINT_DIRECTORY:
            print_mod_files_root_dir()
        elif action_included == MOD_PRINT_NOTE:
            print_useful_commands(remaining_args)
        elif action_included == MOD_PRINT_CURL:
            print_cURL()
        elif action_included == MOD_PRINT_STATUSES_INFO:
            print_statuses_info()
        elif action_included == MOD_PRINT_PC_POWER:
            print_pc_power(remaining_args)
        elif action_included is None:
            raise MissingActionError(type_included, valid_actions)
        else:
            raise InvalidActionError(type_included, action_included, valid_actions)
    else:
        raise InvalidTypeError(type_included)


# --- Main ---

if __name__ == "__main__":
    try:
        raw_args = sys.argv[1:]

        # --- Help toàn cục khi đứng một mình: mod -h | mod --help ---
        if len(raw_args) == 1 and raw_args[0] in ("-h", "--help"):
            print_help()

        # --- Tách dispatcher flags (--info / --des, và --help khi đi kèm lệnh) ---
        info_flag = False
        feature_args = []

        for arg in raw_args:
            if arg in ("--info", "--des", "--help"):
                info_flag = True
            else:
                feature_args.append(arg)

        # --- Version: mod -v | mod --version | mod version ---
        if any(arg in ("-v", "--version") for arg in raw_args) or (feature_args and feature_args[0] == "version"):
            print_version()

        # --- Khi user gõ `mod` không có tham số: chạy phiên tương tác ---
        if not feature_args:
            if info_flag:
                print_feature_description(None, None)
            else:
                run_interactive_session(dispatch_command, print_help, print_version)
            sys.exit(0)

        type_included = feature_args[0]
        # --- Help toàn cục với -h ---
        if type_included == "-h":
            print_help()

        # --- Thực thi lệnh trực tiếp ---
        dispatch_command(feature_args, info_flag)

    except KeyboardInterrupt:
        print("\n\n>>> Tiến trình đã bị hủy bởi người dùng (KeyboardInterrupt).")
        sys.exit(0)
    except Exception as e:
        handle_cli_error(e)
