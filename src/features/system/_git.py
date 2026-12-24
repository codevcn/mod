"""Handle git actions for mod in the current terminal tab."""

import os
import re
import subprocess
import sys
import webbrowser
from pathlib import Path
from urllib.parse import urlparse, urlunparse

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


_REMOTE_LINE_RE = re.compile(r"^(?P<name>\S+)\s+(?P<url>\S+)\s+\((?P<kind>fetch|push)\)$")
_SCP_REMOTE_RE = re.compile(r"^(?:(?P<user>[^@:/\s]+)@)?(?P<host>[^:/\s]+):(?P<path>.+)$")


def normalize_remote_to_browser_url(raw_url: str) -> str | None:
    """Chuyển đổi Git remote URL (HTTPS, SCP SSH, ssh://, git://) sang URL HTTP(S) để mở trình duyệt."""
    cleaned = raw_url.strip()
    if not cleaned:
        return None

    # HTTPS / HTTP (loại bỏ thông tin xác thực user:token@ nếu có để tránh lộ trên trình duyệt)
    if cleaned.startswith(("https://", "http://")):
        parsed = urlparse(cleaned)
        if not parsed.hostname:
            return None
        host = parsed.hostname.lower()
        if ":" in host:  # IPv6
            host = f"[{host}]"
        netloc = f"{host}:{parsed.port}" if parsed.port else host
        path = parsed.path.rstrip("/")
        if path.endswith(".git"):
            path = path[:-4]
        return urlunparse((parsed.scheme.lower(), netloc, path, "", "", ""))

    # ssh:// hoặc git://
    if cleaned.startswith(("ssh://", "git://")):
        parsed = urlparse(cleaned)
        if not parsed.hostname:
            return None
        host = parsed.hostname.lower()
        if ":" in host:
            host = f"[{host}]"
        path = parsed.path.rstrip("/")
        if path.endswith(".git"):
            path = path[:-4]
        return f"https://{host}{path}"

    # Bỏ qua đường dẫn cục bộ hoặc scheme không hỗ trợ (file://, C:\..., /path/...)
    if "://" in cleaned or cleaned.startswith(("/", "\\", ".")) or re.match(r"^[A-Za-z]:[\\/]", cleaned):
        return None

    # SCP-style SSH: git@github.com:owner/repo.git
    scp_match = _SCP_REMOTE_RE.match(cleaned)
    if scp_match:
        host = scp_match.group("host").lower()
        path = "/" + scp_match.group("path").lstrip("/").rstrip("/")
        if path.endswith(".git"):
            path = path[:-4]
        return f"https://{host}{path}"

    return None


def parse_remote_repos(remote_output: str) -> tuple[list[tuple[str, str]], list[str]]:
    """
    Phân tích output của `git remote -v` thành danh sách repo duy nhất `(label, browser_url)`
    và danh sách remote không chuyển được sang URL trình duyệt.
    """
    repos_by_url: dict[str, dict[str, object]] = {}
    url_order: list[str] = []
    unsupported: list[str] = []
    seen_unsupported: set[str] = set()

    # Theo dõi các URL riêng biệt của từng remote để phát hiện khi fetch != push
    remote_urls: dict[str, set[str]] = {}
    parsed_rows: list[tuple[str, str, str, str | None]] = []

    for line in remote_output.splitlines():
        m = _REMOTE_LINE_RE.match(line.strip())
        if not m:
            continue
        name = m.group("name")
        raw_url = m.group("url")
        kind = m.group("kind")
        browser_url = normalize_remote_to_browser_url(raw_url)
        parsed_rows.append((name, raw_url, kind, browser_url))
        if browser_url is not None:
            remote_urls.setdefault(name, set()).add(browser_url)

    for name, raw_url, kind, browser_url in parsed_rows:
        if browser_url is None:
            entry = f"{name}: {raw_url}"
            if entry not in seen_unsupported:
                seen_unsupported.add(entry)
                unsupported.append(entry)
            continue

        display_name = f"{name} ({kind})" if len(remote_urls.get(name, set())) > 1 else name
        if browser_url not in repos_by_url:
            repos_by_url[browser_url] = {"names": [display_name], "url": browser_url}
            url_order.append(browser_url)
        else:
            names_list = repos_by_url[browser_url]["names"]
            assert isinstance(names_list, list)
            if display_name not in names_list:
                names_list.append(display_name)

    repos = [
        (", ".join(repos_by_url[url]["names"]), url)  # type: ignore[arg-type]
        for url in url_order
    ]
    return repos, unsupported


