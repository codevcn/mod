import re
import sys
import subprocess
import os
import json

# Thêm src vào sys.path để có thể import các module dùng chung
SRC_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if SRC_DIR not in sys.path:
    sys.path.append(SRC_DIR)

from pathlib import Path
from configs.app_paths import resolve_gdrive_config_path
from configs.commands import TYPE_ACTION_MAP
from utils.errors import InvalidActionError, MissingActionError, handle_cli_error
from utils.notifications import get_notifier
from utils.process_exec import resolve_executable

GDRIVE_ACTION_SYNC = "sync"
GDRIVE_ACTION_GUIDE = "guide"
GDRIVE_ACTION_RESET = "reset"
GDRIVE_ACTION_LIST = "list"
GDRIVE_ACTION_LS = "ls"
GDRIVE_ACTION_FD_SIZE = "fd-size"
GDRIVE_ACTION_REMOTE = "remote"
GDRIVE_ACTION_DEL_FD = "del-fd"
GDRIVE_ACTION_URL = "url"
GDRIVE_ACTION_LINK = "link"
GDRIVE_ACTION_DL = "dl"
GDRIVE_ACTION_BACKUP_DATA = "backup-data"
GDRIVE_ACTION_SETUP = "setup"

SUPPORTED_ACTIONS = list(TYPE_ACTION_MAP.get("gdrive", ()))

# Thư mục feature (chỉ đọc hướng dẫn AUTH_GUIDE.txt) và file cấu hình lưu tại USER_DATA_DIR
FEATURE_DIR = os.path.dirname(os.path.abspath(__file__))
AUTH_GUIDE_FILE = os.path.join(FEATURE_DIR, "AUTH_GUIDE.txt")


def _get_config_file(for_write: bool = False) -> str:
    return str(resolve_gdrive_config_path(Path(FEATURE_DIR), for_write=for_write))


