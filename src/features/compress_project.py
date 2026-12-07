import os
import sys
import json
import fnmatch
import glob
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Callable

if sys.platform.startswith("win"):
    import msvcrt
else:
    msvcrt = None  # type: ignore[assignment]

# Bật ANSI escape trên Windows console
if sys.platform.startswith("win"):
    os.system("")

# Cấu hình UTF-8 cho console
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from configs.build_profile import is_packaged_mode
from configs.paths import PROJECT_ROOT
from utils.errors import InvalidActionError, MissingActionError, handle_cli_error

CHUNK_SIZE = 1024 * 1024  # 1 MB mỗi lần đọc/ghi để phản hồi hủy tức thì


class CompressCancelledError(Exception):
    """Ném ra khi người dùng chủ động hủy quá trình nén ('q', 'Esc' hoặc 'Ctrl+C')."""

    def __init__(self, trigger: str = "người dùng"):
        super().__init__(f"Quá trình nén đã bị hủy bởi {trigger}.")
        self.trigger = trigger


def poll_cancel_key() -> str | None:
    """Kiểm tra phím nhấn không chặn trên Windows console ('q', 'Esc', Ctrl+C)."""
    if msvcrt is None or sys.stdin is None:
        return None
    try:
        if not sys.stdin.isatty():
            return None
        while msvcrt.kbhit():
            ch = msvcrt.getch()
            if ch in (b"\x00", b"\xe0"):
                # Phím mở rộng gồm 2 byte: đọc bỏ byte thứ 2 để không kẹt buffer
                if msvcrt.kbhit():
                    msvcrt.getch()
                continue
            if ch in (b"q", b"Q"):
                return "phím 'q'"
            if ch == b"\x1b":
                return "phím 'Esc'"
            if ch == b"\x03":
                return "tổ hợp 'Ctrl+C'"
    except Exception:
        return None
    return None


def check_cancellation() -> None:
    """Kiểm tra yêu cầu hủy và ném CompressCancelledError ngay lập tức nếu có."""
    trigger = poll_cancel_key()
    if trigger:
        raise CompressCancelledError(trigger)


def format_short_path(rel_path: str, max_len: int = 28) -> str:
    """Rút gọn đường dẫn hiển thị trên dòng tiến độ."""
    if len(rel_path) <= max_len:
        return rel_path
    return "..." + rel_path[-(max_len - 3):]


def format_eta(seconds: float) -> str:
    """Định dạng thời gian ước tính còn lại (ETA)."""
    sec = max(0, int(round(seconds)))
    if sec < 60:
        return f"~{sec}s"
    minutes, rem_sec = divmod(sec, 60)
    if minutes < 60:
        return f"~{minutes}m{rem_sec:02d}s"
    hours, rem_min = divmod(minutes, 60)
    return f"~{hours}h{rem_min:02d}m"