def open_url_in_browser(url: str, label: str = "") -> int:
    suffix = f" ({label})" if label else ""
    print(f"\033[92m>>> Đang mở repository trong trình duyệt{suffix}:\033[0m \033[96m{url}\033[0m")
    try:
        opened = webbrowser.open_new_tab(url)
        if not opened and sys.platform.startswith("win") and hasattr(os, "startfile"):
            os.startfile(url)
        return 0
    except Exception as exc:
        print(f"\033[91m❌ Lỗi khi mở trình duyệt:\033[0m {exc}")
        return 1


def print_git_remote(remaining_args: list[str] | None = None) -> int:
    args = list(remaining_args or [])
    open_flag = False
    for arg in args:
        if arg == "--open":
            open_flag = True
        else:
            handle_cli_error(
                ModCLIError(
                    title=f"Tham số không hợp lệ cho `mod git remote`: '{arg}'",
                    reason=f"Lệnh `mod git remote` không hỗ trợ tham số hoặc cờ `{arg}`.",
                    suggestion="Cú pháp hợp lệ: `mod git remote [--open]`.",
                )
            )

    repo_status = validate_working_repository()
    if repo_status != 0:
        return repo_status

    if not open_flag:
        result = subprocess.run(["git", "remote", "-v"], cwd=mod_ROOT_DIR)
        return result.returncode

    result = subprocess.run(
        ["git", "remote", "-v"],
        cwd=mod_ROOT_DIR,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        if result.stderr.strip():
            print(result.stderr.strip(), file=sys.stderr)
        return result.returncode

    repos, unsupported = parse_remote_repos(result.stdout)
    if not repos:
        if unsupported:
            details = "\n  ".join(unsupported)
            print(
                "\033[91m❌ Không tìm thấy remote repository nào có URL HTTP(S)/SSH mở được trên trình duyệt.\033[0m\n"
                f"  {details}"
            )
        else:
            print("\033[93m⚠️  Repository này chưa cấu hình remote nào (`git remote -v` trống).\033[0m")
        return 1

    if len(repos) == 1:
        label, url = repos[0]
        return open_url_in_browser(url, label=label)

    print("\n\033[96;1m🌐 CHỌN REPOSITORY ĐỂ MỞ TRÊN TRÌNH DUYỆT\033[0m")
    print("\033[90m" + "─" * 70 + "\033[0m")
    for idx, (label, url) in enumerate(repos, 1):
        print(f"  \033[92;1m[{idx}]\033[0m \033[97;1m{label}\033[0m — \033[96m{url}\033[0m")
    if unsupported:
        print(f"  \033[90m(Bỏ qua {len(unsupported)} remote không phải URL web hợp lệ)\033[0m")
    print("\033[90m" + "─" * 70 + "\033[0m")

    while True:
        try:
            choice = input(f"Chọn repository muốn mở (1-{len(repos)}, Enter/'q' để hủy): ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\n\033[90m>>> Đã hủy mở repository.\033[0m")
            return 0

        if not choice or choice.lower() in ("q", "quit", "exit"):
            print("\033[90m>>> Đã hủy mở repository.\033[0m")
            return 0

        if choice.isdigit():
            idx = int(choice)
            if 1 <= idx <= len(repos):
                label, url = repos[idx - 1]
                return open_url_in_browser(url, label=label)

        print(f"\033[91m❌ Lựa chọn không hợp lệ '{choice}'.\033[0m Vui lòng nhập số từ 1 đến {len(repos)} (hoặc 'q' để hủy).")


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
        sys.exit(print_git_remote(args[1:]))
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
