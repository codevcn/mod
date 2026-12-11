#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
git_download.py - Tải thư mục hoặc tệp trực tiếp từ GitHub Repository:
- mod git dl-folder <git_folder_url> [dest_download_path] [-d|--dest <path>] [-p|--pick]
- mod git dl-file <git_file_url> [dest_download_path] [-d|--dest <path>] [-p|--pick]

Khi không truyền thư mục đích trên CLI, script sẽ hỏi người dùng chọn thư mục lưu trên máy tính
(hỗ trợ chọn nhanh thư mục hiện tại, thư mục Downloads mặc định, hộp thoại Windows Explorer,
hoặc nhập/dán đường dẫn bất kỳ).

Bảo đảm giữ nguyên vẹn 100% nội dung gốc trên GitHub, không tự ý can thiệp
hay khởi tạo file/thư mục cấu hình git (.git) ở đích.
"""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from colorama import init, Fore, Style

# Cấu hình UTF-8 cho Windows Console
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

init(autoreset=True)

_SRC_ROOT = str(Path(__file__).resolve().parents[1])
if _SRC_ROOT not in sys.path:
    sys.path.insert(0, _SRC_ROOT)


def _get_configured_paths() -> tuple[str, str]:
    """Lấy động DEFAULT_DOWNLOAD_DIR và OPEN_ALIASES_FILE_PATH từ `configs.paths`."""
    try:
        from configs import paths as cfg_paths

        dl_dir = str(getattr(cfg_paths, "DEFAULT_DOWNLOAD_DIR", "") or "").strip()
        aliases_file = str(getattr(cfg_paths, "OPEN_ALIASES_FILE_PATH", "") or "").strip()
        return dl_dir, aliases_file
    except Exception:
        return "", ""


def _load_saved_aliases(aliases_file: str) -> dict[str, str]:
    """Đọc an toàn danh sách alias thư mục từ `open_aliases.json` nếu có."""
    if not aliases_file or not os.path.isfile(aliases_file):
        return {}
    try:
        with open(aliases_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items() if str(v).strip()}
    except Exception:
        pass
    return {}


def open_windows_folder_dialog(initial_dir: str, description: str) -> str | None:
    """
    Mở hộp thoại chọn thư mục Windows Explorer (`FolderBrowserDialog`) qua PowerShell STA.
    Trả về đường dẫn đã chọn hoặc None nếu người dùng bấm Cancel / môi trường không hỗ trợ GUI.
    """
    if not sys.platform.startswith("win"):
        return None
    ps_exe = shutil.which("powershell")
    if not ps_exe:
        return None

    safe_initial = initial_dir if os.path.isdir(initial_dir) else os.path.expanduser("~")
    ps_initial = safe_initial.replace("'", "''")
    ps_desc = description.replace("'", "''")
    ps_script = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$owner = New-Object System.Windows.Forms.Form; "
        "$owner.TopMost = $true; "
        "$owner.StartPosition = [System.Windows.Forms.FormStartPosition]::Manual; "
        "$owner.Location = New-Object System.Drawing.Point(-32000, -32000); "
        "$dialog = New-Object System.Windows.Forms.FolderBrowserDialog; "
        f"$dialog.Description = '{ps_desc}'; "
        f"$dialog.SelectedPath = '{ps_initial}'; "
        "$dialog.ShowNewFolderButton = $true; "
        "$res = $dialog.ShowDialog($owner); "
        "$owner.Dispose(); "
        "if ($res -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $dialog.SelectedPath }"
    )

    try:
        proc = subprocess.run(
            [ps_exe, "-NoProfile", "-Sta", "-Command", ps_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
    except Exception as exc:
        print(f"{Fore.YELLOW}⚠️  Không mở được hộp thoại chọn thư mục Windows: {exc}{Style.RESET_ALL}")
        return None

    if proc.returncode != 0:
        err = (proc.stderr or "").strip()
        if err:
            print(f"{Fore.YELLOW}⚠️  Hộp thoại chọn thư mục gặp lỗi: {err}{Style.RESET_ALL}")
        return None

    selected = proc.stdout.strip()
    return selected or None


def _normalize_user_path(raw_path: str) -> str:
    """Chuẩn hóa đường dẫn người dùng nhập (gỡ ngoặc kép, mở rộng `~` và biến môi trường)."""
    cleaned = raw_path.strip().strip('"').strip("'").strip()
    expanded = os.path.expandvars(os.path.expanduser(cleaned))
    return os.path.abspath(expanded)


def _confirm_and_prepare_directory(dir_path: str) -> str | None:
    """
    Xác thực thư mục đích; nếu chưa tồn tại trên đĩa thì hỏi xác nhận tạo mới.
    Trả về đường dẫn chuẩn hóa nếu sẵn sàng, hoặc None nếu người dùng không đồng ý / không hợp lệ.
    """
    if os.path.isfile(dir_path):
        print(
            f"{Fore.RED}❌ Đường dẫn `{dir_path}` hiện là một tệp tin, không phải thư mục.{Style.RESET_ALL}\n"
            f"   Vui lòng chọn hoặc nhập đường dẫn đến một thư mục."
        )
        return None

    if not os.path.isdir(dir_path):
        print(f"\n{Fore.YELLOW}⚠️  Thư mục `{dir_path}` hiện chưa tồn tại trên máy.{Style.RESET_ALL}")
        try:
            mk = input("   Bạn có muốn tạo mới thư mục này để lưu vào đây không? (y/N): ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print("\n>>> Hủy thao tác.")
            sys.exit(0)
        if mk not in ("y", "yes"):
            print(f"{Fore.LIGHTBLACK_EX}>>> Đã bỏ qua; vui lòng chọn lại thư mục khác.{Style.RESET_ALL}")
            return None
        os.makedirs(dir_path, exist_ok=True)
        print(f"{Fore.GREEN}📁 Đã tạo thư mục:{Style.RESET_ALL} {dir_path}")

    return dir_path


def prompt_destination_folder(
    item_name: str,
    *,
    item_kind: str = "folder",
    use_gui_directly: bool = False,
) -> str:
    """
    Hiển thị menu hỏi người dùng muốn lưu thư mục/tệp tải từ GitHub vào thư mục nào trên máy tính.
    Hỗ trợ:
      - Chọn nhanh thư mục hiện tại (cwd)
      - Chọn nhanh `DEFAULT_DOWNLOAD_DIR` (nếu có cấu hình trong setup-config.json)
      - Mở hộp thoại Windows Explorer (Folder Picker)
      - Dán/nhập bất kỳ đường dẫn thư mục hoặc `@<alias>` từ `mod open`
    """
    cwd = os.path.abspath(".")
    dl_dir, aliases_file = _get_configured_paths()
    aliases = _load_saved_aliases(aliases_file)

    kind_label = "thư mục" if item_kind == "folder" else "tệp"
    dialog_desc = f"Chọn thư mục lưu {kind_label} '{item_name}' từ GitHub"

    if use_gui_directly:
        picked = open_windows_folder_dialog(cwd, dialog_desc)
        if picked:
            ready = _confirm_and_prepare_directory(_normalize_user_path(picked))
            if ready:
                print(f"{Fore.GREEN}📁 Đã chọn thư mục lưu:{Style.RESET_ALL} {Fore.CYAN}{ready}{Style.RESET_ALL}")
                return ready
        print(f"{Fore.YELLOW}⚠️  Chưa chọn được thư mục từ hộp thoại; chuyển sang menu chọn thủ công.{Style.RESET_ALL}")

    options: list[tuple[str, str, str]] = [
        ("cwd", "Thư mục hiện tại (mặc định Enter)", cwd),
    ]
    if dl_dir:
        dl_abs = _normalize_user_path(dl_dir)
        if dl_abs.lower() != cwd.lower():
            options.append(("downloads", "Thư mục Downloads mặc định", dl_abs))
    if sys.platform.startswith("win"):
        options.append(("gui", "Mở hộp thoại chọn thư mục (Windows Explorer)", ""))

    while True:
        print(f"\n{Fore.CYAN}{Style.BRIGHT}📁 CHỌN THƯ MỤC LƯU TRÊN MÁY TÍNH{Style.RESET_ALL}")
        print(f"  • Mục tiêu tải ({kind_label}): {Fore.WHITE}{Style.BRIGHT}{item_name}{Style.RESET_ALL}")
        print("─" * 74)
        for idx, (opt_kind, label, path_preview) in enumerate(options, 1):
            if opt_kind == "gui":
                print(f"  {Fore.GREEN}[{idx}]{Style.RESET_ALL} {label}")
            else:
                exists_tag = (
                    f"{Fore.LIGHTBLACK_EX}[tồn tại]{Style.RESET_ALL}"
                    if os.path.isdir(path_preview)
                    else f"{Fore.YELLOW}[chưa tạo]{Style.RESET_ALL}"
                )
                print(f"  {Fore.GREEN}[{idx}]{Style.RESET_ALL} {label:<34}: {Fore.CYAN}{path_preview}{Style.RESET_ALL} {exists_tag}")
        print(f"  {Fore.GREEN}[*]{Style.RESET_ALL} Hoặc nhập/dán trực tiếp đường dẫn thư mục bất kỳ (vd: D:\\Downloads)")
        if aliases:
            alias_preview = ", ".join(f"@{k}" for k in sorted(aliases)[:5])
            suffix = ", ..." if len(aliases) > 5 else ""
            print(f"  {Fore.LIGHTBLACK_EX}💡 Hỗ trợ @alias từ `mod open`: {alias_preview}{suffix}{Style.RESET_ALL}")
        print(f"  {Fore.GREEN}[q]{Style.RESET_ALL} Hủy thao tác tải xuống")
        print("─" * 74)

        try:
            raw = input(
                f"Chọn số (1-{len(options)}), dán đường dẫn thư mục (Enter = [1], 'q' = hủy): "
            ).strip()
        except (KeyboardInterrupt, EOFError):
            print("\n>>> Đã hủy thao tác tải xuống.")
            sys.exit(0)

        if raw.lower() in ("q", "quit", "exit"):
            print(">>> Đã hủy thao tác tải xuống.")
            sys.exit(0)

        if not raw:
            raw = "1"

        # Trường hợp 1: Nhập số thứ tự từ menu
        if raw.isdigit():
            idx = int(raw)
            if 1 <= idx <= len(options):
                opt_kind, _, opt_val = options[idx - 1]
                if opt_kind == "gui":
                    picked = open_windows_folder_dialog(cwd, dialog_desc)
                    if not picked:
                        print(f"{Fore.YELLOW}⚠️  Bạn chưa chọn thư mục nào trong hộp thoại. Vui lòng thử lại.{Style.RESET_ALL}")
                        continue
                    candidate = _normalize_user_path(picked)
                else:
                    candidate = opt_val

                ready = _confirm_and_prepare_directory(candidate)
                if ready:
                    return ready
                continue

            if not os.path.isdir(raw):
                print(
                    f"{Fore.RED}⚠️  Lựa chọn '{raw}' không hợp lệ. Vui lòng nhập số từ 1 đến {len(options)}, "
                    f"nhập đường dẫn thư mục, hoặc 'q' để hủy.{Style.RESET_ALL}"
                )
                continue

        # Trường hợp 2: Nhập @alias đã lưu qua `mod open add`
        if raw.startswith("@"):
            alias_key = raw[1:].strip()
            if alias_key in aliases:
                candidate = _normalize_user_path(aliases[alias_key])
                ready = _confirm_and_prepare_directory(candidate)
                if ready:
                    return ready
                continue
            print(f"{Fore.RED}❌ Không tìm thấy alias `@{alias_key}` trong `open_aliases.json`.{Style.RESET_ALL}")
            continue

        # Trường hợp 3: Nhập/dán đường dẫn thư mục tùy ý
        candidate = _normalize_user_path(raw)
        ready = _confirm_and_prepare_directory(candidate)
        if ready:
            return ready


def parse_github_folder_url(url: str):
    """
    Phân tích URL thư mục trên GitHub.
    Định dạng hợp lệ: https://github.com/<owner>/<repo>/tree/<branch>/<sub_path>
    """
    clean_url = url.strip().rstrip("/")
    pattern = r"^https?://github\.com/([^/]+)/([^/]+)/tree/([^/]+)/(.*?)$"
    match = re.match(pattern, clean_url)

    if not match:
        # Kiểm tra nếu người dùng truyền URL gốc repo
        repo_root_pattern = r"^https?://github\.com/([^/]+)/([^/]+)/?$"
        if re.match(repo_root_pattern, clean_url):
            raise ValueError(
                "URL bạn cung cấp là gốc của repository, không phải thư mục con.\n"
                "💡 Gợi ý: Để tải một thư mục cụ thể, URL cần có dạng: https://github.com/<owner>/<repo>/tree/<branch>/<path_to_folder>\n"
                "Nếu muốn tải toàn bộ repo, bạn có thể dùng lệnh 'git clone <repo_url>'."
            )
        raise ValueError(
            f"URL thư mục GitHub không hợp lệ: '{url}'\n"
            "Định dạng chuẩn yêu cầu:\n"
            "  https://github.com/<owner>/<repo>/tree/<branch>/<path_to_folder>\n"
            "Ví dụ:\n"
            "  https://github.com/obra/superpowers/tree/main/skills/systematic-debugging"
        )

    owner = match.group(1)
    repo = match.group(2)
    branch = match.group(3)
    sub_path = match.group(4).strip("/")

    folder_name = os.path.basename(sub_path)
    clone_url = f"https://github.com/{owner}/{repo}.git"

    return owner, repo, branch, sub_path, folder_name, clone_url


def parse_github_file_url(url: str):
    """
    Phân tích URL tệp trên GitHub.
    Hỗ trợ 2 định dạng:
    1. https://github.com/<owner>/<repo>/blob/<branch>/<file_path>
    2. https://raw.githubusercontent.com/<owner>/<repo>/<branch>/<file_path>
    """
    clean_url = url.strip()

    # Dạng 1: GitHub Web blob URL
    blob_pattern = r"^https?://github\.com/([^/]+)/([^/]+)/blob/([^/]+)/(.*?)$"
    blob_match = re.match(blob_pattern, clean_url)
    if blob_match:
        owner = blob_match.group(1)
        repo = blob_match.group(2)
        branch = blob_match.group(3)
        file_path = blob_match.group(4)
        filename = os.path.basename(file_path)
        raw_url = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{file_path}"
        return filename, raw_url

    # Dạng 2: GitHub Raw URL
    raw_pattern = r"^https?://raw\.githubusercontent\.com/([^/]+)/([^/]+)/([^/]+)/(.*?)$"
    raw_match = re.match(raw_pattern, clean_url)
    if raw_match:
        file_path = raw_match.group(4)
        filename = os.path.basename(file_path)
        return filename, clean_url

    raise ValueError(
        f"URL tệp GitHub không hợp lệ: '{url}'\n"
        "Định dạng chuẩn yêu cầu:\n"
        "  https://github.com/<owner>/<repo>/blob/<branch>/<path_to_file>\n"
        "  hoặc https://raw.githubusercontent.com/<owner>/<repo>/<branch>/<path_to_file>\n"
        "Ví dụ:\n"
        "  https://github.com/obra/superpowers/blob/main/skills/systematic-debugging/SKILL.md"
    )


def download_github_folder(url: str, dest_base_path: str | None, *, pick_gui: bool = False):
    """
    Tải toàn bộ thư mục từ GitHub sử dụng kỹ thuật Git Sparse Checkout,
    sau đó copy vào dest_base_path và dọn sạch thư mục tạm.
    Nếu `dest_base_path` là None, sẽ hỏi người dùng chọn thư mục lưu trên máy.
    """
    try:
        owner, repo, branch, sub_path, folder_name, clone_url = parse_github_folder_url(url)
    except ValueError as e:
        print(f"{Fore.RED}❌ Lỗi định dạng URL:{Style.RESET_ALL} {e}")
        sys.exit(1)

    if dest_base_path is None:
        dest_folder_abs = prompt_destination_folder(
            folder_name or sub_path,
            item_kind="folder",
            use_gui_directly=pick_gui,
        )
    else:
        dest_folder_abs = _normalize_user_path(dest_base_path)

    target_output_dir = os.path.join(dest_folder_abs, folder_name)

    # Kiểm tra trùng lặp tại thư mục đích
    if os.path.exists(target_output_dir):
        print(f"\n{Fore.YELLOW}⚠️ Cảnh báo: Thư mục đích đã tồn tại:{Style.RESET_ALL} {target_output_dir}")
        try:
            ans = input("   Bạn có muốn ghi đè/thay thế thư mục này không? (y/N): ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print("\n>>> Hủy thao tác.")
            sys.exit(0)

        if ans != "y":
            print(">>> Hủy thao tác tải xuống an toàn.")
            sys.exit(0)

    print(f"\n{Fore.CYAN}=== BẮT ĐẦU TẢI THƯ MỤC TỪ GITHUB (DL-FOLDER) ==={Style.RESET_ALL}")
    print(f"  • Repository : {owner}/{repo} (nhánh: {branch})")
    print(f"  • Thư mục    : {sub_path}")
    print(f"  • Đích đến   : {target_output_dir}")
    print(f"\n{Fore.LIGHTBLACK_EX}>>> Đang kết nối và trích xuất dữ liệu qua Git Sparse Checkout...{Style.RESET_ALL}")

    temp_clone_dir = tempfile.mkdtemp(prefix="mod_git_sparse_")

    try:
        # Bước 1: Clone với bộ lọc blob:none (chỉ lấy commit/tree metadata, cực nhanh)
        clone_cmd = [
            "git",
            "clone",
            "--depth", "1",
            "--filter=blob:none",
            "--sparse",
            clone_url,
            temp_clone_dir,
            "--branch", branch,
        ]

        proc_clone = subprocess.run(
            clone_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        if proc_clone.returncode != 0:
            err_msg = proc_clone.stderr.strip()
            print(f"\n{Fore.RED}❌ Lỗi: Không thể kết nối hoặc clone repository từ GitHub.{Style.RESET_ALL}")
            if "could not read Username" in err_msg or "Authentication failed" in err_msg:
                print("Chi tiết: Repository có thể là private hoặc yêu cầu xác thực tài khoản GitHub.")
            elif "Remote branch" in err_msg and "not found" in err_msg:
                print(f"Chi tiết: Không tìm thấy nhánh '{branch}' trong repository.")
            elif "not found" in err_msg.lower():
                print(f"Chi tiết: Không tìm thấy repository '{clone_url}'.")
            else:
                print(f"Chi tiết lỗi từ Git: {err_msg}")
            sys.exit(1)

        # Bước 2: Thiết lập sparse-checkout cho đúng sub_path
        sparse_cmd = ["git", "sparse-checkout", "set", sub_path]
        proc_sparse = subprocess.run(
            sparse_cmd,
            cwd=temp_clone_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        if proc_sparse.returncode != 0:
            print(f"\n{Fore.RED}❌ Lỗi khi thực thi git sparse-checkout:{Style.RESET_ALL} {proc_sparse.stderr.strip()}")
            sys.exit(1)

        source_extracted_dir = os.path.join(temp_clone_dir, sub_path)
        if not os.path.exists(source_extracted_dir):
            print(f"\n{Fore.RED}❌ Lỗi: Thư mục '{sub_path}' không tồn tại trong nhánh '{branch}' của repository.{Style.RESET_ALL}")
            sys.exit(1)

        # Bước 3: Sao chép nguyên vẹn sang đích (giữ nguyên tệp con, không tự tạo .git)
        os.makedirs(dest_folder_abs, exist_ok=True)
        if os.path.exists(target_output_dir):
            shutil.rmtree(target_output_dir)

        shutil.copytree(source_extracted_dir, target_output_dir)

        # Đếm thống kê tệp và thư mục con
        total_files = 0
        total_dirs = 0
        for _, dirs, files in os.walk(target_output_dir):
            total_dirs += len(dirs)
            total_files += len(files)

        print(f"\n{Fore.GREEN}✅ Tải thư mục thành công!{Style.RESET_ALL}")
        print(f"  • Thư mục đã lưu: {Fore.CYAN}{target_output_dir}{Style.RESET_ALL}")
        print(f"  • Tổng số tệp   : {total_files} files (trong {total_dirs} thư mục con)")
        print("  • Đảm bảo       : Giữ nguyên 100% nội dung gốc, không chèn metadata .git.\n")

    except SystemExit:
        raise
    except Exception as e:
        print(f"\n{Fore.RED}❌ Có lỗi xảy ra trong quá trình tải thư mục:{Style.RESET_ALL} {e}")
        sys.exit(1)
    finally:
        # Luôn dọn dẹp thư mục tạm an toàn
        shutil.rmtree(temp_clone_dir, ignore_errors=True)


def download_github_file(
    url: str,
    dest_base_path: str | None,
    *,
    pick_gui: bool = False,
    dest_is_dir: bool = False,
):
    """
    Tải 1 tệp đơn lẻ từ GitHub qua URL raw và lưu vào dest_base_path.
    Nếu `dest_base_path` là None, sẽ hỏi người dùng chọn thư mục lưu trên máy.
    """
    try:
        filename, raw_url = parse_github_file_url(url)
    except ValueError as e:
        print(f"{Fore.RED}❌ Lỗi định dạng URL:{Style.RESET_ALL} {e}")
        sys.exit(1)

    resolved_from_prompt = False
    if dest_base_path is None:
        dest_folder_abs = prompt_destination_folder(
            filename,
            item_kind="file",
            use_gui_directly=pick_gui,
        )
        resolved_from_prompt = True
    else:
        dest_folder_abs = _normalize_user_path(dest_base_path)

    if dest_is_dir or resolved_from_prompt:
        target_file_path = os.path.join(dest_folder_abs, filename)
    elif os.path.isfile(dest_folder_abs) or (
        not os.path.isdir(dest_folder_abs) and os.path.splitext(dest_folder_abs)[1]
    ):
        target_file_path = dest_folder_abs
    else:
        target_file_path = os.path.join(dest_folder_abs, filename)

    # Kiểm tra trùng lặp
    if os.path.exists(target_file_path):
        print(f"\n{Fore.YELLOW}⚠️ Cảnh báo: Tệp đích đã tồn tại:{Style.RESET_ALL} {target_file_path}")
        try:
            ans = input("   Bạn có muốn ghi đè tệp này không? (y/N): ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print("\n>>> Hủy thao tác.")
            sys.exit(0)

        if ans != "y":
            print(">>> Hủy thao tác tải xuống an toàn.")
            sys.exit(0)

    print(f"\n{Fore.CYAN}=== BẮT ĐẦU TẢI TỆP TỪ GITHUB (DL-FILE) ==={Style.RESET_ALL}")
    print(f"  • Tệp cần tải : {filename}")
    print(f"  • Nguồn URL   : {raw_url}")
    print(f"  • Đích lưu    : {target_file_path}")
    print(f"\n{Fore.LIGHTBLACK_EX}>>> Đang kết nối và tải tệp...{Style.RESET_ALL}")

    target_parent = os.path.dirname(target_file_path)
    if target_parent:
        os.makedirs(target_parent, exist_ok=True)

    try:
        # Mở request kèm User-Agent để tránh bị GitHub CDN từ chối
        req = urllib.request.Request(
            raw_url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ModCLI/1.0"}
        )

        with urllib.request.urlopen(req, timeout=30) as response, open(target_file_path, "wb") as out_file:
            shutil.copyfileobj(response, out_file)

        file_size = os.path.getsize(target_file_path)
        print(f"\n{Fore.GREEN}✅ Tải tệp thành công!{Style.RESET_ALL}")
        print(f"  • Vị trí tệp : {Fore.CYAN}{target_file_path}{Style.RESET_ALL}")
        print(f"  • Dung lượng : {file_size:,} bytes\n")

    except urllib.error.HTTPError as e:
        print(f"\n{Fore.RED}❌ Lỗi HTTP {e.code}: Không thể tải tệp từ GitHub.{Style.RESET_ALL}")
        if e.code == 404:
            print("Chi tiết: Không tìm thấy tệp tại đường dẫn chỉ định (HTTP 404 Not Found).")
        elif e.code == 403:
            print("Chi tiết: Truy cập bị từ chối hoặc đạt giới hạn lượt yêu cầu (HTTP 403 Forbidden).")
        else:
            print(f"Chi tiết lỗi: {e.reason}")
        # Dọn dẹp tệp tải dở nếu có
        if os.path.exists(target_file_path) and os.path.getsize(target_file_path) == 0:
            try:
                os.remove(target_file_path)
            except Exception:
                pass
        sys.exit(1)

    except urllib.error.URLError as e:
        print(f"\n{Fore.RED}❌ Lỗi kết nối mạng: Không thể kết nối đến GitHub.{Style.RESET_ALL}")
        print(f"Chi tiết: {e.reason}")
        sys.exit(1)

    except Exception as e:
        print(f"\n{Fore.RED}❌ Có lỗi xảy ra trong quá trình tải tệp:{Style.RESET_ALL} {e}")
        sys.exit(1)


def _parse_download_args(args: list[str], usage_cmd: str) -> tuple[str, str | None, bool]:
    """
    Phân tích danh sách tham số sau action (`dl-folder` / `dl-file`):
      - Hỗ trợ `<url> [dest_path]`
      - Hỗ trợ cờ `-d <path>` / `--dest <path>` / `--dir <path>` (hoặc `--dest=...`)
      - Hỗ trợ cờ `-p` / `--pick` (mở trực tiếp hộp thoại chọn thư mục Windows)
    """
    positionals: list[str] = []
    explicit_dest: str | None = None
    pick_gui = False

    i = 0
    while i < len(args):
        token = args[i]
        if token in ("-p", "--pick"):
            pick_gui = True
        elif token in ("-d", "--dest", "--dir"):
            if i + 1 >= len(args):
                raise ValueError(f"Thiếu đường dẫn sau cờ `{token}`.\nCú pháp: {usage_cmd}")
            explicit_dest = args[i + 1]
            i += 1
        elif token.startswith(("--dest=", "--dir=")):
            explicit_dest = token.split("=", 1)[1]
            if not explicit_dest.strip():
                raise ValueError(f"Đường dẫn sau `{token.split('=', 1)[0]}=` đang bị trống.")
        elif token.startswith("-"):
            raise ValueError(f"Cờ không hợp lệ: `{token}`.\nCú pháp: {usage_cmd}")
        else:
            positionals.append(token)
        i += 1

    if not positionals:
        raise ValueError(f"Thiếu URL GitHub cần tải.\nCú pháp: {usage_cmd}")
    if len(positionals) > 2:
        raise ValueError(f"Quá nhiều tham số vị trí: {' '.join(positionals[2:])}.\nCú pháp: {usage_cmd}")

    url = positionals[0]
    if explicit_dest is not None and len(positionals) > 1:
        raise ValueError("Không truyền đồng thời cả `[dest_download_path]` lẫn cờ `--dest`.")

    dest_path = explicit_dest if explicit_dest is not None else (positionals[1] if len(positionals) > 1 else None)
    if pick_gui and dest_path is not None:
        raise ValueError("Không truyền đồng thời đường dẫn đích lẫn cờ `-p`/`--pick`.")
    return url, dest_path, pick_gui


def main():
    if len(sys.argv) < 2:
        print(f"{Fore.RED}❌ Lỗi: Thiếu lệnh tải (dl-folder hoặc dl-file).{Style.RESET_ALL}")
        sys.exit(1)

    action = sys.argv[1].lower()
    args = sys.argv[2:]

    if action in ("dl-folder", "dld-folder", "download-folder"):
        usage = "mod git dl-folder <git_folder_url> [dest_download_path] [-d|--dest <path>] [-p|--pick]"
        if not args:
            print(f"{Fore.RED}❌ Lỗi: Thiếu URL thư mục GitHub cần tải.{Style.RESET_ALL}")
            print(f"Cú pháp: {usage}")
            print("Ví dụ:")
            print('  mod git dl-folder "https://github.com/obra/superpowers/tree/main/skills/systematic-debugging"')
            print('  mod git dl-folder "https://github.com/obra/superpowers/tree/main/skills/systematic-debugging" "D:/Downloads"')
            sys.exit(1)

        try:
            url, dest_path, pick_gui = _parse_download_args(args, usage)
        except ValueError as exc:
            print(f"{Fore.RED}❌ Lỗi tham số:{Style.RESET_ALL} {exc}")
            sys.exit(1)

        download_github_folder(url, dest_path, pick_gui=pick_gui)

    elif action in ("dl-file", "dld-file", "download-file"):
        usage = "mod git dl-file <git_file_url> [dest_download_path] [-d|--dest <path>] [-p|--pick]"
        if not args:
            print(f"{Fore.RED}❌ Lỗi: Thiếu URL tệp GitHub cần tải.{Style.RESET_ALL}")
            print(f"Cú pháp: {usage}")
            print("Ví dụ:")
            print('  mod git dl-file "https://github.com/obra/superpowers/blob/main/skills/systematic-debugging/SKILL.md"')
            print('  mod git dl-file "https://github.com/obra/superpowers/blob/main/skills/systematic-debugging/SKILL.md" "D:/Downloads"')
            sys.exit(1)

        try:
            url, dest_path, pick_gui = _parse_download_args(args, usage)
        except ValueError as exc:
            print(f"{Fore.RED}❌ Lỗi tham số:{Style.RESET_ALL} {exc}")
            sys.exit(1)

        download_github_file(url, dest_path, pick_gui=pick_gui)

    else:
        print(f"{Fore.RED}❌ Lỗi: Lệnh không hợp lệ '{action}'. Chỉ hỗ trợ 'dl-folder' hoặc 'dl-file'.{Style.RESET_ALL}")
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n>>> Tiến trình đã bị hủy bởi người dùng (KeyboardInterrupt).")
        sys.exit(0)