class ProgressPrinter:
    """Hiển thị tiến độ quét và nén (thanh %, dung lượng, ETA) gọn trên 1 dòng terminal."""

    BAR_WIDTH = 16

    def __init__(self):
        self.is_tty = bool(sys.stdout and sys.stdout.isatty())
        self._last_render = 0.0
        self._last_len = 0
        self.total_files = 0
        self.total_bytes = 0
        self._compress_start = 0.0

    def _write_line(self, line: str) -> None:
        padding = " " * max(0, self._last_len - len(line))
        self._last_len = len(line)
        sys.stdout.write(f"\r{line}{padding}")
        sys.stdout.flush()

    def update_scan(self, scanned_files: int, scanned_bytes: int, force: bool = False) -> None:
        if not self.is_tty:
            return
        now = time.monotonic()
        if not force and (now - self._last_render) < 0.1:
            return
        self._last_render = now
        self._write_line(f"🔍 Đang quét danh sách file... [{scanned_files} files | {format_size(scanned_bytes)}]")

    def start_compress(self, total_files: int, total_bytes: int) -> None:
        self.total_files = total_files
        self.total_bytes = total_bytes
        self._compress_start = time.monotonic()
        self._last_render = 0.0

    def compute_ratio(self, file_count: int, processed_bytes: int) -> float:
        if self.total_bytes > 0:
            return min(1.0, max(0.0, processed_bytes / self.total_bytes))
        if self.total_files > 0:
            return min(1.0, max(0.0, file_count / self.total_files))
        return 1.0

    def update(self, file_count: int, processed_bytes: int, rel_path: str, force: bool = False) -> None:
        if not self.is_tty:
            return
        now = time.monotonic()
        if not force and (now - self._last_render) < 0.1:
            return
        self._last_render = now

        ratio = self.compute_ratio(file_count, processed_bytes)
        pct = ratio * 100.0
        filled = int(round(ratio * self.BAR_WIDTH))
        bar = "█" * filled + "░" * (self.BAR_WIDTH - filled)

        elapsed = now - self._compress_start
        eta_part = ""
        if elapsed >= 0.5 and ratio >= 0.005 and ratio < 1.0:
            eta_sec = (elapsed / ratio) - elapsed
            eta_part = f" │ ETA {format_eta(eta_sec)}"

        line = (
            f"⏳ [{bar}] {pct:5.1f}% │ "
            f"{file_count}/{self.total_files} │ "
            f"{format_size(processed_bytes)}/{format_size(self.total_bytes)}"
            f"{eta_part} │ {format_short_path(rel_path)}"
        )
        self._write_line(line)

    def clear(self) -> None:
        if not self.is_tty or self._last_len == 0:
            return
        sys.stdout.write("\r" + (" " * self._last_len) + "\r")
        sys.stdout.flush()
        self._last_len = 0


def write_file_chunked(
    zipf: zipfile.ZipFile,
    full_file_path: str,
    arcname: str,
    on_chunk: Callable[[int], None] | None = None,
) -> int:
    """
    Ghi một file vào archive theo từng chunk 1 MB để kiểm tra phím hủy ngay cả với file dung lượng lớn.
    Trả về số byte đã đọc từ file nguồn.
    """
    check_cancellation()
    zinfo = zipfile.ZipInfo.from_file(full_file_path, arcname=arcname)
    zinfo.compress_type = zipf.compression
    use_zip64 = zinfo.file_size >= zipfile.ZIP64_LIMIT

    bytes_written = 0
    with open(full_file_path, "rb") as src, zipf.open(zinfo, "w", force_zip64=use_zip64) as dst:
        while True:
            check_cancellation()
            chunk = src.read(CHUNK_SIZE)
            if not chunk:
                break
            dst.write(chunk)
            bytes_written += len(chunk)
            if on_chunk:
                on_chunk(bytes_written)

    return bytes_written


