import os
import sys
import subprocess
from pathlib import Path

# Đảm bảo UTF-8 cho Windows console
os.environ["PYTHONIOENCODING"] = "utf-8"
if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
if sys.stderr and hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

# Thêm project root vào sys.path để import configs
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from configs.paths import VSCODE_MAIN_WS_FOLDER
from utils.errors import ModCLIError, handle_cli_error
from utils.process_exec import run_ide


def open_main_workspace(ide_prefix: str = "code") -> None:
    if not VSCODE_MAIN_WS_FOLDER:
        handle_cli_error(
            ModCLIError(
                title="Chưa cấu hình đường dẫn workspace chính",
                reason="Khóa `workspaces_dir` (`VSCODE_MAIN_WS_FOLDER`) chưa được thiết lập trong `setup-config.json`.",
                suggestion='Chạy `mod setup-config set workspaces_dir "<duong_dan_workspaces>"` hoặc `mod setup-config`.',
            )
        )

    folder = Path(VSCODE_MAIN_WS_FOLDER)
    if not folder.exists():
        print(f"\033[91m❌ Lỗi: Thư mục không tồn tại: {folder}\033[0m")
        sys.exit(1)

    # Tìm file có đuôi .code-workspace trong thư mục main-ws
    workspace_files = list(folder.glob("*.code-workspace"))
    if not workspace_files:
        print(
            f"\033[91m❌ Lỗi: Không tìm thấy file workspace (*.code-workspace) nào trong: {folder}\033[0m"
        )
        sys.exit(1)

    workspace_file = workspace_files[0]
    print(
        f"\033[92m>>> Đang mở workspace trong {ide_prefix}:\033[0m \033[96m{workspace_file}\033[0m"
    )
    try:
        run_ide(ide_prefix, workspace_file)
    except FileNotFoundError as exc:
        handle_cli_error(
            ModCLIError(
                title=f"Không tìm thấy IDE '{ide_prefix}'",
                reason=str(exc),
                suggestion=f"Đảm bảo lệnh `{ide_prefix}` đã được cài đặt và thêm vào biến PATH.",
            )
        )
    sys.exit(0)


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    ide_prefix = "code"
    if len(args) > 0 and not args[0].startswith("-"):
        ide_prefix = args[0]
    open_main_workspace(ide_prefix)


if __name__ == "__main__":
    main()
