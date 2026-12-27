"""
inspect_cmd.py - Tiện ích kiểm tra & sắp xếp dung lượng thư mục Google Drive qua rclone:
  - `mod gdrive list|ls [path] [-d|--deep] [--file] [--sort-size [--asc|--desc]] [--remote <name>] [--fast-list]`
  - `mod gdrive fd-size <folder_path> [--remote <name>] [--fast-list]`

Tối ưu hiệu năng:
- Chỉ gọi 1 lệnh `rclone lsjson <remote:path> -R --no-modtime --no-mimetype` (thay vì gọi `rclone size` từng subfolder).
- Tách riêng các tệp Google Docs/Sheets/Slides (`Size < 0` / sizeless), không cộng `-1` vào tổng dung lượng.
- Giữ cả thư mục con rỗng (`0 B`) trong bảng tổng hợp.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import json
from pathlib import Path
import subprocess
import sys
from typing import Any

SRC_DIR = Path(__file__).resolve().parents[2]
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from features.sync_to_gdrive.backup_data import (  # noqa: E402
    CYAN_BOLD,
    EXIT_CANCELLED,
    EXIT_ERROR,
    EXIT_OK,
    GRAY,
    GREEN,
    RED,
    RED_BOLD,
    RESET,
    WHITE,
    YELLOW,
    format_bytes,
    format_remote_spec,
    get_remote_about,
    list_all_remote_names,
    resolve_rclone_exe,
)
from utils.errors import ModCLIError  # noqa: E402

DEFAULT_LSJSON_TIMEOUT_SEC = 300


@dataclass
class FolderBucket:
    name: str
    size_bytes: int = 0
    file_count: int = 0
    sizeless_count: int = 0


@dataclass
class FileEntry:
    path: str
    name: str
    size_bytes: int  # < 0 nếu là Google Docs/Sheets/Slides native (sizeless)


@dataclass
class FolderSizeSummary:
    total_bytes: int = 0
    total_files: int = 0
    total_dirs: int = 0
    direct_dirs: int = 0
    direct_files: int = 0
    direct_bytes: int = 0
    direct_sizeless: int = 0
    sizeless_files: int = 0
    subfolders: list[FolderBucket] = field(default_factory=list)
    files: list[FileEntry] = field(default_factory=list)


def normalize_target_path(raw: str | None) -> str:
    """Chuẩn hóa path trên remote (chấp nhận '', '.', '/', '\\')."""
    text = (raw or "").strip()
    if text in ('""', "''", ".", "/", "\\"):
        return ""
    return text.replace("\\", "/").strip("/")


def resolve_remote_and_path(
    rclone_exe: str,
    raw_target: str | None,
    *,
    remote_override: str | None,
    load_default_remote,
    setup_fallback,
) -> tuple[str, str]:
    """
    Phân giải `(remote_with_colon, normalized_subpath)`:
    1. Nếu `remote_override` (`--remote`) được truyền: dùng remote đó (ưu tiên kiểm tra chính xác).
    2. Nếu `raw_target` có dạng `<remote>:<path>` (trừ ổ đĩa Windows `C:\\`): tách remote trực tiếp.
    3. Ngược lại: dùng `remote_name` mặc định trong `gdrive_configs.json` (hoặc gọi `setup_fallback`).
    """
    text = (raw_target or "").strip()
    if text in ('""', "''"):
        text = ""

    parsed_remote: str | None = None
    subpath_raw = text

    if text and ":" in text:
        head, tail = text.split(":", 1)
        head_clean = head.strip()
        is_win_drive = len(head_clean) == 1 and head_clean.isalpha() and tail.startswith(("/", "\\"))
        if head_clean and not is_win_drive and not any(ch.isspace() for ch in head_clean):
            parsed_remote = f"{head_clean}:"
            subpath_raw = tail

    if remote_override and remote_override.strip():
        ov = remote_override.strip()
        chosen_remote = ov if ov.endswith(":") else f"{ov}:"
        if parsed_remote and parsed_remote.lower() != chosen_remote.lower():
            raise ModCLIError(
                title="Xung đột tên remote",
                reason=f"Bạn đã truyền cả `--remote {chosen_remote}` lẫn remote `{parsed_remote}` trong đường dẫn.",
                suggestion="Chỉ chỉ định remote ở một nơi (hoặc `--remote <tên>`, hoặc `<tên>:<path>`).",
            )
    elif parsed_remote:
        chosen_remote = parsed_remote
    else:
        chosen_remote = (load_default_remote() or "").strip()
        if chosen_remote and not chosen_remote.endswith(":"):
            chosen_remote += ":"

    if chosen_remote:
        known = list_all_remote_names(rclone_exe)
        if chosen_remote not in known:
            if remote_override or parsed_remote:
                available = ", ".join(sorted(known.keys())) or "(chưa có remote nào)"
                raise ModCLIError(
                    title=f"Không tìm thấy remote '{chosen_remote}'",
                    reason=f"Remote `{chosen_remote}` chưa tồn tại trong cấu hình rclone.",
                    suggestion=f"Các remote hiện có: {available}. Xem chi tiết bằng `mod gdrive setup --status`.",
                )
            chosen_remote = setup_fallback()
    else:
        chosen_remote = setup_fallback()

    if not chosen_remote.endswith(":"):
        chosen_remote += ":"

    return chosen_remote, normalize_target_path(subpath_raw)


def _format_rclone_error_message(remote_with_colon: str, target_spec: str, err_txt: str) -> tuple[str, str]:
    """Trả về `(reason, suggestion)` tiếng Việt dễ hiểu cho các lỗi rclone phổ biến."""
    clean_remote = remote_with_colon.rstrip(":")
    low = (err_txt or "").lower()
    if "empty token found" in low:
        return (
            f"Remote `{remote_with_colon}` chưa được đăng nhập/xác thực OAuth (chưa có token).",
            f"Chạy: `mod gdrive setup --reconnect {clean_remote}` để xác thực lại.",
        )
    if "invalid_grant" in low or "token expired" in low or "token has been expired" in low:
        return (
            f"Token OAuth của `{remote_with_colon}` đã hết hạn (chế độ Testing hết hạn sau 7 ngày).",
            f"Chạy: `mod gdrive setup --reconnect {clean_remote}` để gia hạn.",
        )
    if "directory not found" in low or "object not found" in low or "not found" in low:
        return (
            f"Không tìm thấy thư mục `{target_spec}` trên Google Drive.",
            f"Kiểm tra lại đường dẫn bằng `mod gdrive ls --remote {clean_remote}`.",
        )
    first_line = (err_txt or "").strip().splitlines()[0] if (err_txt or "").strip() else "Lỗi rclone không xác định."
    return (first_line, "Kiểm tra kết nối mạng, quyền truy cập và cấu hình remote (`mod gdrive setup --status`).")


def _terminate_proc_quietly(proc: subprocess.Popen, timeout_sec: float = 2.0) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=timeout_sec)
        return
    except Exception:
        pass
    try:
        proc.kill()
        proc.wait(timeout=timeout_sec)
    except Exception:
        pass


def run_lsjson_recursive(
    rclone_exe: str,
    remote_with_colon: str,
    subpath: str,
    *,
    fast_list: bool = False,
    timeout_sec: int = DEFAULT_LSJSON_TIMEOUT_SEC,
) -> list[dict[str, Any]]:
    """Chạy 1 lệnh `rclone lsjson -R --no-modtime --no-mimetype` và trả về list các item JSON."""
    target_spec = format_remote_spec(remote_with_colon, subpath)
    cmd = [
        rclone_exe,
        "lsjson",
        target_spec,
        "-R",
        "--no-modtime",
        "--no-mimetype",
    ]
    if fast_list:
        cmd.append("--fast-list")

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
    )
    try:
        stdout_data, stderr_data = proc.communicate(timeout=timeout_sec)
    except subprocess.TimeoutExpired as exc:
        _terminate_proc_quietly(proc)
        raise ModCLIError(
            title="Quá thời gian chờ khi quét thư mục",
            reason=f"Lệnh quét `{target_spec}` đã vượt quá {timeout_sec}s.",
            suggestion=(
                "Thử thêm cờ `--fast-list` để giảm số lượng API request, "
                "hoặc kiểm tra remote đã gắn `client_id` riêng bằng `mod gdrive setup --status`."
            ),
        ) from exc
    except KeyboardInterrupt:
        _terminate_proc_quietly(proc)
        raise

    if proc.returncode != 0:
        reason, suggestion = _format_rclone_error_message(remote_with_colon, target_spec, stderr_data or stdout_data)
        raise ModCLIError(
            title=f"Không thể quét `{target_spec}`",
            reason=reason,
            suggestion=suggestion,
        )

    raw_out = (stdout_data or "").strip()
    if not raw_out:
        return []
    try:
        parsed = json.loads(raw_out)
    except json.JSONDecodeError as exc:
        raise ModCLIError(
            title="Lỗi đọc dữ liệu JSON từ rclone",
            reason=f"Không phân tích được output `rclone lsjson` cho `{target_spec}`.",
            suggestion="Kiểm tra phiên bản rclone (`rclone version`) hoặc thử chạy lại.",
            details=str(exc),
        ) from exc
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, dict)]


def aggregate_entries(items: list[dict[str, Any]]) -> FolderSizeSummary:
    """Tổng hợp dung lượng, số file/thư mục trực tiếp và đệ quy trong 1 lượt duyệt."""
    summary = FolderSizeSummary()
    buckets: dict[str, FolderBucket] = {}

    for item in items:
        raw_path = str(item.get("Path") or "").replace("\\", "/").strip("/")
        if not raw_path:
            continue
        is_dir = bool(item.get("IsDir", False))
        parts = raw_path.split("/", 1)
        top_name = parts[0]

        if is_dir:
            summary.total_dirs += 1
            if len(parts) == 1:
                summary.direct_dirs += 1
                buckets.setdefault(top_name, FolderBucket(name=top_name))
            continue

        raw_size = item.get("Size")
        size_val = int(raw_size) if isinstance(raw_size, (int, float)) else -1
        is_sizeless = size_val < 0
        counted_bytes = 0 if is_sizeless else size_val

        summary.total_files += 1
        summary.total_bytes += counted_bytes
        if is_sizeless:
            summary.sizeless_files += 1

        file_name = str(item.get("Name") or raw_path.rsplit("/", 1)[-1])
        summary.files.append(FileEntry(path=raw_path, name=file_name, size_bytes=size_val))

        if len(parts) == 1:
            summary.direct_files += 1
            summary.direct_bytes += counted_bytes
            if is_sizeless:
                summary.direct_sizeless += 1
        else:
            bucket = buckets.get(top_name)
            if bucket is None:
                bucket = FolderBucket(name=top_name)
                buckets[top_name] = bucket
            bucket.file_count += 1
            bucket.size_bytes += counted_bytes
            if is_sizeless:
                bucket.sizeless_count += 1

    summary.subfolders = list(buckets.values())
    return summary


def _sort_buckets(buckets: list[FolderBucket], *, ascending: bool) -> list[FolderBucket]:
    if ascending:
        return sorted(buckets, key=lambda b: (b.size_bytes, b.name.lower()))
    return sorted(buckets, key=lambda b: (-b.size_bytes, b.name.lower()))


def _sort_files(files: list[FileEntry], *, ascending: bool) -> list[FileEntry]:
    if ascending:
        return sorted(files, key=lambda f: (max(0, f.size_bytes), f.path.lower()))
    return sorted(files, key=lambda f: (-max(0, f.size_bytes), f.path.lower()))


def _format_file_size_cell(size_bytes: int) -> str:
    if size_bytes < 0:
        return "native"
    return format_bytes(size_bytes)


def _print_size_table_header(title: str, subtitle: str) -> None:
    print(f"\n{CYAN_BOLD}{title}{RESET}")
    if subtitle:
        print(f"{GRAY}{subtitle}{RESET}")
    print(f"{GRAY}{'─' * 78}{RESET}")


def render_sorted_subfolders(
    target_spec: str,
    summary: FolderSizeSummary,
    *,
    ascending: bool,
) -> None:
    order_label = "tăng dần (ASC)" if ascending else "giảm dần (DESC)"
    _print_size_table_header(
        f"📁 THƯ MỤC TRONG: {target_spec}",
        f"Sắp xếp theo dung lượng: {order_label}",
    )

    ordered = _sort_buckets(summary.subfolders, ascending=ascending)
    if not ordered and summary.direct_files == 0:
        print(f"  {YELLOW}(Thư mục trống — không có thư mục con hay tệp nào){RESET}")
        print(f"{GRAY}{'─' * 78}{RESET}\n")
        return

    print(f"  {GRAY}{'DUNG LƯỢNG':>13}  {'SỐ TỆP':>8}  TÊN THƯ MỤC{RESET}")
    print(f"  {GRAY}{'─' * 13}  {'─' * 8}  {'─' * 48}{RESET}")
    for b in ordered:
        note = f" {GRAY}(+{b.sizeless_count} native){RESET}" if b.sizeless_count else ""
        size_col = format_bytes(b.size_bytes)
        print(f"  {GREEN}{size_col:>13}{RESET}  {WHITE}{b.file_count:>8,}{RESET}  {WHITE}{b.name}{RESET}{note}")

    if summary.direct_files > 0:
        d_note = f" {GRAY}(+{summary.direct_sizeless} native){RESET}" if summary.direct_sizeless else ""
        print(
            f"  {CYAN_BOLD}{format_bytes(summary.direct_bytes):>13}{RESET}  "
            f"{WHITE}{summary.direct_files:>8,}{RESET}  "
            f"{GRAY}(tệp trực tiếp tại thư mục hiện tại){RESET}{d_note}"
        )

    print(f"{GRAY}{'─' * 78}{RESET}")
    sizeless_tail = f" · {summary.sizeless_files} tệp native/sizeless" if summary.sizeless_files else ""
    print(
        f"  {CYAN_BOLD}Tổng cộng:{RESET} {WHITE}{format_bytes(summary.total_bytes)}{RESET} "
        f"({summary.total_bytes:,} bytes) · {summary.total_files:,} tệp · {len(ordered):,} thư mục con trực tiếp{sizeless_tail}"
    )
    print()


def render_sorted_files(
    target_spec: str,
    summary: FolderSizeSummary,
    *,
    is_deep: bool,
    ascending: bool,
) -> None:
    order_label = "tăng dần (ASC)" if ascending else "giảm dần (DESC)"
    scope_label = "đệ quy (deep)" if is_deep else "trực tiếp"
    candidates = summary.files if is_deep else [f for f in summary.files if "/" not in f.path]

    _print_size_table_header(
        f"📄 TỆP TIN TRONG: {target_spec}",
        f"Phạm vi: {scope_label} · Sắp xếp theo dung lượng: {order_label}",
    )
    if not candidates:
        print(f"  {YELLOW}(Không có tệp tin nào){RESET}")
        print(f"{GRAY}{'─' * 78}{RESET}\n")
        return

    ordered = _sort_files(candidates, ascending=ascending)
    print(f"  {GRAY}{'DUNG LƯỢNG':>13}  TÊN TỆP{RESET}")
    print(f"  {GRAY}{'─' * 13}  {'─' * 58}{RESET}")
    total_b = 0
    sizeless = 0
    for f in ordered:
        if f.size_bytes < 0:
            sizeless += 1
            size_txt = f"{YELLOW}{'native':>13}{RESET}"
        else:
            total_b += f.size_bytes
            size_txt = f"{GREEN}{format_bytes(f.size_bytes):>13}{RESET}"
        label = f.path if is_deep else f.name
        print(f"  {size_txt}  {WHITE}{label}{RESET}")

    print(f"{GRAY}{'─' * 78}{RESET}")
    sizeless_tail = f" · {sizeless} tệp native/sizeless" if sizeless else ""
    print(f"  {CYAN_BOLD}Tổng cộng:{RESET} {WHITE}{format_bytes(total_b)}{RESET} ({total_b:,} bytes) · {len(ordered):,} tệp{sizeless_tail}\n")


def render_folder_size_detail(
    target_spec: str,
    summary: FolderSizeSummary,
    *,
    about_info: dict[str, int | None] | None = None,
    top_n: int = 5,
) -> None:
    """In báo cáo dung lượng chi tiết gồm tổng quan, % quota, Top 5 subfolder & Top 5 file lớn nhất."""
    print(f"\n{CYAN_BOLD}📊 CHI TIẾT DUNG LƯỢNG THƯ MỤC: {target_spec}{RESET}")
    print(f"{GRAY}{'─' * 78}{RESET}")

    print(f"{CYAN_BOLD}▸ Tổng quan{RESET}")
    print(f"  {GRAY}•{RESET} Đường dẫn       : {WHITE}{target_spec}{RESET}")
    print(f"  {GRAY}•{RESET} Tổng dung lượng : {GREEN}{format_bytes(summary.total_bytes)}{RESET} {GRAY}({summary.total_bytes:,} bytes){RESET}")
    if about_info and about_info.get("total"):
        acc_total = int(about_info["total"] or 0)
        if acc_total > 0:
            pct = (summary.total_bytes / acc_total) * 100.0
            print(f"  {GRAY}•{RESET} Tỷ trọng quota  : {WHITE}{pct:.2f}%{RESET} {GRAY}(trên tổng {format_bytes(acc_total)} của tài khoản){RESET}")
    print(f"  {GRAY}•{RESET} Tổng số tệp     : {WHITE}{summary.total_files:,}{RESET} {GRAY}(trực tiếp: {summary.direct_files:,} tệp · {format_bytes(summary.direct_bytes)}){RESET}")
    print(f"  {GRAY}•{RESET} Tổng thư mục con: {WHITE}{summary.total_dirs:,}{RESET} {GRAY}(trực tiếp: {summary.direct_dirs:,}){RESET}")
    if summary.sizeless_files > 0:
        print(
            f"  {GRAY}•{RESET} Tệp native/Docs : {YELLOW}{summary.sizeless_files:,}{RESET} "
            f"{GRAY}(Google Docs/Sheets/Slides không có kích thước byte chuẩn){RESET}"
        )

    top_dirs = _sort_buckets(summary.subfolders, ascending=False)[:top_n]
    print(f"\n{CYAN_BOLD}▸ Top {min(top_n, max(1, len(top_dirs)))} thư mục con lớn nhất{RESET}")
    if not top_dirs:
        print(f"  {GRAY}(Không có thư mục con trực tiếp){RESET}")
    else:
        for idx, b in enumerate(top_dirs, 1):
            pct_str = f" ({(b.size_bytes / summary.total_bytes * 100.0):.1f}%)" if summary.total_bytes > 0 else ""
            note = f" {GRAY}[+{b.sizeless_count} native]{RESET}" if b.sizeless_count else ""
            print(
                f"  [{idx}] {GREEN}{format_bytes(b.size_bytes):>11}{RESET}{GRAY}{pct_str:<8}{RESET} "
                f"{WHITE}{b.name}{RESET} {GRAY}({b.file_count:,} tệp){RESET}{note}"
            )

    sized_files = [f for f in summary.files if f.size_bytes >= 0]
    top_files = _sort_files(sized_files, ascending=False)[:top_n]
    print(f"\n{CYAN_BOLD}▸ Top {min(top_n, max(1, len(top_files)))} tệp lớn nhất{RESET}")
    if not top_files:
        print(f"  {GRAY}(Không có tệp nhị phân nào có kích thước byte chuẩn){RESET}")
    else:
        for idx, f in enumerate(top_files, 1):
            pct_str = f" ({(f.size_bytes / summary.total_bytes * 100.0):.1f}%)" if summary.total_bytes > 0 else ""
            print(
                f"  [{idx}] {GREEN}{_format_file_size_cell(f.size_bytes):>11}{RESET}{GRAY}{pct_str:<8}{RESET} "
                f"{WHITE}{f.path}{RESET}"
            )

    print(f"{GRAY}{'─' * 78}{RESET}\n")


def parse_list_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="mod gdrive list",
        description="Liệt kê thư mục hoặc tệp tin trên Google Drive remote (mặc định sắp xếp alphabet ASC).",
    )
    parser.add_argument(
        "target_path",
        nargs="?",
        default="",
        help="Đường dẫn thư mục trên remote (hoặc `<remote>:<path>`). Để trống để liệt kê root.",
    )
    parser.add_argument(
        "-d",
        "--deep",
        action="store_true",
        help="Liệt kê đệ quy toàn bộ thư mục/tệp con bên trong.",
    )
    parser.add_argument(
        "--file",
        action="store_true",
        help="Liệt kê tệp tin thay vì thư mục.",
    )
    parser.add_argument(
        "--sort-size",
        action="store_true",
        help="Sắp xếp thư mục con (hoặc tệp khi kèm `--file`) theo dung lượng (mặc định lớn → nhỏ).",
    )
    order_group = parser.add_mutually_exclusive_group()
    order_group.add_argument(
        "--desc",
        action="store_true",
        help="Sắp xếp giảm dần (lớn → nhỏ) khi dùng kèm `--sort-size`.",
    )
    order_group.add_argument(
        "--asc",
        action="store_true",
        help="Sắp xếp tăng dần (nhỏ → lớn) khi dùng kèm `--sort-size`.",
    )
    parser.add_argument(
        "--remote",
        default=None,
        help="Chỉ định remote khác thay cho remote mặc định (`sync`/`list`/`dl`).",
    )
    parser.add_argument(
        "--fast-list",
        action="store_true",
        help="Bật `--fast-list` khi quét dung lượng thư mục lớn (giảm API request, tốn thêm RAM).",
    )
    return parser.parse_args(argv)


def parse_fd_size_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="mod gdrive fd-size",
        description="In thông tin chi tiết về kích thước của 1 thư mục trên Google Drive remote.",
    )
    parser.add_argument(
        "target_path",
        nargs="?",
        default="",
        help="Đường dẫn thư mục trên remote (vd: `ae-b6`, `remote:ae-b6`, hoặc `.` cho root).",
    )
    parser.add_argument(
        "--remote",
        default=None,
        help="Chỉ định remote khác thay cho remote mặc định (`sync`/`list`/`dl`).",
    )
    parser.add_argument(
        "--fast-list",
        action="store_true",
        help="Bật `--fast-list` khi quét thư mục lớn (giảm API request, tốn thêm RAM).",
    )
    return parser.parse_args(argv)


def handle_list_sorted_by_size(
    argv: list[str],
    *,
    load_default_remote,
    setup_fallback,
) -> int:
    try:
        args = parse_list_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else EXIT_ERROR

    if (args.asc or args.desc) and not args.sort_size:
        print(f"{RED}❌ Lỗi: Cờ `--asc` / `--desc` chỉ dùng chung với `--sort-size`.{RESET}")
        print(f"{YELLOW}💡 Ví dụ: `mod gdrive ls --sort-size --asc` hoặc `mod gdrive list --sort-size --desc`{RESET}")
        return EXIT_ERROR

    if args.deep and not args.file:
        print(f"{RED}❌ Lỗi: `--sort-size` cho thư mục chỉ hỗ trợ cấp trực tiếp (không kết hợp với `-d`/`--deep`).{RESET}")
        print(f"{YELLOW}💡 Hãy dùng `mod gdrive fd-size <path>` để xem chi tiết thư mục lớn, hoặc thêm `--file` để sort tệp đệ quy.{RESET}")
        return EXIT_ERROR

    rclone_exe = resolve_rclone_exe()
    remote_name, subpath = resolve_remote_and_path(
        rclone_exe,
        args.target_path,
        remote_override=args.remote,
        load_default_remote=load_default_remote,
        setup_fallback=setup_fallback,
    )
    target_spec = format_remote_spec(remote_name, subpath)
    ascending = bool(args.asc)

    print(f"{GRAY}⏳ Đang quét dung lượng `{target_spec}`... (nhấn Ctrl+C để hủy){RESET}", flush=True)
    try:
        items = run_lsjson_recursive(rclone_exe, remote_name, subpath, fast_list=args.fast_list)
    except KeyboardInterrupt:
        print(f"\n{YELLOW}>>> Đã hủy quét dung lượng.{RESET}")
        return EXIT_CANCELLED

    summary = aggregate_entries(items)
    if args.file:
        render_sorted_files(target_spec, summary, is_deep=args.deep, ascending=ascending)
    else:
        render_sorted_subfolders(target_spec, summary, ascending=ascending)
    return EXIT_OK


def handle_fd_size(
    argv: list[str],
    *,
    load_default_remote,
    setup_fallback,
) -> int:
    try:
        args = parse_fd_size_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else EXIT_ERROR

    rclone_exe = resolve_rclone_exe()
    remote_name, subpath = resolve_remote_and_path(
        rclone_exe,
        args.target_path,
        remote_override=args.remote,
        load_default_remote=load_default_remote,
        setup_fallback=setup_fallback,
    )
    target_spec = format_remote_spec(remote_name, subpath)

    print(f"{GRAY}⏳ Đang tính toán dung lượng chi tiết `{target_spec}`... (nhấn Ctrl+C để hủy){RESET}", flush=True)
    try:
        items = run_lsjson_recursive(rclone_exe, remote_name, subpath, fast_list=args.fast_list)
    except KeyboardInterrupt:
        print(f"\n{YELLOW}>>> Đã hủy kiểm tra dung lượng.{RESET}")
        return EXIT_CANCELLED

    summary = aggregate_entries(items)
    about_info = get_remote_about(rclone_exe, remote_name)
    render_folder_size_detail(target_spec, summary, about_info=about_info, top_n=5)
    return EXIT_OK