def load_remote_name():
    """Đọc tên remote từ tệp JSON. Trả về None nếu tệp không tồn tại."""
    cfg_file = _get_config_file(for_write=False)
    if os.path.exists(cfg_file):
        try:
            with open(cfg_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get("remote_name")
        except (json.JSONDecodeError, KeyError):
            return None
    return None


def save_remote_name(remote_name):
    """Lưu tên remote vào tệp JSON để sử dụng cho lần sau."""
    # Đảm bảo tên remote có dấu hai chấm ở cuối nếu người dùng quên nhập
    if not remote_name.endswith(":"):
        remote_name += ":"

    cfg_file = _get_config_file(for_write=True)
    data = {"remote_name": remote_name}
    with open(cfg_file, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
    print(f"Đã lưu cấu hình remote '{remote_name}' vào tệp {cfg_file}.")


def check_remote_exists(remote_name):
    """Kiểm tra xem tên remote có thực sự tồn tại (khớp chính xác từng dòng) trong rclone hay không."""
    rclone_exe = resolve_executable("rclone") or "rclone"
    target = (remote_name or "").strip()
    if not target:
        return False
    if not target.endswith(":"):
        target += ":"
    try:
        result = subprocess.run(
            [rclone_exe, "listremotes"],
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            check=True,
            shell=False,
        )
        known_remotes = {line.strip() for line in result.stdout.splitlines() if line.strip()}
        return target in known_remotes
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


def run_setup_flow():
    """Luồng thiết lập lần đầu: Chạy rclone config và lưu tên vào JSON."""
    print("-" * 50)
    print("# Hệ thống chưa được cấu hình remote Google Drive.")
    print("  1. Sau đây, giao diện cấu hình của rclone sẽ hiện ra.")
    print(
        "  2. Bạn hãy chọn 'n' để tạo mới và làm theo hướng dẫn cấp quyền truy cập Google Drive cho rclone."
    )
    print(
        "# Chỉ cần làm bước này lần đầu tiên, những lần sau hệ thống sẽ tự động sử dụng cấu hình đã lưu."
    )
    print("# Tùy chọn:")
    print("  - Chạy lệnh 'mod gdrive guide' để xem hướng dẫn cấp quyền truy cập")
    print("-" * 50)

    try:
        try:
            result_before = subprocess.run(
                ["rclone", "listremotes"],
                stdout=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                check=True,
            )
            remotes_before = set(
                [
                    r.strip()
                    for r in result_before.stdout.strip().split("\n")
                    if r.strip()
                ]
            )
        except subprocess.CalledProcessError:
            remotes_before = set()

        subprocess.run(["rclone", "config"], check=True)

        try:
            result_after = subprocess.run(
                ["rclone", "listremotes"],
                stdout=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                check=True,
            )
            remotes_after = set(
                [
                    r.strip()
                    for r in result_after.stdout.strip().split("\n")
                    if r.strip()
                ]
            )
        except subprocess.CalledProcessError:
            remotes_after = set()

        print("\n" + "=" * 50)

        new_remotes = remotes_after - remotes_before

        if len(new_remotes) == 1:
            new_name = list(new_remotes)[0].rstrip(":")
            print(f"Đã tự động nhận diện remote mới tạo: {new_name}")
            save_remote_name(new_name)
            return load_remote_name()
        elif len(new_remotes) > 1:
            new_name = list(new_remotes)[0].rstrip(":")
            print(f"Đã tự động nhận diện remote mới tạo: {new_name}")
            save_remote_name(new_name)
            return load_remote_name()
        elif len(remotes_after) == 1:
            new_name = list(remotes_after)[0].rstrip(":")
            print(f"Hệ thống nhận thấy có sẵn 1 remote: {new_name}")
            save_remote_name(new_name)
            return load_remote_name()
        elif len(remotes_after) > 1:
            print("Hệ thống phát hiện nhiều remote. Hãy chọn một remote để sử dụng:")
            remotes_list = list(remotes_after)
            for idx, r in enumerate(remotes_list):
                print(f"[{idx + 1}] {r.rstrip(':')}")

            while True:
                choice = input("Nhập số thứ tự: ").strip()
                try:
                    choice_idx = int(choice) - 1
                    if 0 <= choice_idx < len(remotes_list):
                        new_name = remotes_list[choice_idx].rstrip(":")
                        save_remote_name(new_name)
                        return load_remote_name()
                except ValueError:
                    pass
                print("Lựa chọn không hợp lệ, vui lòng thử lại.")
        else:
            print("Lỗi: Bạn chưa thiết lập thành công remote nào trong rclone!")
            sys.exit(1)

    except subprocess.CalledProcessError:
        print("Đã xảy ra lỗi trong quá trình cấu hình rclone.")
        sys.exit(1)


def sync_to_gdrive(source_path, dest_path, remote_name, noti_platform=None):
    """Thực hiện lệnh đồng bộ dữ liệu."""
    if not os.path.exists(source_path):
        print(f"Lỗi: Thư mục nguồn '{source_path}' không tồn tại.")
        sys.exit(1)

    # Đảm bảo đường dẫn đích bắt đầu bằng tên remote từ JSON và đóng vai trò là absolute path trên root
    if not dest_path.startswith(remote_name):
        _dest = dest_path
        if _dest and not _dest.startswith("/"):
            _dest = "/" + _dest
        remote_dest = f"{remote_name}{_dest}"
    else:
        remote_dest = dest_path

    print(f"Bắt đầu đồng bộ dữ liệu lên Google Drive...")
    print(f"  Remote sử dụng: {remote_name}")
    print(f"  Nguồn: {os.path.abspath(source_path)}")
    print(f"  Đích: {remote_dest}")
    print("-" * 50)

    command = ["rclone", "sync", source_path, remote_dest, "--progress"]

    try:
        subprocess.run(command, check=True)
        print("-" * 50)
        print("Đồng bộ hoàn tất thành công!")

        # Bổ sung tính năng lấy link Web cho folder đích sau khi sync
        folder_link = None
        try:
            print("Đang tạo/lấy URL thư mục đích...")
            link_result = subprocess.run(
                ["rclone", "link", remote_dest],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                check=True,
            )
            folder_link = link_result.stdout.strip()
            print(f"URL truy cập:")
            print(folder_link)
            print("-" * 50)
        except subprocess.CalledProcessError as e:
            print(
                f"Không thể tạo URL thư mục đích (Lỗi do remote hoặc cấp quyền). Chi tiết: {e.stderr.strip()}"
            )

        if noti_platform:
            print(f"Đang gửi thông báo qua {noti_platform}...")
            notifier = get_notifier(noti_platform)
            msg = f"✅ <b>Đồng bộ GDrive thành công!</b>\n\n📁 <b>Nguồn:</b> <code>{os.path.abspath(source_path)}</code>\n☁️ <b>Đích:</b> <code>{remote_dest}</code>"
            if folder_link:
                msg += f"\n🔗 <b>URL:</b> {folder_link}"
            notifier.send_message(msg)

    except subprocess.CalledProcessError as e:
        print(f"Lỗi khi thực thi rclone: {e}")


def list_directories(target_path, remote_name, is_deep=False, is_file=False):
    """Lấy danh sách các thư mục hoặc tệp từ Google Drive."""
    # Loại bỏ dấu ngoặc kép bọc quanh nếu chạy qua shell làm tham số chuỗi trống bị bọc
    if target_path in ['""', "''"]:
        target_path = ""

    clean_target_path = target_path.strip("/")

    if target_path and not target_path.startswith("/"):
        target_path = "/" + target_path

    remote_dest = f"{remote_name}{target_path}"

    item_type = "tệp tin" if is_file else "thư mục"
    mode_flag = "--files-only" if is_file else "--dirs-only"

    if is_deep:
        print(f'Đang lấy danh sách {item_type} đệ quy (deep) từ "{remote_dest}"')
        command = ["rclone", "lsf", remote_dest, mode_flag, "-R"]
    else:
        print(f'Đang lấy danh sách {item_type} trực tiếp từ "{remote_dest}"')
        command = ["rclone", "lsf", remote_dest, mode_flag]

    try:
        result = subprocess.run(
            command, stdout=subprocess.PIPE, text=True, encoding="utf-8", check=True
        )
        print("-" * 50)
        output = result.stdout.strip()
        if output:
            lines_to_print = []
            if is_deep:
                for line in output.split("\n"):
                    if not is_file:
                        line = line.strip().rstrip("/")
                    else:
                        line = line.strip()

                    if not line:
                        continue

                    if clean_target_path:
                        lines_to_print.append(f"{clean_target_path}/{line}")
                    else:
                        lines_to_print.append(line)
            else:
                for line in output.split("\n"):
                    if line.strip():
                        lines_to_print.append(line.strip())

            lines_to_print.sort(key=lambda s: s.lower())
            for line in lines_to_print:
                print(line)
        else:
            print(f"(Không có {item_type} nào)")
        print("-" * 50)
    except subprocess.CalledProcessError as e:
        print(f"Lỗi khi thực thi rclone lấy danh sách: {e}")


def _render_guide_line_rich(line: str):
    """Tô màu ngữ nghĩa từng dòng của AUTH_GUIDE.txt bằng rich.text.Text."""
    from rich.text import Text

    stripped = line.strip()
    if not stripped:
        return Text("")

    # Đường phân cách nhỏ
    if re.match(r"^-{10,}$", stripped):
        return Text(line, style="bright_black")

    # Banner tiêu đề có mũi tên ===> ... <===
    if stripped.startswith("===>") and stripped.endswith("<==="):
        return Text(line, style="bold bright_green")

    # Tiêu đề bước / mục chính
    if re.match(r"^(BƯỚC\s+\d+:|\d+\.\s+[A-ZÀ-ỸĐ][A-ZÀ-ỸĐ0-9\s`()\-/]+|LƯU Ý QUAN TRỌNG|TẠI SAO\b|CÁC BƯỚC THỰC HIỆN)", stripped):
        return Text(line, style="bold bright_yellow")

    # Cảnh báo nghiêm trọng
    if stripped.startswith("***") or "KHÔNG chọn" in stripped or "BẮT BUỘC" in stripped:
        return Text(line, style="bold bright_red")

    # Dòng prompt cấu hình rclone hoặc PowerShell transcript
    if re.match(r"^(PS\s+[A-Z]:\\|[A-Z]:\\[^>]*>|client_id>|client_secret>|scope>|service_account_file>|name>|Storage>|y/n>|y/e/d>|n/s/q>|e/n/d/r/c/s/q>)", stripped):
        t = Text()
        if ">" in line:
            head, tail = line.split(">", 1)
            t.append(head + ">", style="bold magenta")
            t.append(tail, style="bright_white")
            return t
        return Text(line, style="bold magenta")

    # Dòng lệnh CLI thực thi (mod / rclone / winget)
    if re.match(r"^(mod|rclone|winget)\s+", stripped):
        t = Text()
        lead_ws = line[: len(line) - len(line.lstrip())]
        t.append(lead_ws)
        token_re = re.compile(r'("[^"]*"|--?[A-Za-z0-9_-]+|:[A-Za-z0-9_/-]*|\S+|\s+)')
        is_first = True
        for m in token_re.finditer(stripped):
            tok = m.group(0)
            if tok.isspace():
                t.append(tok)
            elif tok.startswith('"') and tok.endswith('"'):
                t.append(tok, style="bright_yellow")
                is_first = False
            elif tok.startswith("-"):
                t.append(tok, style="bold bright_cyan")
                is_first = False
            elif is_first:
                t.append(tok, style="bold bright_green")
                is_first = False
            else:
                t.append(tok, style="bright_white")
        return t

    # Highlight nhãn "Key : Value" (vd: Name :, Storage:, Scope :, Options:)
    kv_match = re.match(r"^(\s*(?:[-*]\s+)?)(Name|Storage|Scope|Client ID|Client Secret|Redirect URL|LƯU Ý|Ghi chú|Remote nguồn[^:]*|Remote đích[^:]*)(\s*:\s*)(.*)$", line)
    if kv_match:
        prefix, key, sep, val = kv_match.groups()
        t = Text()
        t.append(prefix, style="cyan")
        t.append(key + sep, style="bold cyan")
        t.append(val, style="white")
        return t

    # Highlight URL, inline backticks `...`, và từ khóa LƯU Ý trong dòng văn bản thường
    t = Text()
    inline_re = re.compile(r"(https?://\S+|`[^`]+`|LƯU Ý:|drive\.readonly|drive\.appfolder|invalid_grant)")
    pos = 0
    for m in inline_re.finditer(line):
        if m.start() > pos:
            base_style = "bright_black" if stripped.startswith("(") and stripped.endswith(")") else "white"
            t.append(line[pos : m.start()], style=base_style)
        tok = m.group(0)
        if tok.startswith(("http://", "https://")):
            t.append(tok, style="underline bright_blue")
        elif tok.startswith("`") and tok.endswith("`"):
            t.append(tok[1:-1], style="bold bright_cyan")
        elif tok == "LƯU Ý:":
            t.append(tok, style="bold bright_yellow")
        elif tok in ("drive.appfolder", "invalid_grant"):
            t.append(tok, style="bold bright_red")
        else:
            t.append(tok, style="bold bright_green")
        pos = m.end()
    if pos < len(line):
        base_style = "bright_black" if stripped.startswith("(") and stripped.endswith(")") else "white"
        t.append(line[pos:], style=base_style)
    return t


def _print_auth_guide_colorful(content: str) -> None:
    """In nội dung AUTH_GUIDE.txt ra terminal dạng colorful log bằng thư viện rich."""
    try:
        from rich import box
        from rich.console import Console
        from rich.panel import Panel
    except ImportError:
        print(content)
        return

    console = Console()
    lines = content.splitlines()
    i = 0
    console.print()
    while i < len(lines):
        stripped = lines[i].strip()
        # Gom block tiêu đề lớn: ===...=== / title lines / ===...===
        if (
            re.match(r"^={10,}$", stripped)
            and i + 2 < len(lines)
            and not re.match(r"^={10,}$", lines[i + 1].strip())
        ):
            j = i + 1
            title_lines: list[str] = []
            while j < len(lines) and not re.match(r"^={10,}$", lines[j].strip()):
                title_lines.append(lines[j].strip())
                j += 1
            if j < len(lines) and re.match(r"^={10,}$", lines[j].strip()) and title_lines:
                title_text = "\n".join(tl for tl in title_lines if tl)
                console.print(
                    Panel(
                        f"[bold bright_cyan]{title_text}[/bold bright_cyan]",
                        box=box.ROUNDED,
                        border_style="cyan",
                        padding=(0, 2),
                    )
                )
                i = j + 1
                continue

        console.print(_render_guide_line_rich(lines[i]))
        i += 1

    console.print()
    console.print(
        "[bold bright_yellow]💡 Mẹo:[/bold bright_yellow] "
        "Chạy [bold bright_cyan]mod gdrive guide --notepad[/bold bright_cyan] "
        "(hoặc [bold bright_cyan]-n[/bold bright_cyan]) để mở toàn văn hướng dẫn trong Notepad."
    )
    console.print()


def display_auth_guide(args: list[str] | None = None):
    raw_args = list(args or [])
    use_notepad = False
    for arg in raw_args:
        if arg in ("--notepad", "-n"):
            use_notepad = True
        else:
            print(f"\033[91m❌ Lỗi: Tham số hoặc cờ không hợp lệ '{arg}'.\033[0m")
            print("\033[93m💡 Cú pháp: mod gdrive guide [--notepad | -n]\033[0m")
            sys.exit(1)

    if not os.path.isfile(AUTH_GUIDE_FILE):
        print(f"\033[91m❌ Lỗi: Không tìm thấy file hướng dẫn tại `{AUTH_GUIDE_FILE}`.\033[0m")
        sys.exit(1)

    if use_notepad:
        notepad_exe = resolve_executable("notepad.exe") or "notepad.exe"
        print(f"\033[92m>>> Đang mở hướng dẫn trong Notepad:\033[0m \033[96m{AUTH_GUIDE_FILE}\033[0m")
        subprocess.Popen(
            [notepad_exe, str(AUTH_GUIDE_FILE)],
            shell=False,
        )
        sys.exit(0)

    content = Path(AUTH_GUIDE_FILE).read_text(encoding="utf-8", errors="replace")
    _print_auth_guide_colorful(content)
    sys.exit(0)


def reset_config():
    print("Đang tiến hành làm mới cấu hình rclone...")

    try:
        result = subprocess.run(
            ["rclone", "listremotes"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            check=True,
        )
        remotes = [
            r.strip().rstrip(":")
            for r in result.stdout.strip().split("\n")
            if r.strip()
        ]
    except subprocess.CalledProcessError:
        remotes = []

    print("\nChọn 1 remote để xóa:")
    if remotes:
        for r in remotes:
            print(f"- {r}")
    else:
        print("(Không có remote nào được tìm thấy)")

    choice = input("\nNhập tên remote để xóa (để trống để xóa toàn bộ): ").strip()

    if choice:
        remote_to_delete = choice.rstrip(":")
        try:
            subprocess.run(["rclone", "config", "delete", remote_to_delete], check=True)
            print(f"Đã xóa cấu hình của remote: {remote_to_delete}")

            current_local = load_remote_name()
            if current_local and current_local.replace(":", "") == remote_to_delete:
                cfg_file = _get_config_file(for_write=False)
                if os.path.exists(cfg_file):
                    os.remove(cfg_file)
                    print(
                        f"Đã xóa kèm file cấu hình nội bộ tại {cfg_file} do trùng với remote vừa xóa."
                    )
        except subprocess.CalledProcessError:
            print(
                f"Lỗi: Không tìm thấy hoặc không thể xóa remote '{remote_to_delete}'."
            )
    else:
        confirm = (
            input(
                "Cảnh báo: Chuẩn bị xóa toàn bộ nội dung trong file cấu hình rclone, bạn có chắc muốn xóa chứ? Nhập 'y' để xóa, nhập 'n' để bỏ qua: "
            )
            .strip()
            .lower()
        )
        if confirm == "y":
            try:
                result = subprocess.run(
                    ["rclone", "config", "file"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    check=True,
                )
                output = result.stdout

                lines = output.strip().split("\n")
                config_path = None
                for i, line in enumerate(lines):
                    if "Configuration file is stored at:" in line:
                        if i + 1 < len(lines):
                            config_path = lines[i + 1].strip()
                        break

                if config_path and os.path.exists(config_path):
                    os.remove(config_path)
                    print(f"Đã xóa file cấu hình rclone tại: {config_path}")
                else:
                    print(
                        "Không tìm thấy file cấu hình rclone hoặc nó đã bị xóa từ trước."
                    )

            except subprocess.CalledProcessError as e:
                print(f"Lỗi khi chạy lệnh rclone config file: {e}")
            except Exception as e:
                print(f"Lỗi khi xóa file cấu hình rclone: {e}")

            cfg_file = _get_config_file(for_write=False)
            if os.path.exists(cfg_file):
                try:
                    os.remove(cfg_file)
                    print(f"Đã xóa file cấu hình nội bộ tại: {cfg_file}")
                except Exception as e:
                    print(f"Lỗi khi xóa {cfg_file}: {e}")

            print("Quá trình reset toàn bộ hoàn tất!")
        else:
            print("Đã bỏ qua xóa toàn bộ file cấu hình.")

    sys.exit(0)


def _format_bytes_compact(num_bytes: int | float | None) -> str:
    if num_bytes is None or not isinstance(num_bytes, (int, float)) or num_bytes < 0:
        return "Không xác định"
    val = float(num_bytes)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if val < 1024.0 or unit == "TiB":
            return f"{int(val)} B" if unit == "B" else f"{val:.2f} {unit}"
        val /= 1024.0
    return f"{val:.2f} TiB"


def show_remote_info(remote_name):
    cyan_b = "\033[96;1m"
    green = "\033[92m"
    yellow = "\033[93m"
    red = "\033[91m"
    white = "\033[97m"
    gray = "\033[90m"
    reset = "\033[0m"

    norm_remote = (remote_name or "").strip()
    if not norm_remote.endswith(":"):
        norm_remote += ":"
    clean_remote = norm_remote.rstrip(":")
    rclone_exe = resolve_executable("rclone") or "rclone"

    default_remote = (load_remote_name() or "").strip()
    default_badge = f" {cyan_b}(mặc định sync/list/dl){reset}" if default_remote.lower() == norm_remote.lower() else ""

    print(f"\n{cyan_b}☁️  THÔNG TIN REMOTE GOOGLE DRIVE: {norm_remote}{reset}{default_badge}")
    print(f"{gray}{'─' * 74}{reset}")

    # 1. Dung lượng qua `rclone about --json` (chụp stderr để không xì CRITICAL thô)
    print(f"{cyan_b}▸ Dung lượng tài khoản{reset}")
    try:
        about_result = subprocess.run(
            [rclone_exe, "about", norm_remote, "--json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            timeout=30,
        )
        if about_result.returncode == 0 and about_result.stdout.strip():
            try:
                data = json.loads(about_result.stdout)
                if isinstance(data, dict):
                    total = data.get("total")
                    used = data.get("used")
                    free = data.get("free")
                    trashed = data.get("trashed")
                    print(f"  {gray}•{reset} Tổng       : {white}{_format_bytes_compact(total)}{reset}")
                    print(f"  {gray}•{reset} Đã dùng    : {white}{_format_bytes_compact(used)}{reset}")
                    if free is not None:
                        print(f"  {gray}•{reset} Còn trống  : {green}{_format_bytes_compact(free)}{reset}")
                    if trashed is not None:
                        print(f"  {gray}•{reset} Thùng rác  : {gray}{_format_bytes_compact(trashed)}{reset}")
                else:
                    print(f"  {about_result.stdout.strip()}")
            except json.JSONDecodeError:
                print(f"  {about_result.stdout.strip()}")
        else:
            err_txt = (about_result.stderr or about_result.stdout).strip()
            err_low = err_txt.lower()
            if "empty token found" in err_low:
                print(f"  {yellow}⚠️  Remote `{norm_remote}` chưa được đăng nhập/xác thực OAuth (chưa có token).{reset}")
                print(f"  {gray}💡 Chạy: `mod gdrive setup --reconnect {clean_remote}` để đăng nhập lại.{reset}")
            elif "invalid_grant" in err_low or "token expired" in err_low or "token has been expired" in err_low:
                print(f"  {yellow}⚠️  Token OAuth của `{norm_remote}` đã hết hạn (chế độ Testing hết hạn sau 7 ngày).{reset}")
                print(f"  {gray}💡 Chạy: `mod gdrive setup --reconnect {clean_remote}` để gia hạn.{reset}")
            else:
                print(f"  {yellow}⚠️  Không thể lấy thông tin dung lượng.{reset}")
                if err_txt:
                    print(f"  {gray}Chi tiết: {err_txt.splitlines()[0]}{reset}")
    except subprocess.TimeoutExpired:
        print(f"  {yellow}⚠️  Quá thời gian chờ (30s) khi kiểm tra dung lượng `{norm_remote}`.{reset}")
        print(f"  {gray}💡 Nếu remote đang dùng `client_id mặc định`, hãy gắn `client_id` riêng bằng `mod gdrive setup`.{reset}")
    except FileNotFoundError:
        print(f"  {red}❌ Không tìm thấy lệnh `rclone` trong PATH.{reset}")

    # 2. Cấu hình tóm tắt từ `rclone config show` (che token, client_secret và client_id)
    print(f"\n{cyan_b}▸ Cấu hình trên rclone{reset}")
    try:
        config_result = subprocess.run(
            [rclone_exe, "config", "show", clean_remote],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            timeout=15,
        )
        if config_result.returncode != 0:
            err_cfg = (config_result.stderr or config_result.stdout).strip()
            print(f"  {yellow}⚠️  Không lấy được cấu hình chi tiết: {err_cfg or config_result.returncode}{reset}")
        else:
            parsed_cfg: dict[str, str] = {}
            extra_lines: list[tuple[str, str]] = []
            for raw_line in config_result.stdout.splitlines():
                s = raw_line.strip()
                if not s or s.startswith("[") or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                k = k.strip()
                v = v.strip()
                parsed_cfg[k.lower()] = v
                if k.lower() not in ("type", "scope", "client_id", "client_secret", "token", "team_drive"):
                    extra_lines.append((k, v))

            rtype = parsed_cfg.get("type", "(không rõ)")
            scope = parsed_cfg.get("scope", "")
            client_id = parsed_cfg.get("client_id", "")
            client_secret = parsed_cfg.get("client_secret", "")
            token = parsed_cfg.get("token", "")
            team_drive = parsed_cfg.get("team_drive", "")

            print(f"  {gray}•{reset} Loại (type)    : {white}{rtype}{reset}")
            if scope == "drive.readonly":
                print(f"  {gray}•{reset} Quyền (scope)  : {green}drive.readonly (chỉ đọc){reset}")
            elif scope == "drive":
                print(f"  {gray}•{reset} Quyền (scope)  : {yellow}drive (toàn quyền / full access){reset}")
            elif scope:
                print(f"  {gray}•{reset} Quyền (scope)  : {white}{scope}{reset}")

            if client_id:
                print(f"  {gray}•{reset} Client ID      : {green}Đã cấu hình riêng{reset} {gray}(***_HIDDEN_***){reset}")
            else:
                print(f"  {gray}•{reset} Client ID      : {yellow}Mặc định của rclone{reset} {gray}(khuyến nghị tạo riêng){reset}")

            if client_secret:
                print(f"  {gray}•{reset} Client Secret  : {gray}***_HIDDEN_***{reset}")

            if token:
                print(f"  {gray}•{reset} OAuth Token    : {green}Đã có token{reset} {gray}(***_HIDDEN_***){reset}")
            else:
                print(f"  {gray}•{reset} OAuth Token    : {red}Chưa có token — cần xác thực{reset}")

            if team_drive:
                print(f"  {gray}•{reset} Shared Drive   : {white}{team_drive}{reset}")

            for k, v in extra_lines:
                if any(s_word in k.lower() for s_word in ("token", "secret", "password", "pass", "key")):
                    print(f"  {gray}•{reset} {k:<15}: {gray}***_HIDDEN_***{reset}")
                else:
                    print(f"  {gray}•{reset} {k:<15}: {white}{v}{reset}")
    except (subprocess.SubprocessError, FileNotFoundError) as e:
        print(f"  {yellow}⚠️  Cảnh báo không lấy được cấu hình chi tiết: {e}{reset}")

    print(f"{gray}{'─' * 74}{reset}\n")


def delete_folder_on_remote(target_path, remote_name):
    if target_path in ['""', "''"]:
        target_path = ""

    target_path = target_path.strip()

    if not target_path or target_path == "/":
        print("Lỗi: Đường dẫn rỗng hoặc là thư mục gốc (root), xin đừng làm vậy!")
        return

    if not target_path.startswith("/"):
        target_path = "/" + target_path

    remote_dest = f"{remote_name}{target_path}"

    print(f"Đang tiến hành xóa: {remote_dest} ...")
    try:
        subprocess.run(["rclone", "purge", remote_dest], check=True)
        print(
            f"Đã xóa thành công toàn bộ thư mục '{target_path.strip('/')}' trên remote!"
        )
    except subprocess.CalledProcessError as e:
        print(f"Đã xảy ra lỗi trong quá trình xóa thư mục: {e}")


def get_url_from_remote(target_path, remote_name):
    if target_path in ['""', "''"]:
        target_path = ""

    target_path = target_path.strip()

    if target_path and not target_path.startswith("/"):
        target_path = "/" + target_path

    remote_dest = f"{remote_name}{target_path}"

    print(f"Đang lấy URL truy cập cho: {remote_dest} ...")
    try:
        link_result = subprocess.run(
            ["rclone", "link", remote_dest],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            check=True,
        )
        folder_link = link_result.stdout.strip()
        print(f"URL: \n{folder_link}")
    except subprocess.CalledProcessError as e:
        print(f"Lỗi khi lấy URL: {e.stderr.strip()}")


def switch_actions():
    action = sys.argv[1] if len(sys.argv) > 1 else None

    if action == GDRIVE_ACTION_SETUP:
        from features.sync_to_gdrive.setup_cmd import main as setup_main

        sys.exit(setup_main(sys.argv[2:]))
    elif action == GDRIVE_ACTION_BACKUP_DATA:
        from features.sync_to_gdrive.backup_data import main as backup_data_main

        sys.exit(backup_data_main(sys.argv[2:]))
    elif action == GDRIVE_ACTION_GUIDE:
        display_auth_guide(sys.argv[2:])
    elif action == GDRIVE_ACTION_RESET:
        reset_config()
    elif action == GDRIVE_ACTION_REMOTE:
        extra_args = sys.argv[2:]
        if len(extra_args) > 1:
            print("\033[91m❌ Lỗi: Cú pháp `mod gdrive remote [remote_name]` chỉ nhận tối đa 1 tên remote.\033[0m")
            sys.exit(1)
        if extra_args:
            req_remote = extra_args[0].strip()
            if not req_remote.endswith(":"):
                req_remote += ":"
            if not check_remote_exists(req_remote):
                print(f"\033[91m❌ Không tìm thấy remote '{req_remote}' trong rclone.\033[0m")
                print("\033[93m💡 Chạy `mod gdrive setup --status` để xem danh sách remote hiện có.\033[0m")
                sys.exit(1)
            rclone_remote = req_remote
        else:
            rclone_remote = load_remote_name()
            if not rclone_remote or not check_remote_exists(rclone_remote):
                rclone_remote = run_setup_flow()
        show_remote_info(rclone_remote)
    elif action == GDRIVE_ACTION_DEL_FD:
        target_path = sys.argv[2] if len(sys.argv) > 2 else ""
        if not target_path:
            print("Cú pháp: mod gdrive del-fd <tên_thư_mục_trên_remote>")
            sys.exit(1)

        rclone_remote = load_remote_name()
        if not rclone_remote or not check_remote_exists(rclone_remote):
            rclone_remote = run_setup_flow()

        # Hỏi xác nhận
        confirm = input(
            f'Có chắc muốn xóa thư mục "{target_path}" ko? nhập y để xóa, nhập n để hủy: '
        ).strip()
        if confirm == "y":
            delete_folder_on_remote(target_path, rclone_remote)
        else:
            print("Đã hủy bỏ thao tác xóa.")
    elif action in (GDRIVE_ACTION_URL, GDRIVE_ACTION_LINK):
        target_path = sys.argv[2] if len(sys.argv) > 2 else ""
        if not target_path:
            print("Cú pháp: mod gdrive url|link <đường_dẫn_trên_remote>")
            sys.exit(1)

        rclone_remote = load_remote_name()
        if not rclone_remote or not check_remote_exists(rclone_remote):
            rclone_remote = run_setup_flow()

        get_url_from_remote(target_path, rclone_remote)
    elif action == GDRIVE_ACTION_FD_SIZE:
        from features.sync_to_gdrive.inspect_cmd import handle_fd_size

        sys.exit(
            handle_fd_size(
                sys.argv[2:],
                load_default_remote=load_remote_name,
                setup_fallback=run_setup_flow,
            )
        )
    elif action in (GDRIVE_ACTION_LIST, GDRIVE_ACTION_LS):
        from features.sync_to_gdrive.inspect_cmd import (
            handle_list_sorted_by_size,
            parse_list_args,
            resolve_remote_and_path,
        )

        args_list = sys.argv[2:]
        try:
            parsed = parse_list_args(args_list)
        except SystemExit as exc:
            sys.exit(int(exc.code) if isinstance(exc.code, int) else 1)

        if parsed.sort_size:
            sys.exit(
                handle_list_sorted_by_size(
                    args_list,
                    load_default_remote=load_remote_name,
                    setup_fallback=run_setup_flow,
                )
            )

        if parsed.asc or parsed.desc:
            print("\033[91m❌ Lỗi: Cờ `--asc` / `--desc` chỉ dùng chung với `--sort-size`.\033[0m")
            print("\033[93m💡 Ví dụ: `mod gdrive ls --sort-size --asc` hoặc `mod gdrive list --sort-size --desc`\033[0m")
            sys.exit(1)

        rclone_exe = resolve_executable("rclone") or "rclone"
        rclone_remote, subpath = resolve_remote_and_path(
            rclone_exe,
            parsed.target_path,
            remote_override=parsed.remote,
            load_default_remote=load_remote_name,
            setup_fallback=run_setup_flow,
        )
        list_directories(subpath, rclone_remote, parsed.deep, parsed.file)
    elif action == GDRIVE_ACTION_SYNC:
        args_list = sys.argv[2:]
        noti_platform = None

        # Parse --noti flag
        if "--noti" in args_list:
            idx = args_list.index("--noti")
            # Kiểm tra xem có value phía sau --noti hay không
            if idx + 1 < len(args_list) and not args_list[idx + 1].startswith("-"):
                noti_platform = args_list[idx + 1]
                del args_list[idx : idx + 2]
            else:
                noti_platform = "telegram"  # Default
                del args_list[idx]

        if len(args_list) < 2:
            print(
                'Cú pháp: mod gdrive sync "<folder nguồn>" "<path đích trên gdrive>" [--noti [platform]]'
            )
            sys.exit(1)

        source_dir = args_list[0]
        dest_dir = args_list[1]

        # Bước 1: Lấy tên remote từ tệp JSON
        rclone_remote = load_remote_name()

        # Bước 2: Nếu chưa có JSON hoặc remote không tồn tại, yêu cầu thiết lập
        if not rclone_remote or not check_remote_exists(rclone_remote):
            rclone_remote = run_setup_flow()

        # Bước 3: Tiến hành đồng bộ
        sync_to_gdrive(source_dir, dest_dir, rclone_remote, noti_platform)
    elif action == GDRIVE_ACTION_DL:
        args_list = sys.argv[2:]
        if len(args_list) < 1:
            print("Cú pháp: mod gdrive dl <url_cần_tải> [--dest <đường_dẫn_lưu>]")
            sys.exit(1)

        url = args_list[0]
        dest_path = os.getcwd()

        if "--dest" in args_list:
            idx = args_list.index("--dest")
            if idx + 1 < len(args_list) and not args_list[idx + 1].startswith("-"):
                dest_path = args_list[idx + 1]

        if dest_path == ".":
            dest_path = os.getcwd()

        # Xử lý flag --folder <tên_thư_mục>
        folder_suffix = None
        if "--folder" in args_list:
            idx = args_list.index("--folder")
            if idx + 1 < len(args_list) and not args_list[idx + 1].startswith("-"):
                folder_suffix = args_list[idx + 1]
        
        if folder_suffix:
            # Loại bỏ drive letter và dấu xuyệt ở đầu để ép nó nằm bên trong dest_path
            _, tail = os.path.splitdrive(folder_suffix)
            dest_path = os.path.join(dest_path, tail.lstrip("\\/"))

        # Đảm bảo đường dẫn đích tồn tại
        if not os.path.exists(dest_path):
            os.makedirs(dest_path, exist_ok=True)

        print(f"Đang tải xuống từ URL: {url}")
        print(f"Thư mục đích: {dest_path}")

        # Kiểm tra xem đây có phải là link Google Drive hay không
        is_gdrive_link = "drive.google.com" in url or "docs.google.com" in url
        is_folder = "folders/" in url or "drive/folders" in url

        rclone_success = False
        print(">> Thử sử dụng rclone...")

        if is_gdrive_link:
            import re
            match = re.search(r'[/=]([a-zA-Z0-9_-]{25,})', url)
            gdrive_id = match.group(1) if match else None

            if gdrive_id:
                print(f">> Nhận diện được Google Drive ID: {gdrive_id}")
                
                # Gọi hàm load remote để dùng rclone (nếu chưa có thì gọi setup)
                rclone_remote = load_remote_name()
                if not rclone_remote or not check_remote_exists(rclone_remote):
                    rclone_remote = run_setup_flow()
                
                if is_folder:
                    rclone_cmd = ["rclone", "copy", f"{rclone_remote}", dest_path, "--drive-root-folder-id", gdrive_id, "--progress"]
                else:
                    # Đối với file, dùng backend copyid và output dir có gạch chéo cuối để lấy tên gốc
                    output_dir = os.path.join(dest_path, "")
                    rclone_cmd = ["rclone", "backend", "copyid", f"{rclone_remote}", gdrive_id, output_dir]
                
                try:
                    subprocess.run(rclone_cmd, check=True)
                    rclone_success = True
                    print(">> Tải xuống thành công bằng rclone.")
                except subprocess.CalledProcessError as e:
                    print(f">> rclone gặp lỗi (có thể do ID truy cập bị chặn hoặc cấu hình lỗi): {e}")
            else:
                print(">> Không thể trích xuất ID từ link Google Drive, không thể dùng rclone API.")
        else:
            # Thử tải xuống bằng rclone copyurl cho các link thông thường
            rclone_cmd = ["rclone", "copyurl", url, dest_path, "--auto-filename"]
            try:
                subprocess.run(rclone_cmd, check=True)
                rclone_success = True
                print(">> Tải xuống thành công bằng rclone.")
            except subprocess.CalledProcessError as e:
                print(f">> rclone gặp lỗi: {e}")

        if rclone_success:
            sys.exit(0)

        print(">> Chuyển sang sử dụng thư viện gdown (fallback)...")

        from configs.app_paths import is_frozen

        # Fallback qua thư viện gdown
        try:
            import gdown
        except ImportError:
            if is_frozen():
                print("❌ Lỗi: Thiếu module `gdown` trong bản đóng gói.")
                sys.exit(1)
            print(">> Thư viện gdown chưa được cài đặt. Đang tiến hành cài đặt gdown...")
            try:
                subprocess.run([sys.executable, "-m", "pip", "install", "gdown"], check=True)
                import gdown
            except subprocess.CalledProcessError as e:
                print(f">> Lỗi khi cài đặt gdown: {e}")
                sys.exit(1)

        try:
            output_dir = os.path.join(dest_path, "")
            is_gdrive_folder = "folders/" in url or "drive/folders" in url
            if is_frozen():
                if is_gdrive_folder:
                    gdown.download_folder(url=url, output=output_dir, quiet=False)
                else:
                    gdown.download(url=url, output=output_dir, quiet=False, fuzzy=True)
            else:
                gdown_cmd = [sys.executable, "-m", "gdown", url, "-O", output_dir]
                if is_gdrive_folder:
                    gdown_cmd.append("--folder")
                subprocess.run(gdown_cmd, check=True)
            print(">> Tải xuống thành công bằng gdown.")
        except Exception as e:
            print(f">> Lỗi khi tải xuống bằng gdown: {e}")
            sys.exit(1)
    else:
        raise InvalidActionError("gdrive", action or "", SUPPORTED_ACTIONS)


def main(argv: list[str] | None = None) -> None:
    if argv is not None:
        sys.argv = ["sync_to_gdrive.py", *argv]

    if len(sys.argv) < 2:
        raise MissingActionError("gdrive", SUPPORTED_ACTIONS)

    action = sys.argv[1]
    if action in SUPPORTED_ACTIONS and action not in (
        GDRIVE_ACTION_BACKUP_DATA,
        GDRIVE_ACTION_GUIDE,
        GDRIVE_ACTION_SETUP,
        GDRIVE_ACTION_REMOTE,
        GDRIVE_ACTION_LIST,
        GDRIVE_ACTION_LS,
        GDRIVE_ACTION_FD_SIZE,
    ):
        print("Kiểm tra các tham số đầu vào...")

    try:
        switch_actions()
    except KeyboardInterrupt:
        if action in (GDRIVE_ACTION_BACKUP_DATA, GDRIVE_ACTION_SETUP, GDRIVE_ACTION_LIST, GDRIVE_ACTION_LS, GDRIVE_ACTION_FD_SIZE):
            print("\n\nTiến trình Google Drive đã bị ngắt (KeyboardInterrupt).")
            sys.exit(130)
        print("\n\nTiến trình đồng bộ Google Drive đã bị ngắt (KeyboardInterrupt).")
        sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except (InvalidActionError, MissingActionError) as exc:
        handle_cli_error(exc)
