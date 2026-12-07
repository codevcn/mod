"""Handle git actions for mod in the current terminal tab."""

import os
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from configs.paths import PROJECT_ROOT
from utils.errors import ModCLIError, handle_cli_error

mod_GIT_TYPE = "commit"
mod_GIT_REMOTE = "remote"


mod_ROOT_DIR = PROJECT_ROOT


def validate_working_repository() -> int:
    if not os.path.isdir(mod_ROOT_DIR):
        handle_cli_error(
            ModCLIError(
                title="Không tìm thấy thư mục làm việc",
                reason=f"Thư mục `{mod_ROOT_DIR}` không tồn tại trên hệ thống.",
                suggestion="Kiểm tra lại biến `PROJECT_ROOT` trong `src/configs/paths.py`.",
            )
        )

    try:
        result = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=mod_ROOT_DIR,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
    except FileNotFoundError:
        handle_cli_error(
            ModCLIError(
                title="Không tìm thấy Git CLI",
                reason="Không tìm thấy lệnh `git` trong PATH của hệ thống.",
                suggestion="Cài đặt Git và đảm bảo `git` đã nằm trong biến môi trường PATH.",
            )
        )

    if result.returncode != 0 or result.stdout.strip().lower() != "true":
        handle_cli_error(
            ModCLIError(
                title="Thư mục không phải Git repository",
                reason=f"Đường dẫn `{mod_ROOT_DIR}` không phải là kho lưu trữ Git hợp lệ.",
                suggestion="Kiểm tra lại cấu hình repository hoặc chạy `git init` trước khi commit.",
            )
        )

    return 0


def git_commit_and_push(message: str) -> int:
    if not message:
        handle_cli_error(
            ModCLIError(
                title="Thiếu nội dung commit message",
                reason="Thông điệp commit truyền qua `-m` / `--message` không được để trống.",
                suggestion='Ví dụ hợp lệ: `mod git commit -m "update features"`.',
            )
        )

    repo_status = validate_working_repository()
    if repo_status != 0:
        return repo_status

    print("=== Bắt đầu đóng gói và tải code (Commit & Push) ===")
    print(f"Thư mục làm việc: {mod_ROOT_DIR}")
    print(f"Commit Message  : {message}")

    print("\n[1/3] Đang thêm file vào staging (git add .)...")
    add_result = subprocess.run(["git", "add", "."], cwd=mod_ROOT_DIR)
    if add_result.returncode != 0:
        print(f"\n\033[91m❌ Lỗi: Bước git add thất bại (mã thoát: {add_result.returncode}).\033[0m")
        return add_result.returncode

    print("\n[2/3] Đang ghi nhận các thay đổi (git commit)...")
    commit_result = subprocess.run(
        ["git", "commit", "-m", message],
        cwd=mod_ROOT_DIR,
    )
    if commit_result.returncode != 0:
        print(
            f"\n\033[93m⚠️ Cảnh báo: Bước git commit thất bại (mã thoát: {commit_result.returncode}). Dừng quy trình.\033[0m"
        )
        return commit_result.returncode

    print("\n[3/3] Đang đẩy lên máy chủ mã nguồn (git push origin main)...")
    result = subprocess.run(["git", "push", "origin", "main"], cwd=mod_ROOT_DIR)

    if result.returncode == 0:
        print("\n\033[92m✅ === Hoàn tất thành công! ===\033[0m")
    else:
        print("\n\033[93m⚠️ Cảnh báo: Quá trình push (hoặc commit) có thể đã gặp lỗi.\033[0m")

    return result.returncode


def print_git_remote() -> int:
    repo_status = validate_working_repository()
    if repo_status != 0:
        return repo_status

    result = subprocess.run(["git", "remote", "-v"], cwd=mod_ROOT_DIR)
    return result.returncode


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if len(args) < 1:
        handle_cli_error(
            ModCLIError(
                title="Thiếu lệnh Git",
                reason="Không tìm thấy action hợp lệ cho `_git.py`.",
                suggestion="Sử dụng `mod git commit -m \"message\"` hoặc `mod git remote`.",
            )
        )

    git_type = args[0]

    if git_type == mod_GIT_TYPE:
        remaining = args[1:]
        message = None

        # Parse -m / --message flag
        for i, arg in enumerate(remaining):
            if arg in ("-m", "--message") and i + 1 < len(remaining):
                message = remaining[i + 1]
                break

        if not message:
            handle_cli_error(
                ModCLIError(
                    title="Thiếu cờ commit message",
                    reason="Lệnh `mod git commit` yêu cầu phải truyền thông điệp qua cờ `-m` hoặc `--message`.",
                    suggestion='Ví dụ: `mod git commit -m "update docs"`.',
                )
            )

        sys.exit(git_commit_and_push(message))
    elif git_type == mod_GIT_REMOTE:
        sys.exit(print_git_remote())
    else:
        handle_cli_error(
            ModCLIError(
                title=f"Action Git không hợp lệ: '{git_type}'",
                reason=f"`{git_type}` không được hỗ trợ trong `_git.py`.",
                suggestion="Các action hỗ trợ: `commit`, `remote`.",
            )
        )


if __name__ == "__main__":
    main()