def load_ignore_patterns(ignore_file_path: str) -> list[str]:
    """
    Đọc và phân tích các pattern từ file .compressignore.
    """
    patterns = []
    if not os.path.exists(ignore_file_path):
        return patterns

    with open(ignore_file_path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            clean_pattern = line.replace("\\", "/")
            patterns.append(clean_pattern)
    return patterns


def is_ignored_by_patterns(rel_path: str, is_dir: bool, patterns: list[str]) -> bool:
    """
    Kiểm tra xem một đường dẫn tương đối có khớp với bất kỳ rule nào trong .compressignore hay không.
    """
    rel_path_norm = rel_path.replace("\\", "/")
    path_parts = rel_path_norm.split("/")

    for pattern in patterns:
        pat = pattern.rstrip("/")
        if pattern.endswith("/"):
            if any(fnmatch.fnmatch(part, pat) for part in path_parts if is_dir or part != path_parts[-1]):
                return True
            if fnmatch.fnmatch(rel_path_norm, pat) or fnmatch.fnmatch(rel_path_norm, f"{pat}/*"):
                return True
        else:
            if fnmatch.fnmatch(rel_path_norm, pat) or fnmatch.fnmatch(os.path.basename(rel_path_norm), pat):
                return True
            if any(fnmatch.fnmatch(part, pat) for part in path_parts):
                return True

    return False


def load_json_config(config_path: str) -> tuple[list[str], list[str]]:
    """
    Đọc file JSON config để lấy include-items và exclude-items.
    """
    include_items = []
    exclude_items = []

    if not os.path.exists(config_path):
        return include_items, exclude_items

    try:
        with open(config_path, "r", encoding="utf-8", errors="replace") as f:
            data = json.load(f)
            
        raw_includes = data.get("include-items") or data.get("include_items") or []
        raw_excludes = data.get("exclude-items") or data.get("exclude_items") or []

        include_items = [str(x).strip().replace("\\", "/") for x in raw_includes if str(x).strip()]
        exclude_items = [str(x).strip().replace("\\", "/") for x in raw_excludes if str(x).strip()]
    except Exception as e:
        print(f"⚠️ Cảnh báo: Lỗi khi đọc file cấu hình JSON `{config_path}`: {e}")

    return include_items, exclude_items


def match_item_rule(rel_path: str, is_dir: bool, item: str) -> bool:
    """
    Kiểm tra xem rel_path có khớp với một item quy tắc trong include/exclude hay không.
    """
    item_clean = item.rstrip("/")
    rel_norm = rel_path.replace("\\", "/").rstrip("/")
    parts = rel_norm.split("/")

    # 1. Khớp chính xác hoặc là thư mục con bên trong item
    if rel_norm == item_clean or rel_norm.startswith(item_clean + "/"):
        return True

    # 2. Khớp glob với tên file/folder hoặc toàn bộ rel_path
    if fnmatch.fnmatch(rel_norm, item_clean) or fnmatch.fnmatch(os.path.basename(rel_norm), item_clean):
        return True

    # 3. Khớp từng component trong đường dẫn
    if any(fnmatch.fnmatch(part, item_clean) for part in parts if is_dir or part != parts[-1]):
        return True

    return False


def should_traverse_dir(rel_dir: str, include_items: list[str], exclude_items: list[str]) -> bool:
    """
    Quyết định xem có tiếp tục duyệt vào thư mục rel_dir hay không.
    """
    rel_dir_norm = rel_dir.replace("\\", "/").rstrip("/")

    # Nếu nằm trong exclude-items -> Không duyệt
    if any(match_item_rule(rel_dir_norm, True, exc) for exc in exclude_items):
        return False

    # Nếu không có include-items -> Luôn duyệt
    if not include_items:
        return True

    # Nếu có include-items: Duyệt nếu rel_dir là con của include item HOẶC include item nằm bên trong rel_dir
    for inc in include_items:
        inc_clean = inc.rstrip("/")
        # Thư mục hiện tại nằm trong include (vd: include='src', rel_dir='src/utils')
        if rel_dir_norm == inc_clean or rel_dir_norm.startswith(inc_clean + "/"):
            return True
        # Include item nằm sâu bên trong thư mục hiện tại (vd: include='src/utils/tool.py', rel_dir='src')
        if inc_clean.startswith(rel_dir_norm + "/"):
            return True
        # Khớp glob pattern
        if fnmatch.fnmatch(rel_dir_norm, inc_clean) or fnmatch.fnmatch(os.path.basename(rel_dir_norm), inc_clean):
            return True

    return False


def should_include_file(rel_file: str, include_items: list[str], exclude_items: list[str]) -> bool:
    """
    Quyết định xem file rel_file có được đóng gói vào zip hay không.
    """
    rel_file_norm = rel_file.replace("\\", "/")

    # Nếu khớp exclude-items -> Loại bỏ
    if any(match_item_rule(rel_file_norm, False, exc) for exc in exclude_items):
        return False

    # Nếu không khai báo include-items -> Đóng gói tất cả (ngoại trừ exclude)
    if not include_items:
        return True

    # Nếu có include-items -> Chỉ đóng gói file khớp
    for inc in include_items:
        inc_clean = inc.rstrip("/")
        if rel_file_norm == inc_clean or rel_file_norm.startswith(inc_clean + "/"):
            return True
        if fnmatch.fnmatch(rel_file_norm, inc_clean) or fnmatch.fnmatch(os.path.basename(rel_file_norm), inc_clean):
            return True

    return False


def format_size(size_bytes: int) -> str:
    """Định dạng byte thành KB / MB."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.2f} KB"
    else:
        return f"{size_bytes / (1024 * 1024):.2f} MB"


def cleanup_old_zips(target_dir: str, prefix_name: str, current_dest_zip: str):
    """
    Xóa toàn bộ các file zip cũ mang tiền tố tương ứng trong target_dir.
    """
    old_zip_patterns = [
        os.path.join(target_dir, f"{prefix_name}.zip"),
        os.path.join(target_dir, f"{prefix_name}-*.zip"),
    ]
    for pattern in old_zip_patterns:
        for old_file in glob.glob(pattern):
            if os.path.abspath(old_file) != os.path.abspath(current_dest_zip):
                try:
                    os.remove(old_file)
                    print(f"🗑️  Đã dọn dẹp file zip cũ: `{os.path.basename(old_file)}`")
                except Exception as e:
                    print(f"⚠️ Cảnh báo: Không thể xóa file `{os.path.basename(old_file)}`: {e}")


def cleanup_temp_file(temp_zip_path: str) -> bool:
    """Xóa sạch file nén tạm (.tmp) nếu tồn tại."""
    if os.path.exists(temp_zip_path):
        try:
            os.remove(temp_zip_path)
            return True
        except Exception as exc:
            print(f"⚠️ Cảnh báo: Không thể xóa file tạm `{os.path.basename(temp_zip_path)}`: {exc}")
    return False


def collect_target_files(
    source_root: str,
    abs_dest: str,
    abs_temp: str,
    should_skip_dir_fn,
    should_skip_file_fn,
    progress: ProgressPrinter,
) -> tuple[list[tuple[str, str, int]], int]:
    """
    Lượt 1 (Pre-scan): Quét nhanh cây thư mục bằng os.scandir() kết hợp DFS stack,
    tính tổng số file và tổng dung lượng đầu vào, đồng thời hỗ trợ hủy ngay trong lúc quét.
    """
    entries: list[tuple[str, str, int]] = []
    total_bytes = 0
    stack: list[tuple[str, str]] = [(source_root, "")]

    while stack:
        check_cancellation()
        curr_dir, rel_dir_prefix = stack.pop()

        subdirs: list[tuple[str, str]] = []
        try:
            with os.scandir(curr_dir) as it:
                dir_items = sorted(it, key=lambda e: e.name.lower())
        except (PermissionError, OSError):
            continue

        for entry in dir_items:
            check_cancellation()
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                continue

            rel_path = f"{rel_dir_prefix}/{entry.name}" if rel_dir_prefix else entry.name
            if is_dir:
                if not should_skip_dir_fn(rel_path):
                    subdirs.append((entry.path, rel_path))
            else:
                abs_file = os.path.abspath(entry.path)
                if abs_file in (abs_dest, abs_temp):
                    continue
                if should_skip_file_fn(rel_path):
                    continue
                try:
                    fsize = entry.stat(follow_symlinks=False).st_size
                except OSError:
                    fsize = 0
                entries.append((entry.path, rel_path, fsize))
                total_bytes += fsize
                progress.update_scan(len(entries), total_bytes)

        if subdirs:
            stack.extend(reversed(subdirs))

    return entries, total_bytes


def execute_archive_with_cancel(
    source_root: str,
    dest_zip: str,
    cleanup_dir: str,
    cleanup_prefix: str,
    should_skip_dir_fn,
    should_skip_file_fn,
    success_title: str,
) -> None:
    """
    Thực thi nén 2-pass (Pre-scan lấy tổng -> nén chunk 1 MB với thanh % & ETA) vào file tạm `.tmp`,
    hỗ trợ hủy tức thì ('q', 'Esc', 'Ctrl+C') ngay từ lúc quét và chỉ chốt `.zip` khi hoàn tất.
    """
    temp_zip = f"{dest_zip}.tmp"
    cleanup_temp_file(temp_zip)

    print("💡 Nhấn phím 'q', 'Esc' hoặc tổ hợp 'Ctrl+C' bất cứ lúc nào để hủy an toàn (không để lại file rác).")
    print("──────────────────────────────────────────────────────────────────────")

    file_count = 0
    raw_bytes_total = 0
    total_files = 0
    total_bytes = 0
    in_scan_phase = True
    progress = ProgressPrinter()
    abs_dest = os.path.abspath(dest_zip)
    abs_temp = os.path.abspath(temp_zip)

    try:
        # Pass 1: Pre-scan lấy tổng file & dung lượng (có thể hủy ngay trong lúc quét)
        target_entries, total_bytes = collect_target_files(
            source_root=source_root,
            abs_dest=abs_dest,
            abs_temp=abs_temp,
            should_skip_dir_fn=should_skip_dir_fn,
            should_skip_file_fn=should_skip_file_fn,
            progress=progress,
        )
        total_files = len(target_entries)
        progress.clear()

        in_scan_phase = False
        progress.start_compress(total_files, total_bytes)

        # Pass 2: Nén vào file tạm theo từng chunk 1 MB + thanh tiến độ % & ETA
        with zipfile.ZipFile(temp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zipf:
            for full_file_path, rel_file_path, _ in target_entries:
                check_cancellation()
                base_bytes = raw_bytes_total
                progress.update(file_count, base_bytes, rel_file_path)
                written = write_file_chunked(
                    zipf,
                    full_file_path,
                    rel_file_path,
                    on_chunk=lambda cur, base=base_bytes, rp=rel_file_path, fc=file_count: progress.update(
                        fc, base + cur, rp
                    ),
                )
                file_count += 1
                raw_bytes_total += written
                progress.update(file_count, raw_bytes_total, rel_file_path, force=(file_count == total_files))

        progress.clear()
        cleanup_old_zips(cleanup_dir, cleanup_prefix, dest_zip)
        os.replace(temp_zip, dest_zip)

        file_size = os.path.getsize(dest_zip)
        formatted_size = format_size(file_size)

        print(f"✅ {success_title}")
        print("──────────────────────────────────────────────────────────────────────")
        print(f"📁 Thư mục lưu trữ : {os.path.dirname(dest_zip)}")
        print(f"📦 Tên file zip     : {os.path.basename(dest_zip)}")
        print(f"📍 Đường dẫn đầy đủ: {dest_zip}")
        print(f"📊 Dung lượng       : {formatted_size} ({file_count} files đã nén)")
        print("======================================================================\n")

    except (CompressCancelledError, KeyboardInterrupt) as exc:
        progress.clear()
        removed = cleanup_temp_file(temp_zip)
        trigger = exc.trigger if isinstance(exc, CompressCancelledError) else "tổ hợp 'Ctrl+C'"
        print(f"\n🛑 Đã hủy quá trình nén theo yêu cầu ({trigger}).")
        if removed:
            print(f"🧹 Đã dọn sạch file tạm: `{os.path.basename(temp_zip)}`")
        if in_scan_phase:
            print("ℹ️  Đã dừng trong lúc quét danh sách file. Các file .zip cũ vẫn được giữ nguyên.")
        else:
            pct = progress.compute_ratio(file_count, raw_bytes_total) * 100.0
            print(
                f"ℹ️  Đã dừng tại {file_count}/{total_files} files "
                f"({pct:.1f}% | {format_size(raw_bytes_total)}/{format_size(total_bytes)}). "
                "Các file .zip cũ vẫn được giữ nguyên."
            )
        print("======================================================================\n")
        sys.exit(0)
    except Exception as exc:
        progress.clear()
        cleanup_temp_file(temp_zip)
        print(f"\n❌ Lỗi trong quá trình nén: {exc}")
        sys.exit(1)


def compress_project(output_path: str | None = None):
    """
    Nén toàn bộ dự án Mod CLI dựa trên file .compressignore.
    """
    project_root = os.path.abspath(PROJECT_ROOT)
    project_name = os.path.basename(project_root)

    timestamp_str = datetime.now().strftime("%d-%m-%Y-%H-%M-%S")
    default_zip_name = f"mod-{timestamp_str}.zip"

    # Mặc định lưu file zip ngay tại root folder của dự án
    if output_path:
        dest_zip = os.path.abspath(output_path)
        if os.path.isdir(dest_zip):
            dest_zip = os.path.join(dest_zip, default_zip_name)
    else:
        dest_zip = os.path.join(project_root, default_zip_name)

    dest_folder = os.path.dirname(dest_zip)
    os.makedirs(dest_folder, exist_ok=True)

    # Đọc .compressignore
    ignore_file = os.path.join(project_root, ".compressignore")
    patterns = load_ignore_patterns(ignore_file)

    print("\n======================================================================")
    print(f"📦 BẮT ĐẦU NÉN DỰ ÁN: {project_name}")
    print(f"📍 Thư mục nguồn : {project_root}")
    print(f"📄 File cấu hình : {'.compressignore' if os.path.exists(ignore_file) else 'Không có (nén tất cả)'}")

    execute_archive_with_cancel(
        source_root=project_root,
        dest_zip=dest_zip,
        cleanup_dir=dest_folder,
        cleanup_prefix="mod",
        should_skip_dir_fn=lambda rel_dir: is_ignored_by_patterns(rel_dir, is_dir=True, patterns=patterns),
        should_skip_file_fn=lambda rel_file: is_ignored_by_patterns(rel_file, is_dir=False, patterns=patterns),
        success_title="ĐÃ NÉN THÀNH CÔNG DỰ ÁN!",
    )


def compress_folder(
    target_folder_path: str,
    custom_config_path: str | None = None,
    custom_ignore_path: str | None = None,
):
    """
    Nén một thư mục cục bộ tùy chỉnh dựa trên file .compressignore hoặc JSON config (include-items & exclude-items).
    """
    target_folder = os.path.abspath(target_folder_path)
    if not os.path.exists(target_folder):
        print(f"❌ Lỗi: Thư mục cần nén không tồn tại: `{target_folder}`")
        sys.exit(1)
    if not os.path.isdir(target_folder):
        print(f"❌ Lỗi: Đường dẫn chỉ định không phải là thư mục: `{target_folder}`")
        sys.exit(1)

    folder_name = os.path.basename(target_folder)

    # 1. Xác định file ignore (.compressignore hoặc custom ignore file)
    ignore_file = None
    ignore_patterns: list[str] = []

    if custom_ignore_path:
        resolved_custom_ignore = os.path.abspath(custom_ignore_path)
        if os.path.exists(resolved_custom_ignore):
            ignore_file = resolved_custom_ignore
            ignore_patterns = load_ignore_patterns(ignore_file)
        else:
            print(f"❌ Lỗi: Không tìm thấy file ignore được chỉ định: `{resolved_custom_ignore}`")
            sys.exit(1)
    else:
        target_internal_ignore = os.path.join(target_folder, ".compressignore")
        if os.path.exists(target_internal_ignore):
            ignore_file = target_internal_ignore
            ignore_patterns = load_ignore_patterns(ignore_file)

    # 2. Xác định file JSON config (compress-config.json hoặc custom config file)
    config_file = None
    include_items: list[str] = []
    exclude_items: list[str] = []

    if custom_config_path:
        resolved_custom_config = os.path.abspath(custom_config_path)
        if os.path.exists(resolved_custom_config):
            if resolved_custom_config.lower().endswith(".json"):
                config_file = resolved_custom_config
                include_items, exclude_items = load_json_config(config_file)
            else:
                if not ignore_file:
                    ignore_file = resolved_custom_config
                    ignore_patterns = load_ignore_patterns(ignore_file)
        else:
            print(f"❌ Lỗi: Không tìm thấy file cấu hình được chỉ định: `{resolved_custom_config}`")
            sys.exit(1)
    else:
        target_internal_config = os.path.join(target_folder, "compress-config.json")
        if os.path.exists(target_internal_config):
            config_file = target_internal_config
            include_items, exclude_items = load_json_config(config_file)

    # 3. Tạo tên file zip đích: <folder_name>-{dd}-{mm}-{yyyy}-{hh}-{mm}-{ss}.zip
    timestamp_str = datetime.now().strftime("%d-%m-%Y-%H-%M-%S")
    zip_filename = f"{folder_name}-{timestamp_str}.zip"
    dest_zip = os.path.join(target_folder, zip_filename)

    print("\n======================================================================")
    print(f"📦 BẮT ĐẦU NÉN THƯ MỤC: {folder_name}")
    print(f"📍 Thư mục nguồn : {target_folder}")

    if ignore_file or config_file:
        if ignore_file:
            print(f"📄 File Ignore   : {ignore_file} ({len(ignore_patterns)} rules)")
        if config_file:
            print(f"📄 File JSON     : {config_file}")
            if include_items:
                print(f"   └── Include ({len(include_items)}): {', '.join(include_items)}")
            if exclude_items:
                print(f"   └── Exclude ({len(exclude_items)}): {', '.join(exclude_items)}")
    else:
        print("📄 File cấu hình : Không có (nén toàn bộ nội dung thư mục)")

    def should_skip_dir(rel_dir_path: str) -> bool:
        if ignore_patterns and is_ignored_by_patterns(rel_dir_path, is_dir=True, patterns=ignore_patterns):
            return True
        return not should_traverse_dir(rel_dir_path, include_items, exclude_items)

    def should_skip_file(rel_file_path: str) -> bool:
        if ignore_patterns and is_ignored_by_patterns(rel_file_path, is_dir=False, patterns=ignore_patterns):
            return True
        return not should_include_file(rel_file_path, include_items, exclude_items)

    execute_archive_with_cancel(
        source_root=target_folder,
        dest_zip=dest_zip,
        cleanup_dir=target_folder,
        cleanup_prefix=folder_name,
        should_skip_dir_fn=should_skip_dir,
        should_skip_file_fn=should_skip_file,
        success_title="ĐÃ NÉN THÀNH CÔNG THƯ MỤC!",
    )


def init_compressignore(target_path_arg: str, custom_rules_str: str | None = None):
    """
    Khởi tạo file .compressignore tại đường dẫn chỉ định với các rule tùy chỉnh hoặc mẫu mặc định.
    """
    if not target_path_arg or not target_path_arg.strip():
        print("❌ Lỗi: Thiếu đường dẫn thư mục hoặc file để tạo .compressignore.")
        print('👉 Cú pháp: mod compress init-ignore <"path/to/file"> ["file paths separated by comma"]')
        sys.exit(1)

    raw_path = target_path_arg.strip()
    if raw_path in (".", "./", ".\\"):
        target_dir = os.getcwd()
        dest_file = os.path.join(target_dir, ".compressignore")
    else:
        abs_path = os.path.abspath(raw_path)
        if os.path.isdir(abs_path) or not abs_path.endswith(".compressignore"):
            if os.path.exists(abs_path) and os.path.isdir(abs_path):
                dest_file = os.path.join(abs_path, ".compressignore")
            elif not os.path.splitext(abs_path)[1]:
                dest_file = os.path.join(abs_path, ".compressignore")
            else:
                dest_file = abs_path
        else:
            dest_file = abs_path

    dest_folder = os.path.dirname(dest_file)
    if dest_folder and not os.path.exists(dest_folder):
        os.makedirs(dest_folder, exist_ok=True)

    # Phân tích custom rules nếu có
    custom_rules: list[str] = []
    if custom_rules_str:
        raw_items = custom_rules_str.split(",")
        for item in raw_items:
            clean_item = item.strip().replace("\\", "/")
            if clean_item and clean_item not in custom_rules:
                custom_rules.append(clean_item)

    # Chuẩn bị nội dung file
    lines = [
        "# ==========================================",
        "# .compressignore - Bỏ qua các tệp/thư mục khi nén",
        "# ==========================================",
        "",
    ]

    if custom_rules:
        lines.append("# Custom Initial Rules")
        for rule in custom_rules:
            lines.append(rule)
        lines.append("")

    # Baseline default rules
    baseline_sections = [
        ("# Version control", [".git/", ".gitignore"]),
        ("# Python Cache & Bytecode", ["__pycache__/", "*.py[cod]", "*$py.class", "*.pytest_cache/"]),
        ("# Virtual Environments & Builds", [".venv/", "venv/", "env/", "build/", "dist/"]),
        ("# Dependencies", ["node_modules/", "package-lock.json"]),
        ("# Environment & Sensitive Files", [".env", ".env.*"]),
        ("# Archives (tránh nén lồng file nén)", ["*.zip", "*.tar.gz", "*.rar", "*.7z"]),
        ("# IDE & Editor files", [".vscode/", ".idea/"]),
        ("# Temp & Logs", ["*.tmp", "*.log"]),
    ]

    for section_title, rules in baseline_sections:
        filtered_rules = [r for r in rules if r not in custom_rules]
        if filtered_rules:
            lines.append(section_title)
            for r in filtered_rules:
                lines.append(r)
            lines.append("")

    content = "\n".join(lines).strip() + "\n"

    try:
        with open(dest_file, "w", encoding="utf-8") as f:
            f.write(content)

        print(f"\n======================================================================")
        print(f"✅ ĐÃ KHỞI TẠO FILE .compressignore THÀNH CÔNG!")
        print(f"📍 Đường dẫn file : {dest_file}")
        if custom_rules:
            print(f"📝 Custom rules   : {len(custom_rules)} ({', '.join(custom_rules)})")
        else:
            print(f"📝 Template       : Mẫu cấu hình tiêu chuẩn đầy đủ")
        print(f"======================================================================\n")
    except Exception as e:
        print(f"❌ Lỗi khi ghi file .compressignore: {e}")
        sys.exit(1)


def main():
    args = sys.argv[1:]

    if not args:
        if is_packaged_mode():
            handle_cli_error(MissingActionError("compress", ["folder", "init-ignore"]))
        compress_project(None)
        return

    first_arg = args[0].lower()

    if first_arg == "folder":
        # Cú pháp: mod compress folder <local_folder_path> [--config-file <path>] [--ignore-file <path>]
        folder_args = args[1:]
        if not folder_args:
            print("❌ Lỗi: Thiếu đường dẫn thư mục cần nén.")
            print("👉 Cú pháp: mod compress folder <local folder path> [--config-file <config_path>] [--ignore-file <ignore_path>]")
            print("👉 Xem thông tin về lệnh: mod compress folder --info")
            sys.exit(1)

        custom_config = None
        custom_ignore = None
        target_path = None

        i = 0
        while i < len(folder_args):
            arg = folder_args[i]
            if arg in ("--config-file", "-c"):
                if i + 1 < len(folder_args):
                    custom_config = folder_args[i + 1]
                    i += 2
                    continue
                else:
                    print("❌ Lỗi: Thiếu đường dẫn file cấu hình sau cờ `--config-file`.")
                    sys.exit(1)
            elif arg in ("--ignore-file", "-i"):
                if i + 1 < len(folder_args):
                    custom_ignore = folder_args[i + 1]
                    i += 2
                    continue
                else:
                    print("❌ Lỗi: Thiếu đường dẫn file ignore sau cờ `--ignore-file`.")
                    sys.exit(1)
            else:
                if target_path is None:
                    target_path = arg
                i += 1

        if not target_path:
            print("❌ Lỗi: Thiếu đường dẫn thư mục cần nén.")
            sys.exit(1)

        compress_folder(target_path, custom_config, custom_ignore)
    elif first_arg in ("init-ignore", "init_ignore"):
        # Cú pháp: mod compress init-ignore <"path/to/file"> ["rules separated by comma"]
        ignore_args = args[1:]
        if not ignore_args:
            print("❌ Lỗi: Thiếu đường dẫn thư mục hoặc file để tạo .compressignore.")
            print('👉 Cú pháp: mod compress init-ignore <"path/to/file"> ["file paths separated by comma"]')
            sys.exit(1)

        target_path = ignore_args[0]
        custom_rules = ignore_args[1] if len(ignore_args) > 1 else None
        init_compressignore(target_path, custom_rules)
    else:
        if is_packaged_mode():
            handle_cli_error(InvalidActionError("compress", args[0], ["folder", "init-ignore"]))
        # Cú pháp: mod compress [output_path]
        compress_project(args[0])


if __name__ == "__main__":
    main()


