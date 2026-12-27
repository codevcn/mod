"""
backup_data.py - Sao lưu dữ liệu giữa 2 tài khoản Google Drive bằng rclone Server-side Copy:
  mod gdrive backup-data [<src_remote:path> <dst_remote:path>] [flags]

Nguyên tắc an toàn:
- Thực hiện `rclone copy --server-side-across-configs` (KHÔNG dùng `move` và KHÔNG tự xóa nguồn).
- Mặc định BẬT chế độ chặn fallback cục bộ: phát hiện copy không phải server-side sẽ dừng ngay.
  Chỉ cho phép tải/upload qua máy cục bộ khi truyền rõ `--allow-local-fallback`.
- Mặc định BẬT `--drive-stop-on-upload-limit` và chạy `rclone check --one-way` sau khi copy.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
from typing import Any, Callable

SRC_DIR = Path(__file__).resolve().parents[2]
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from configs.app_paths import resolve_gdrive_config_path  # noqa: E402
from utils.errors import ModCLIError  # noqa: E402
from utils.notifications import CHANNEL_ALIASES, SUPPORTED_CHANNELS, get_notifier  # noqa: E402
from utils.process_exec import resolve_executable  # noqa: E402

FEATURE_DIR = Path(__file__).resolve().parent

CYAN_BOLD = "\033[96;1m"
GREEN = "\033[92m"
GREEN_BOLD = "\033[92;1m"
YELLOW = "\033[93m"
RED = "\033[91m"
RED_BOLD = "\033[91;1m"
WHITE = "\033[97m"
GRAY = "\033[90m"
RESET = "\033[0m"

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_FALLBACK_ABORT = 2
EXIT_QUOTA_LIMIT = 3
EXIT_CANCELLED = 130

_QUOTA_ERROR_MARKERS = (
    "user rate limit exceeded",
    "upload limit",
    "daily limit",
    "storagequotaexceeded",
    "quota exceeded",
)
_AUTH_ERROR_MARKERS = (
    "invalid_grant",
    "token has been expired or revoked",
    "token expired",
    "oauth2:",
    "failed to refresh token",
)
_COPY_BLOCKED_MARKERS = (
    "copyrequireswriterpermission",
    "this file cannot be copied",
    "cannot copy",
    "the authenticated user does not have permission",
)


@dataclass(frozen=True)
class RemoteInfo:
    """Metadata an toàn của một rclone remote (không bao giờ lưu token/client_secret)."""

    name: str  # luôn kết thúc bằng ':'
    backend_type: str
    scope: str = ""
    has_custom_client_id: bool | None = None
    is_team_drive: bool = False
    metadata_available: bool = False

    @property
    def clean_name(self) -> str:
        return self.name.rstrip(":")


@dataclass
class CopyMonitorState:
    """Trạng thái giám sát luồng JSON log của `rclone copy`."""

    server_side_files: int = 0
    server_side_bytes: int = 0
    local_fallback_files: int = 0
    first_fallback_object: str = ""
    local_fallback_detected: bool = False
    dry_run_skipped_files: int = 0
    duplicate_warnings: int = 0
    copy_blocked_count: int = 0
    quota_limit_hit: bool = False
    auth_expired: bool = False
    error_count: int = 0
    error_messages: list[str] = field(default_factory=list)
    non_json_lines: list[str] = field(default_factory=list)
    latest_stats: dict[str, Any] = field(default_factory=dict)

    def add_error(self, message: str) -> None:
        self.error_count += 1
        if message and len(self.error_messages) < 20:
            self.error_messages.append(message)


@dataclass
class CheckResult:
    """Kết quả đối chiếu `rclone check --one-way`."""

    returncode: int
    matching_files: int = 0
    differences_found: int = 0
    error_count: int = 0
    error_messages: list[str] = field(default_factory=list)


def format_bytes(num_bytes: int | float | None) -> str:
    """Định dạng dung lượng byte sang KB/MB/GB/TB dễ đọc."""
    if num_bytes is None:
        return "Không xác định"
    val = float(num_bytes)
    if val < 0:
        return "Không xác định"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if val < 1024.0 or unit == "TiB":
            if unit == "B":
                return f"{int(val)} B"
            return f"{val:.2f} {unit}"
        val /= 1024.0
    return f"{val:.2f} TiB"


def format_eta(eta_seconds: Any) -> str:
    """Định dạng ETA (giây) từ JSON stats của rclone."""
    if eta_seconds is None or not isinstance(eta_seconds, (int, float)) or eta_seconds < 0:
        return "-"
    secs = int(eta_seconds)
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}h{m:02d}m{s:02d}s"
    if m > 0:
        return f"{m}m{s:02d}s"
    return f"{s}s"


def resolve_rclone_exe() -> str:
    """Tìm executable `rclone` đáng tin cậy trong PATH; báo lỗi rõ ràng nếu chưa cài."""
    exe = resolve_executable("rclone")
    if exe is None:
        raise ModCLIError(
            title="Chưa cài đặt rclone",
            reason="Không tìm thấy lệnh `rclone` trong biến môi trường PATH.",
            suggestion=(
                "Cài đặt rclone trên Windows bằng lệnh:\n"
                "  winget install Rclone.Rclone\n"
                "Sau đó mở lại terminal và kiểm tra: `rclone version`."
            ),
        )
    return exe


def _atomic_write_json(target_path: Path, payload: dict[str, Any]) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f".{target_path.name}.tmp.{os.getpid()}")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")
    os.replace(tmp_path, target_path)


def load_backup_defaults() -> dict[str, str]:
    """Đọc cặp remote mặc định gần nhất của `backup-data` mà không ảnh hưởng key `remote_name`."""
    cfg_path = resolve_gdrive_config_path(FEATURE_DIR, for_write=False)
    if not cfg_path.is_file():
        return {}
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    defaults = data.get("backup_defaults")
    if not isinstance(defaults, dict):
        defaults = data.get("move_defaults")
    if not isinstance(defaults, dict):
        return {}
    result: dict[str, str] = {}
    for key in ("src_remote", "dst_remote"):
        val = defaults.get(key)
        if isinstance(val, str) and val.strip():
            norm = val.strip()
            result[key] = norm if norm.endswith(":") else f"{norm}:"
    return result


def save_backup_defaults(src_remote: str, dst_remote: str) -> None:
    """Lưu cặp remote mặc định (`backup_defaults`) vào `gdrive_configs.json`, bảo toàn các khóa hiện có."""
    cfg_path = resolve_gdrive_config_path(FEATURE_DIR, for_write=True)
    data: dict[str, Any] = {}
    if cfg_path.is_file():
        try:
            loaded = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, json.JSONDecodeError):
            data = {}
    src_norm = src_remote if src_remote.endswith(":") else f"{src_remote}:"
    dst_norm = dst_remote if dst_remote.endswith(":") else f"{dst_remote}:"
    data["backup_defaults"] = {
        "src_remote": src_norm,
        "dst_remote": dst_norm,
    }
    data.pop("move_defaults", None)
    _atomic_write_json(cfg_path, data)


def parse_remote_path(raw: str) -> tuple[str, str]:
    """
    Phân tích `<remote>:<optional_path>` -> `(remote_with_colon, normalized_subpath)`.
    Từ chối đường dẫn ổ đĩa Windows (vd `C:\\...`, `D:/...`), chuỗi rỗng hoặc ký tự điều khiển.
    """
    text = (raw or "").strip()
    if not text:
        raise ValueError("Đường dẫn remote không được để trống.")
    if any(ch in text for ch in ("\x00", "\r", "\n")):
        raise ValueError("Đường dẫn remote chứa ký tự điều khiển không hợp lệ.")
    if text.startswith("-"):
        raise ValueError(f"Tên remote không được bắt đầu bằng '-': '{text}'.")
    if ":" not in text:
        raise ValueError(
            f"'{text}' không đúng định dạng `<remote>:<thư_mục>` (ví dụ: `drive_a:Videos` hoặc `drive_b:Backup`)."
        )

    remote_name, raw_sub = text.split(":", 1)
    remote_name = remote_name.strip()
    if not remote_name:
        raise ValueError(f"Thiếu tên remote trước dấu ':' trong '{text}'.")
    if remote_name.startswith("-"):
        raise ValueError(f"Tên remote không được bắt đầu bằng '-': '{remote_name}'.")
    if len(remote_name) == 1 and remote_name.isalpha() and raw_sub.startswith(("/", "\\")):
        raise ValueError(
            f"'{text}' có vẻ là đường dẫn ổ đĩa cục bộ. `mod gdrive backup-data` chỉ hỗ trợ giữa 2 remote Google Drive."
        )
    if any(ch.isspace() for ch in remote_name):
        raise ValueError(f"Tên remote không được chứa khoảng trắng: '{remote_name}'.")

    subpath = raw_sub.replace("\\", "/").strip("/")
    return f"{remote_name}:", subpath


def format_remote_spec(remote_with_colon: str, subpath: str) -> str:
    remote_norm = remote_with_colon if remote_with_colon.endswith(":") else f"{remote_with_colon}:"
    clean_sub = subpath.replace("\\", "/").strip("/")
    return f"{remote_norm}{clean_sub}"


def resolve_effective_dest_path(src_path: str, dst_path: str, mode: str) -> str:
    """
    Tính đường dẫn đích thực tế theo chế độ:
    - `into-dest`: đổ trực tiếp nội dung bên trong `src_path` vào `dst_path`.
    - `keep-dir`: giữ nguyên tên thư mục nguồn bên trong `dst_path` (vd `Backup` -> `Backup/Videos`).
    """
    clean_src = src_path.replace("\\", "/").strip("/")
    clean_dst = dst_path.replace("\\", "/").strip("/")
    if mode == "into-dest":
        return clean_dst
    if mode == "keep-dir":
        if not clean_src:
            raise ValueError(
                "Không thể dùng `--keep-dir` khi thư mục nguồn là gốc (root) của remote vì không có tên thư mục nguồn."
            )
        folder_name = PurePosixPath(clean_src).name
        if not folder_name:
            raise ValueError(f"Không xác định được tên thư mục nguồn từ '{src_path}'.")
        return f"{clean_dst}/{folder_name}" if clean_dst else folder_name
    raise ValueError(f"Chế độ đặt thư mục đích không hợp lệ: '{mode}'.")


def validate_transfer_paths(
    src_remote: str,
    src_path: str,
    dst_remote: str,
    dst_path: str,
) -> tuple[list[str], list[str]]:
    """Kiểm tra an toàn đường dẫn nguồn/đích (trả về `(errors, warnings)`)."""
    errors: list[str] = []
    warnings: list[str] = []

    clean_src = src_path.replace("\\", "/").strip("/")
    clean_dst = dst_path.replace("\\", "/").strip("/")

    if src_remote.lower() == dst_remote.lower():
        if clean_src == clean_dst:
            errors.append(
                f"Nguồn và đích trùng hệt nhau ({format_remote_spec(src_remote, clean_src)})."
            )
        elif not clean_src and clean_dst:
            errors.append(
                f"Không thể copy từ gốc `{src_remote}` vào thư mục con `{format_remote_spec(dst_remote, clean_dst)}` "
                "của chính remote đó (sẽ gây vòng lặp lồng nhau)."
            )
        elif clean_src and clean_dst.startswith(f"{clean_src}/"):
            errors.append(
                f"Thư mục đích `{format_remote_spec(dst_remote, clean_dst)}` nằm bên trong thư mục nguồn "
                f"`{format_remote_spec(src_remote, clean_src)}` (sẽ gây vòng lặp lồng nhau)."
            )
        else:
            warnings.append(
                f"Nguồn và đích cùng dùng remote `{src_remote}` — thao tác này sao chép trong cùng một remote, "
                "KHÔNG giải phóng dung lượng giữa 2 tài khoản Google Drive."
            )

    return errors, warnings


def _run_rclone_capture(
    rclone_exe: str,
    args: list[str],
    *,
    timeout_sec: int = 30,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [rclone_exe, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
        timeout=timeout_sec,
    )


def inspect_drive_remotes(rclone_exe: str) -> list[RemoteInfo]:
    """
    Liệt kê toàn bộ rclone remotes loại `drive` kèm metadata an toàn (KHÔNG lộ token/client_secret).
    Ưu tiên `rclone listremotes --long`, kết hợp `rclone config dump` (chỉ đọc in-memory).
    """
    backend_by_name: dict[str, str] = {}

    try:
        proc_long = _run_rclone_capture(rclone_exe, ["listremotes", "--long"], timeout_sec=20)
        if proc_long.returncode == 0:
            for line in proc_long.stdout.splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                m = re.match(r"^(\S+:)\s+(\S+)\s*$", stripped)
                if m:
                    backend_by_name[m.group(1)] = m.group(2).lower()
    except (OSError, subprocess.SubprocessError):
        pass

    if not backend_by_name:
        try:
            proc_plain = _run_rclone_capture(rclone_exe, ["listremotes"], timeout_sec=20)
            if proc_plain.returncode == 0:
                for line in proc_plain.stdout.splitlines():
                    stripped = line.strip()
                    if stripped and stripped.endswith(":"):
                        backend_by_name[stripped] = "unknown"
        except (OSError, subprocess.SubprocessError):
            pass

    dump_data: dict[str, Any] | None = None
    try:
        proc_dump = _run_rclone_capture(rclone_exe, ["config", "dump"], timeout_sec=20)
        if proc_dump.returncode == 0 and proc_dump.stdout.strip():
            parsed = json.loads(proc_dump.stdout)
            if isinstance(parsed, dict):
                dump_data = parsed
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        dump_data = None

    remotes: list[RemoteInfo] = []
    seen_names = set(backend_by_name.keys())
    if dump_data is not None:
        for raw_key in dump_data.keys():
            norm = f"{raw_key}:" if not str(raw_key).endswith(":") else str(raw_key)
            seen_names.add(norm)

    for remote_with_colon in sorted(seen_names, key=lambda s: s.lower()):
        clean_name = remote_with_colon.rstrip(":")
        btype = backend_by_name.get(remote_with_colon, "unknown")
        raw_cfg = dump_data.get(clean_name) if isinstance(dump_data, dict) else None

        if isinstance(raw_cfg, dict):
            cfg_type = str(raw_cfg.get("type") or "").strip().lower()
            if cfg_type:
                btype = cfg_type
            scope = str(raw_cfg.get("scope") or "").strip()
            has_custom_cid = bool(str(raw_cfg.get("client_id") or "").strip())
            is_team = bool(str(raw_cfg.get("team_drive") or "").strip())
            meta_ok = True
        else:
            scope = ""
            has_custom_cid = None
            is_team = False
            meta_ok = False

        if btype == "drive":
            remotes.append(
                RemoteInfo(
                    name=remote_with_colon,
                    backend_type=btype,
                    scope=scope,
                    has_custom_client_id=has_custom_cid,
                    is_team_drive=is_team,
                    metadata_available=meta_ok,
                )
            )
    return remotes


def list_all_remote_names(rclone_exe: str) -> dict[str, str]:
    """Trả về `{remote_with_colon: backend_type}` cho mọi remote rclone để kiểm tra lỗi cụ thể."""
    mapping: dict[str, str] = {}
    proc = _run_rclone_capture(rclone_exe, ["listremotes", "--long"], timeout_sec=20)
    if proc.returncode == 0:
        for line in proc.stdout.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            m = re.match(r"^(\S+:)\s+(\S+)\s*$", stripped)
            if m:
                mapping[m.group(1)] = m.group(2).lower()
        return mapping

    proc_plain = _run_rclone_capture(rclone_exe, ["listremotes"], timeout_sec=20)
    if proc_plain.returncode == 0:
        for line in proc_plain.stdout.splitlines():
            stripped = line.strip()
            if stripped and stripped.endswith(":"):
                mapping[stripped] = "unknown"
    return mapping


def _format_remote_badges(info: RemoteInfo) -> str:
    badges: list[str] = []
    if info.scope:
        if info.scope == "drive.readonly":
            badges.append(f"{GREEN}read-only{RESET}")
        elif info.scope == "drive":
            badges.append(f"{YELLOW}full access{RESET}")
        else:
            badges.append(f"scope: {info.scope}")
    if info.has_custom_client_id is True:
        badges.append(f"{GREEN}client_id riêng{RESET}")
    elif info.has_custom_client_id is False:
        badges.append(f"{YELLOW}client_id mặc định{RESET}")
    if info.is_team_drive:
        badges.append(f"{CYAN_BOLD}Shared Drive{RESET}")
    if not badges:
        return f"{GRAY}(không đọc được chi tiết metadata){RESET}"
    return f"{GRAY}[{RESET}" + f"{GRAY}, {RESET}".join(badges) + f"{GRAY}]{RESET}"


def _print_dual_account_setup_hint() -> None:
    print()
    print(f"{YELLOW}{'=' * 74}{RESET}")
    print(f"{YELLOW}⚠️  Cần ít nhất 2 remote Google Drive để sao lưu dữ liệu giữa 2 tài khoản{RESET}")
    print(f"{GRAY}{'-' * 74}{RESET}")
    print("  1. Tạo 1 OAuth Client (Desktop app) trên Google Cloud Console, bật Google Drive API,")
    print("     và thêm CẢ Gmail A lẫn Gmail B vào danh sách Test users.")
    print("  2. Trong `rclone config`, tạo 2 remote:")
    print(f"     • Remote nguồn (A): scope = {GREEN}2 (drive.readonly){RESET} để chống xóa nhầm.")
    print(f"     • Remote đích (B) : scope = {YELLOW}1 (drive - full access){RESET}.")
    print("  3. Share thư mục nguồn trên tài khoản A cho Gmail B với quyền Viewer (cho phép sao chép).")
    print(f"  {GRAY}💡 Xem hướng dẫn chi tiết bằng lệnh: `mod gdrive guide`{RESET}")
    print(f"{YELLOW}{'=' * 74}{RESET}")
    print()


def _prompt_select_remote(
    title: str,
    remotes: list[RemoteInfo],
    *,
    default_name: str = "",
    exclude_name: str = "",
) -> RemoteInfo:
    print(f"\n{CYAN_BOLD}{title}{RESET}")
    default_idx: int | None = None
    for idx, info in enumerate(remotes, 1):
        tags = _format_remote_badges(info)
        marks = []
        if default_name and info.name.lower() == default_name.lower():
            marks.append(f"{CYAN_BOLD}mặc định{RESET}")
            default_idx = idx
        if exclude_name and info.name.lower() == exclude_name.lower():
            marks.append(f"{GRAY}đang dùng làm nguồn{RESET}")
        mark_str = f" ({', '.join(marks)})" if marks else ""
        print(f"  [{idx}] {WHITE}{info.name:<22}{RESET} {tags}{mark_str}")

    hint_default = f", Enter={default_idx}" if default_idx is not None else ""
    while True:
        raw = input(f"Chọn remote (1-{len(remotes)}{hint_default}, 'q' để hủy): ").strip()
        if raw.lower() in ("q", "quit", "exit"):
            raise KeyboardInterrupt
        if not raw and default_idx is not None:
            return remotes[default_idx - 1]
        if raw.isdigit():
            idx = int(raw)
            if 1 <= idx <= len(remotes):
                return remotes[idx - 1]
        for info in remotes:
            if raw.rstrip(":").lower() == info.clean_name.lower():
                return info
        print(f"{RED}Lựa chọn không hợp lệ '{raw}'. Vui lòng thử lại.{RESET}")


def _is_dir_not_found_error(err_text: str) -> bool:
    low = (err_text or "").lower()
    return (
        "directory not found" in low
        or "object not found" in low
        or "not found" in low
    )


def inspect_remote_dirs(
    rclone_exe: str,
    remote_with_colon: str,
    subpath: str = "",
) -> tuple[bool, list[str], str]:
    """
    Kiểm tra thư mục trên remote qua `rclone lsf --dirs-only`.
    Trả về `(exists, sorted_subdirs, error_message)`:
    - `(True, dirs, "")` khi thư mục tồn tại (`dirs` rỗng nghĩa là không có thư mục con).
    - `(False, [], err)` khi thư mục không tồn tại trên remote.
    - Raise `RuntimeError` khi gặp lỗi kết nối/xác thực khác.
    """
    target = format_remote_spec(remote_with_colon, subpath)
    try:
        proc = _run_rclone_capture(rclone_exe, ["lsf", target, "--dirs-only"], timeout_sec=30)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"Quá thời gian chờ (30s) khi liệt kê `{target}`. "
            "Nếu remote đang dùng `client_id mặc định` của rclone, Google thường giới hạn tốc độ rất chậm — "
            "hãy chạy `mod gdrive setup` để gắn `client_id` riêng."
        ) from exc
    if proc.returncode != 0:
        err_msg = (proc.stderr or proc.stdout).strip() or f"rclone lsf thoát với mã {proc.returncode}"
        if _is_dir_not_found_error(err_msg):
            return False, [], err_msg
        raise RuntimeError(err_msg)
    dirs = [line.strip().rstrip("/") for line in proc.stdout.splitlines() if line.strip()]
    dirs.sort(key=str.lower)
    return True, dirs, ""


def list_remote_dirs(rclone_exe: str, remote_with_colon: str, subpath: str = "") -> list[str]:
    exists, dirs, err = inspect_remote_dirs(rclone_exe, remote_with_colon, subpath)
    if not exists:
        raise RuntimeError(err or f"Thư mục không tồn tại: {format_remote_spec(remote_with_colon, subpath)}")
    return dirs


def _normalize_folder_input_path(raw: str) -> str:
    """Chuẩn hóa đường dẫn folder người dùng nhập (đổi '\\' -> '/', trim '/' và khoảng trắng từng đoạn)."""
    cleaned = (raw or "").replace("\\", "/")
    if any(ch in cleaned for ch in ("\x00", "\r", "\n")):
        raise ValueError("Tên thư mục chứa ký tự điều khiển không hợp lệ.")
    segments = [seg.strip() for seg in cleaned.split("/") if seg.strip()]
    return "/".join(segments)


def _join_remote_subpath(base_path: str, rel_path: str) -> str:
    base = base_path.strip("/")
    rel = rel_path.strip("/")
    if not base:
        return rel
    if not rel:
        return base
    return f"{base}/{rel}"


def _parent_remote_subpath(subpath: str) -> str:
    clean = subpath.strip("/")
    if not clean or "/" not in clean:
        return ""
    return clean.rsplit("/", 1)[0]


def _prompt_select_folder(
    rclone_exe: str,
    remote_with_colon: str,
    role_label: str,
    *,
    allow_create: bool = False,
) -> str:
    """
    Duyệt và chọn thư mục tương tác theo tên / đường dẫn ngăn cách bởi `/` (KHÔNG đánh số, KHÔNG nhận index):
    - Menu thuần `• <tên>`.
    - Ở thư mục có subfolder: Enter / `.` = chốt thư mục hiện tại, `..` = lên 1 cấp, `/` = về root, `q` = hủy.
    - Ở thư mục không có subfolder: hỏi xác nhận `[y/N]` (`y` = chốt, phím khác = quay lại chọn từ root).
    - Nguồn (`allow_create=False`) bắt buộc phải tồn tại; Đích (`allow_create=True`) nếu chưa tồn tại sẽ hỏi `[y/N]` tạo mới.
    """
    current_path = ""
    fallback_path = ""

    while True:
        display_loc = format_remote_spec(remote_with_colon, current_path) if current_path else f"{remote_with_colon} (root)"
        try:
            exists, subdirs, _err = inspect_remote_dirs(rclone_exe, remote_with_colon, current_path)
        except Exception as exc:
            print(f"{YELLOW}⚠️  Không liệt kê được `{display_loc}` ({exc}).{RESET}")
            raw_fb = input(
                f"Nhập lại đường dẫn thư mục {role_label} (hoặc '..' lên cha, '/' về root, 'q' để hủy): "
            ).strip()
            if raw_fb.lower() in ("q", "quit", "exit"):
                raise KeyboardInterrupt
            if raw_fb == "/":
                current_path = ""
                fallback_path = ""
                continue
            if raw_fb == "..":
                current_path = _parent_remote_subpath(current_path)
                fallback_path = current_path
                continue
            try:
                norm_fb = _normalize_folder_input_path(raw_fb)
            except ValueError as v_exc:
                print(f"{RED}❌ {v_exc}{RESET}")
                continue
            if not norm_fb:
                continue
            fallback_path = current_path
            current_path = _join_remote_subpath(current_path, norm_fb)
            continue

        # 1. Thư mục chưa tồn tại trên remote
        if not exists:
            if not allow_create:
                print(f"{RED}❌ Thư mục `{display_loc}` không tồn tại trên remote nguồn.{RESET}")
                current_path = fallback_path
                continue

            print(f"\n{YELLOW}ℹ️  Thư mục `{display_loc}` chưa tồn tại trên remote đích.{RESET}")
            ans = input(f"Tạo mới và dùng `{display_loc}` làm thư mục {role_label}? [y/N]: ").strip().lower()
            if ans == "y" or ans == "yes":
                return current_path
            print(f"{GRAY}>>> Quay lại chọn thư mục {role_label} từ đầu (root).{RESET}")
            current_path = ""
            fallback_path = ""
            continue

        # 2. Thư mục tồn tại nhưng KHÔNG có subfolder
        if not subdirs:
            if not current_path:
                print(f"\n{YELLOW}ℹ️  Remote `{remote_with_colon}` hiện chưa có thư mục con nào tại root.{RESET}")
                if allow_create:
                    raw_root = input(
                        f"Nhập tên thư mục mới muốn tạo (hoặc Enter/'.' để dùng root `{remote_with_colon}`, 'q' để hủy): "
                    ).strip()
                    if raw_root.lower() in ("q", "quit", "exit"):
                        raise KeyboardInterrupt
                    if raw_root and raw_root != ".":
                        try:
                            norm_new = _normalize_folder_input_path(raw_root)
                        except ValueError as v_exc:
                            print(f"{RED}❌ {v_exc}{RESET}")
                            continue
                        if norm_new:
                            fallback_path = ""
                            current_path = norm_new
                            continue
                ans = input(f"Chốt chọn toàn bộ thư mục GỐC `{remote_with_colon}` làm thư mục {role_label}? [y/N]: ").strip().lower()
                if ans == "y" or ans == "yes":
                    return ""
                print(f"{GRAY}>>> Quay lại chọn thư mục {role_label} từ đầu (root).{RESET}")
                continue

            print(f"\n{CYAN_BOLD}ℹ️  Thư mục `{display_loc}` không có thư mục con.{RESET}")
            ans = input(f"Chốt chọn `{display_loc}` làm thư mục {role_label}? [y/N]: ").strip().lower()
            if ans == "y" or ans == "yes":
                return current_path
            print(f"{GRAY}>>> Quay lại chọn thư mục {role_label} từ đầu (root).{RESET}")
            current_path = ""
            fallback_path = ""
            continue

        # 3. Thư mục tồn tại và CÓ subfolder -> hiển thị menu thuần `• <tên>`
        print(f"\n{CYAN_BOLD}▸ Thư mục {role_label} hiện tại: `{display_loc}`{RESET}")
        preview = subdirs[:50]
        for d in preview:
            print(f"  {GRAY}•{RESET} {WHITE}{d}{RESET}")
        if len(subdirs) > 50:
            print(f"  {GRAY}... còn {len(subdirs) - 50} thư mục khác (nhập trực tiếp tên).{RESET}")
        print(
            f"{GRAY}  (Nhập tên folder hoặc đường dẫn nhiều cấp 'cha/con' để đi tiếp | Enter hoặc '.' = chốt thư mục hiện tại | "
            f"'..' = lên 1 cấp | '/' = về root | 'q' = hủy){RESET}"
        )

        raw = input(f"Thư mục {role_label}: ").strip()
        if raw.lower() in ("q", "quit", "exit"):
            raise KeyboardInterrupt

        if raw == "" or raw == ".":
            if not current_path:
                confirm_root = input(
                    f"Bạn có chắc muốn chọn toàn bộ thư mục GỐC `{remote_with_colon}` làm thư mục {role_label}? [y/N]: "
                ).strip().lower()
                if confirm_root == "y" or confirm_root == "yes":
                    return ""
                continue
            return current_path

        if raw == "..":
            current_path = _parent_remote_subpath(current_path)
            fallback_path = current_path
            continue

        if raw == "/":
            current_path = ""
            fallback_path = ""
            continue

        try:
            norm_input = _normalize_folder_input_path(raw)
        except ValueError as v_exc:
            print(f"{RED}❌ {v_exc}{RESET}")
            continue
        if not norm_input:
            continue

        # Nhập 1 tên folder duy nhất (không có '/'): đối chiếu trực tiếp với danh sách con (không chấp nhận index)
        if "/" not in norm_input:
            if norm_input in subdirs:
                fallback_path = current_path
                current_path = _join_remote_subpath(current_path, norm_input)
                continue
            ci_matches = [d for d in subdirs if d.lower() == norm_input.lower()]
            if len(ci_matches) == 1:
                print(f"{GRAY}  → Khớp thư mục: '{ci_matches[0]}'{RESET}")
                fallback_path = current_path
                current_path = _join_remote_subpath(current_path, ci_matches[0])
                continue
            if not allow_create:
                print(
                    f"{RED}❌ Không tìm thấy thư mục '{norm_input}' trong `{display_loc}` "
                    f"(vui lòng nhập đúng tên thư mục, không dùng số thứ tự).{RESET}"
                )
                continue
            fallback_path = current_path
            current_path = _join_remote_subpath(current_path, norm_input)
            continue

        # Nhập nhiều cấp 'a/b' trực tiếp: chuyển thẳng tới đường dẫn đích và kiểm tra 1 lần
        fallback_path = current_path
        current_path = _join_remote_subpath(current_path, norm_input)


def _prompt_folder_placement(src_remote: str, src_path: str, dst_remote: str, dst_path: str) -> str:
    keep_dst = resolve_effective_dest_path(src_path, dst_path, "keep-dir")
    flat_dst = resolve_effective_dest_path(src_path, dst_path, "into-dest")
    print(f"\n{CYAN_BOLD}▸ Cách đặt thư mục nguồn tại đích:{RESET}")
    print(f"  [1] Giữ nguyên tên thư mục nguồn : {WHITE}{format_remote_spec(dst_remote, keep_dst)}/...{RESET}")
    print(f"  [2] Đổ nội dung trực tiếp vào đích: {WHITE}{format_remote_spec(dst_remote, flat_dst)}/...{RESET}")
    while True:
        choice = input("Chọn cách đặt thư mục đích [1/2, Enter=1, 'q' để hủy]: ").strip().lower()
        if choice in ("q", "quit", "exit"):
            raise KeyboardInterrupt
        if not choice or choice == "1":
            return "keep-dir"
        if choice == "2":
            return "into-dest"
        print(f"{RED}Vui lòng nhập 1 hoặc 2.{RESET}")


def get_source_size(
    rclone_exe: str,
    src_spec: str,
    *,
    skip_shortcuts: bool = False,
) -> dict[str, int] | None:
    """Trả về `{'count': int, 'bytes': int, 'sizeless': int}` hoặc `None` nếu không lấy được."""
    args = ["size", src_spec, "--json"]
    if skip_shortcuts:
        args.append("--drive-skip-shortcuts")
    try:
        proc = _run_rclone_capture(rclone_exe, args, timeout_sec=120)
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        data = json.loads(proc.stdout)
        if not isinstance(data, dict):
            return None
        return {
            "count": int(data.get("count") or 0),
            "bytes": int(data.get("bytes") or 0),
            "sizeless": int(data.get("sizeless") or 0),
        }
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError, ValueError):
        return None


def get_remote_about(rclone_exe: str, remote_with_colon: str) -> dict[str, int | None] | None:
    """Trả về thông tin dung lượng (`total`, `used`, `free`, `trashed`) từ `rclone about --json`."""
    try:
        proc = _run_rclone_capture(rclone_exe, ["about", remote_with_colon, "--json"], timeout_sec=30)
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        data = json.loads(proc.stdout)
        if not isinstance(data, dict):
            return None
        def _opt_int(key: str) -> int | None:
            v = data.get(key)
            return int(v) if isinstance(v, (int, float)) else None
        return {
            "total": _opt_int("total"),
            "used": _opt_int("used"),
            "free": _opt_int("free"),
            "trashed": _opt_int("trashed"),
        }
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError, ValueError):
        return None


def build_copy_command(
    rclone_exe: str,
    src_spec: str,
    dst_spec: str,
    *,
    dry_run: bool = False,
    copy_shortcut_content: bool = False,
    skip_shortcuts: bool = False,
    stop_on_limit: bool = True,
    max_transfer: str | None = None,
    fast_list: bool = False,
) -> list[str]:
    """Xây dựng argument list an toàn (`shell=False`) cho `rclone copy` Server-side."""
    cmd = [
        rclone_exe,
        "copy",
        src_spec,
        dst_spec,
        "--server-side-across-configs",
        "--create-empty-src-dirs",
        "--use-json-log",
        "--log-level",
        "INFO",
        "--stats",
        "1s",
    ]
    if stop_on_limit:
        cmd.append("--drive-stop-on-upload-limit")
    if dry_run:
        cmd.append("--dry-run")
    if copy_shortcut_content:
        cmd.append("--drive-copy-shortcut-content")
    if skip_shortcuts:
        cmd.append("--drive-skip-shortcuts")
    if max_transfer:
        cmd.extend(["--max-transfer", max_transfer])
    if fast_list:
        cmd.append("--fast-list")
    return cmd


def build_check_command(
    rclone_exe: str,
    src_spec: str,
    dst_spec: str,
    *,
    skip_shortcuts: bool = False,
    fast_list: bool = False,
) -> list[str]:
    """Xây dựng argument list cho `rclone check --one-way`."""
    cmd = [
        rclone_exe,
        "check",
        src_spec,
        dst_spec,
        "--one-way",
        "--use-json-log",
        "--log-level",
        "INFO",
    ]
    if skip_shortcuts:
        cmd.append("--drive-skip-shortcuts")
    if fast_list:
        cmd.append("--fast-list")
    return cmd


def _classify_message_markers(msg_lower: str, state: CopyMonitorState) -> None:
    if any(m in msg_lower for m in _QUOTA_ERROR_MARKERS):
        state.quota_limit_hit = True
    if any(m in msg_lower for m in _AUTH_ERROR_MARKERS):
        state.auth_expired = True
    if any(m in msg_lower for m in _COPY_BLOCKED_MARKERS):
        state.copy_blocked_count += 1
    if "duplicate object found" in msg_lower:
        state.duplicate_warnings += 1


def process_rclone_json_line(
    raw_line: str,
    state: CopyMonitorState,
    *,
    dry_run: bool = False,
) -> dict[str, Any] | None:
    """
    Phân tích 1 dòng log JSON từ stderr của `rclone copy`.
    Trả về dict JSON nếu hợp lệ (để renderer hiển thị progress), ngược lại trả `None`.
    """
    line = (raw_line or "").strip()
    if not line:
        return None
    if not line.startswith("{"):
        if len(state.non_json_lines) < 20:
            state.non_json_lines.append(line)
        _classify_message_markers(line.lower(), state)
        return None

    try:
        entry = json.loads(line)
    except json.JSONDecodeError:
        if len(state.non_json_lines) < 20:
            state.non_json_lines.append(line)
        _classify_message_markers(line.lower(), state)
        return None

    if not isinstance(entry, dict):
        return None

    level = str(entry.get("level") or "").lower()
    msg = str(entry.get("msg") or "")
    msg_lower = msg.lower()
    obj_name = str(entry.get("object") or "")
    size_val = entry.get("size")
    size_int = int(size_val) if isinstance(size_val, (int, float)) and size_val >= 0 else 0

    _classify_message_markers(msg_lower, state)

    if dry_run and str(entry.get("skipped") or "").lower() == "copy":
        state.dry_run_skipped_files += 1
    elif not dry_run:
        if "copied (server-side copy)" in msg_lower:
            state.server_side_files += 1
            state.server_side_bytes += size_int
        elif "copied (new)" in msg_lower or "copied (replaced existing)" in msg_lower:
            state.local_fallback_files += 1
            state.local_fallback_detected = True
            if not state.first_fallback_object and obj_name:
                state.first_fallback_object = obj_name

    if level in ("error", "critical"):
        detail = f"{obj_name}: {msg}" if obj_name and msg else (msg or obj_name)
        state.add_error(detail)

    stats = entry.get("stats")
    if isinstance(stats, dict):
        state.latest_stats = stats
        if not dry_run:
            transfers = int(stats.get("transfers") or 0)
            ss_copies = int(stats.get("serverSideCopies") or 0)
            if transfers > ss_copies:
                state.local_fallback_detected = True

    return entry


def terminate_process_safely(proc: subprocess.Popen, timeout_sec: float = 3.0) -> None:
    """Dừng tiến trình con rclone gọn gàng trước khi ép buộc kill."""
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=timeout_sec)
        return
    except subprocess.TimeoutExpired:
        pass
    except Exception:
        pass
    try:
        proc.kill()
        proc.wait(timeout=timeout_sec)
    except Exception:
        pass


def _render_progress_line(stats: dict[str, Any], *, is_tty: bool, dry_run: bool) -> str:
    transfers = int(stats.get("transfers") or 0)
    total_transfers = int(stats.get("totalTransfers") or 0)
    ss_copies = int(stats.get("serverSideCopies") or 0)
    done_bytes = int(stats.get("bytes") or 0)
    total_bytes = int(stats.get("totalBytes") or 0)
    errors = int(stats.get("errors") or 0)
    eta_txt = format_eta(stats.get("eta"))

    pct = (done_bytes / total_bytes * 100.0) if total_bytes > 0 else (
        (transfers / total_transfers * 100.0) if total_transfers > 0 else 0.0
    )
    mode_tag = "DRY-RUN" if dry_run else f"server-side:{ss_copies}"
    text = (
        f"[Progress] {transfers}/{total_transfers} files | "
        f"{format_bytes(done_bytes)} / {format_bytes(total_bytes)} ({pct:.1f}%) | "
        f"{mode_tag} | lỗi:{errors} | ETA:{eta_txt}"
    )
    if is_tty:
        return f"\r\033[K{text}"
    return text


def run_copy_with_monitoring(
    cmd: list[str],
    *,
    dry_run: bool = False,
    allow_local_fallback: bool = False,
    log_file: str | None = None,
    verbose: bool = False,
    popen_factory: Callable[..., subprocess.Popen] = subprocess.Popen,
) -> tuple[int, CopyMonitorState, bool]:
    """
    Chạy `rclone copy` với giám sát JSON log thời gian thực.
    Trả về `(exit_code, state, aborted_for_fallback)`.
    """
    state = CopyMonitorState()
    aborted_for_fallback = False
    is_tty = bool(sys.stdout is not None and getattr(sys.stdout, "isatty", lambda: False)())
    wrote_tty_line = False

    log_handle = None
    if log_file:
        lp = Path(log_file).expanduser()
        lp.parent.mkdir(parents=True, exist_ok=True)
        log_handle = lp.open("a", encoding="utf-8", newline="\n")
        log_handle.write(f"# mod gdrive backup-data started at {datetime.now().isoformat(timespec='seconds')}\n")

    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if sys.platform.startswith("win") else 0
    proc = popen_factory(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
        bufsize=1,
        creationflags=creationflags,
    )

    try:
        if proc.stderr is not None:
            for raw_line in proc.stderr:
                if log_handle is not None:
                    log_handle.write(raw_line if raw_line.endswith("\n") else f"{raw_line}\n")
                    log_handle.flush()

                entry = process_rclone_json_line(raw_line, state, dry_run=dry_run)
                if entry is not None:
                    msg = str(entry.get("msg") or "")
                    obj = str(entry.get("object") or "")
                    level = str(entry.get("level") or "").lower()
                    if verbose and "stats" not in entry and msg:
                        if wrote_tty_line:
                            print()
                            wrote_tty_line = False
                        prefix = f"{RED}[ERR]{RESET}" if level in ("error", "critical") else f"{GRAY}[{level.upper()}]{RESET}"
                        print(f"  {prefix} {obj + ': ' if obj else ''}{msg}")
                    elif "stats" in entry and isinstance(entry["stats"], dict):
                        line_txt = _render_progress_line(entry["stats"], is_tty=is_tty, dry_run=dry_run)
                        if is_tty:
                            sys.stdout.write(line_txt)
                            sys.stdout.flush()
                            wrote_tty_line = True
                        else:
                            print(line_txt, flush=True)

                if not dry_run and not allow_local_fallback and state.local_fallback_detected:
                    aborted_for_fallback = True
                    terminate_process_safely(proc)
                    break

        rc = proc.wait(timeout=10)
    except KeyboardInterrupt:
        if wrote_tty_line:
            print()
            wrote_tty_line = False
        terminate_process_safely(proc)
        return EXIT_CANCELLED, state, False
    finally:
        if wrote_tty_line:
            print()
        if log_handle is not None:
            try:
                log_handle.close()
            except OSError:
                pass
        if proc.stderr is not None:
            try:
                proc.stderr.close()
            except OSError:
                pass

    if aborted_for_fallback:
        return EXIT_FALLBACK_ABORT, state, True
    if state.quota_limit_hit and rc != 0:
        return EXIT_QUOTA_LIMIT, state, False
    return rc, state, False


def run_post_copy_check(
    rclone_exe: str,
    src_spec: str,
    dst_spec: str,
    *,
    skip_shortcuts: bool = False,
    fast_list: bool = False,
) -> CheckResult:
    """Chạy `rclone check <src> <dst> --one-way` và tóm tắt kết quả từ JSON log."""
    cmd = build_check_command(
        rclone_exe,
        src_spec,
        dst_spec,
        skip_shortcuts=skip_shortcuts,
        fast_list=fast_list,
    )
    proc = _run_rclone_capture(rclone_exe, cmd[1:], timeout_sec=600)
    result = CheckResult(returncode=proc.returncode)

    for raw_line in (proc.stderr or "").splitlines():
        line = raw_line.strip()
        if not line.startswith("{"):
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(entry, dict):
            continue
        msg = str(entry.get("msg") or "")
        level = str(entry.get("level") or "").lower()
        m_match = re.search(r"(\d+)\s+matching files", msg)
        if m_match:
            result.matching_files = int(m_match.group(1))
        m_diff = re.search(r"(\d+)\s+differences found", msg)
        if m_diff:
            result.differences_found = int(m_diff.group(1))
        if level in ("error", "critical") and msg and len(result.error_messages) < 15:
            result.error_count += 1
            result.error_messages.append(msg)
    return result


def _normalize_noti_platform(raw: str | None) -> str | None:
    if raw is None:
        return None
    clean = raw.strip().lower()
    if not clean:
        return "ntfy"
    canonical = CHANNEL_ALIASES.get(clean)
    if canonical is None:
        supported = ", ".join(SUPPORTED_CHANNELS)
        raise ValueError(f"Kênh thông báo '{raw}' không hợp lệ. Chỉ hỗ trợ: {supported}.")
    return canonical


def parse_backup_data_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="mod gdrive backup-data",
        description=(
            "Sao lưu dữ liệu giữa 2 tài khoản Google Drive bằng rclone Server-side Copy "
            "(KHÔNG tự xóa dữ liệu gốc ở tài khoản nguồn)."
        ),
    )
    parser.add_argument(
        "src",
        nargs="?",
        default=None,
        help="Nguồn dạng `<src_remote>:<path>` (vd: `drive_a:Videos`). Bỏ trống để chạy wizard tương tác.",
    )
    parser.add_argument(
        "dst",
        nargs="?",
        default=None,
        help="Đích dạng `<dst_remote>:<path>` (vd: `drive_b:Backup`). Bỏ trống để chạy wizard tương tác.",
    )
    place_group = parser.add_mutually_exclusive_group()
    place_group.add_argument(
        "--keep-dir",
        action="store_true",
        help="Giữ nguyên tên thư mục nguồn tại đích (vd: `drive_b:Backup/Videos`).",
    )
    place_group.add_argument(
        "--into-dest",
        action="store_true",
        help="Đổ trực tiếp nội dung bên trong thư mục nguồn vào đích (vd: `drive_b:Backup`).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Chỉ mô phỏng kiểm tra đường dẫn và danh sách file, không copy dữ liệu.",
    )
    parser.add_argument(
        "--allow-local-fallback",
        action="store_true",
        help="Cho phép fallback tải về máy cục bộ rồi upload lại nếu server-side copy không khả dụng (mặc định CHẶN dừng ngay).",
    )
    shortcut_group = parser.add_mutually_exclusive_group()
    shortcut_group.add_argument(
        "--copy-shortcut-content",
        action="store_true",
        help="Sao chép nội dung thật mà Google Drive shortcut trỏ tới (thay vì chỉ copy con trỏ shortcut).",
    )
    shortcut_group.add_argument(
        "--skip-shortcuts",
        action="store_true",
        help="Bỏ qua hoàn toàn các file shortcut trên Google Drive.",
    )
    parser.add_argument(
        "--no-check",
        action="store_true",
        help="Bỏ qua bước đối chiếu `rclone check --one-way` sau khi copy.",
    )
    parser.add_argument(
        "--no-stop-on-limit",
        action="store_true",
        help="Không bật `--drive-stop-on-upload-limit` (mặc định bật để tránh retry treo khi chạm quota 750 GB/ngày).",
    )
    parser.add_argument(
        "--max-transfer",
        default=None,
        help="Giới hạn tổng dung lượng sao lưu tối đa cho 1 lần chạy (vd: `730G`, `100G`).",
    )
    parser.add_argument(
        "--fast-list",
        action="store_true",
        help="Bật `--fast-list` để liệt kê thư mục lớn nhanh hơn (tốn thêm RAM cục bộ).",
    )
    parser.add_argument(
        "--log-file",
        default=None,
        help="Ghi thêm log JSON thô của rclone ra tệp UTF-8 để tra cứu lỗi.",
    )
    parser.add_argument(
        "--noti",
        nargs="?",
        const="ntfy",
        default=None,
        help="Gửi thông báo khi hoàn tất hoặc lỗi (`ntfy`, `telegram`, `toast`; mặc định `ntfy`).",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Tự động xác nhận, không hỏi lại [y/N].",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="In chi tiết từng sự kiện file từ JSON log của rclone.",
    )
    return parser.parse_args(argv)


def _send_notification_safe(platform: str | None, title: str, message: str) -> None:
    if not platform:
        return
    try:
        notifier = get_notifier(platform)
        notifier.send_message(message, title=title)
    except Exception as exc:
        print(f"{YELLOW}⚠️  Không thể gửi thông báo qua '{platform}': {exc}{RESET}")


def _print_final_checklist(dst_spec: str, src_spec: str, *, sizeless: int, has_shortcuts_note: bool) -> None:
    print(f"\n{CYAN_BOLD}📋 BƯỚC TIẾP THEO (XÁC MINH THỦ CÔNG TRƯỚC KHI GIẢI PHÓNG DUNG LƯỢNG):{RESET}")
    print(f"  1. Mở Google Drive tài khoản đích (`{dst_spec}`): kiểm tra đủ file, mở xem bình thường và Owner là tài khoản đích.")
    if sizeless > 0 or has_shortcuts_note:
        print(
            f"  2. Kiểm tra riêng các tệp Google Docs/Sheets/Slides (phát hiện {sizeless} tệp không có kích thước byte chuẩn) "
            "và các shortcut (nếu có)."
        )
        print(f"  3. Chỉ sau khi chắc chắn 100%, xóa thư mục gốc (`{src_spec}`) trên tài khoản nguồn và DỌN THÙNG RÁC (Trash) để giải phóng dung lượng.")
    else:
        print(f"  2. Kiểm tra riêng Google Docs/Sheets/Slides hoặc shortcut nếu có trong thư mục nguồn.")
        print(f"  3. Chỉ sau khi chắc chắn 100%, xóa thư mục gốc (`{src_spec}`) trên tài khoản nguồn và DỌN THÙNG RÁC (Trash) để giải phóng dung lượng.")
    print()


def _print_diagnostic_for_failure(
    state: CopyMonitorState,
    *,
    src_remote: str,
    dst_remote: str,
    aborted_for_fallback: bool,
) -> None:
    if aborted_for_fallback:
        print()
        print(f"{RED_BOLD}{'=' * 74}{RESET}")
        print(f"{RED_BOLD}🛑 ĐÃ DỪNG NGAY: PHÁT HIỆN RCLONE FALLBACK SANG COPY QUA MÁY CỤC BỘ{RESET}")
        print(f"{GRAY}{'-' * 74}{RESET}")
        if state.first_fallback_object:
            print(f"  • Tệp đầu tiên bị fallback : {WHITE}{state.first_fallback_object}{RESET}")
        print(f"  • Đã server-side copy      : {state.server_side_files} tệp ({format_bytes(state.server_side_bytes)})")
        print("  • Nguyên nhân thường gặp   :")
        print(f"      1. Thư mục nguồn trên `{src_remote}` chưa Share quyền Viewer cho tài khoản `{dst_remote}`.")
        print("      2. Tệp trên nguồn bị bật chặn tải/sao chép (`copyRequiresWriterPermission`) hoặc thuộc owner khác.")
        print("      3. Hai remote đang dùng sai OAuth Client hoặc khác cấu hình quyền.")
        print(f"{YELLOW}  💡 Hãy kiểm tra lại quyền chia sẻ rồi chạy lại lệnh (các tệp đã copy sẽ tự bỏ qua).{RESET}")
        print(f"{YELLOW}     Nếu thật sự muốn tải về máy rồi upload lên đích, thêm cờ `--allow-local-fallback`.{RESET}")
        print(f"{RED_BOLD}{'=' * 74}{RESET}\n")
        return

    if state.quota_limit_hit:
        print(f"\n{YELLOW}⚠️  Đã chạm giới hạn upload/copy hàng ngày của Google Drive (~750 GB/ngày).{RESET}")
        print(f"{GRAY}   Chạy lại đúng lệnh này sau khi quota reset (sau ~24h) để tiếp tục các tệp còn lại.{RESET}")
    if state.auth_expired:
        print(f"\n{YELLOW}⚠️  Token OAuth có vẻ đã hết hạn (chế độ Google Auth Testing hết hạn sau 7 ngày).{RESET}")
        print(f"{GRAY}   Hãy làm mới bằng: `rclone config reconnect {src_remote}` và/hoặc `rclone config reconnect {dst_remote}`.{RESET}")
    if state.copy_blocked_count > 0:
        print(f"\n{YELLOW}⚠️  Có {state.copy_blocked_count} lỗi quyền sao chép (`copyRequiresWriterPermission` hoặc thiếu quyền Share Viewer).{RESET}")
    if state.error_messages:
        print(f"\n{RED}Chi tiết lỗi từ rclone (tối đa 5 dòng đầu):{RESET}")
        for err in state.error_messages[:5]:
            print(f"  - {err}")
    elif state.non_json_lines:
        print(f"\n{RED}Thông báo từ rclone:{RESET}")
        for line in state.non_json_lines[:5]:
            print(f"  - {line}")


def _resolve_interactive_session(rclone_exe: str, args: argparse.Namespace) -> tuple[RemoteInfo, str, RemoteInfo, str, str]:
    remotes = inspect_drive_remotes(rclone_exe)
    while len(remotes) < 2:
        _print_dual_account_setup_hint()
        print(f"Hiện phát hiện {len(remotes)} remote Google Drive: {', '.join(r.name for r in remotes) or '(chưa có)'}")
        choice = input("Bạn có muốn mở `rclone config` ngay bây giờ để thêm remote? [y/N]: ").strip().lower()
        if choice not in ("y", "yes"):
            raise ModCLIError(
                title="Chưa đủ 2 remote Google Drive",
                reason="Cần cấu hình ít nhất 2 remote loại `drive` trong rclone để chạy `mod gdrive backup-data`.",
                suggestion="Chạy `rclone config` (hoặc xem `mod gdrive guide`) rồi chạy lại `mod gdrive backup-data`.",
            )
        subprocess.run([rclone_exe, "config"], shell=False)
        remotes = inspect_drive_remotes(rclone_exe)

    defaults = load_backup_defaults()
    src_info = _prompt_select_remote(
        "▸ Chọn remote NGUỒN (tài khoản A — khuyến nghị chọn tài khoản có quyền hạn read-only):",
        remotes,
        default_name=defaults.get("src_remote", ""),
    )
    dst_info = _prompt_select_remote(
        "▸ Chọn remote ĐÍCH (tài khoản B — khuyến nghị chọn tài khoản có quyền hạn full access):",
        remotes,
        default_name=defaults.get("dst_remote", ""),
        exclude_name=src_info.name,
    )
    if src_info.name.lower() != dst_info.name.lower():
        save_backup_defaults(src_info.name, dst_info.name)

    src_path = _prompt_select_folder(rclone_exe, src_info.name, "NGUỒN", allow_create=False)
    dst_path = _prompt_select_folder(rclone_exe, dst_info.name, "ĐÍCH", allow_create=True)

    if args.keep_dir:
        placement = "keep-dir"
    elif args.into_dest:
        placement = "into-dest"
    elif src_path:
        placement = _prompt_folder_placement(src_info.name, src_path, dst_info.name, dst_path)
    else:
        placement = "into-dest"

    return src_info, src_path, dst_info, dst_path, placement


def _resolve_direct_session(
    rclone_exe: str,
    args: argparse.Namespace,
) -> tuple[RemoteInfo, str, RemoteInfo, str, str]:
    src_remote, src_path = parse_remote_path(args.src)
    dst_remote, dst_path = parse_remote_path(args.dst)

    all_remotes = list_all_remote_names(rclone_exe)
    for label, r_name in (("nguồn", src_remote), ("đích", dst_remote)):
        if r_name not in all_remotes:
            available = ", ".join(sorted(all_remotes.keys())) or "(chưa có remote nào)"
            raise ModCLIError(
                title=f"Không tìm thấy remote {label} '{r_name}'",
                reason=f"Remote `{r_name}` chưa tồn tại trong cấu hình rclone.",
                suggestion=f"Các remote hiện có: {available}. Chạy `rclone config` hoặc `mod gdrive guide` để tạo remote.",
            )
        btype = all_remotes[r_name]
        if btype not in ("drive", "unknown"):
            raise ModCLIError(
                title=f"Remote {label} '{r_name}' không phải Google Drive",
                reason=f"Remote `{r_name}` có loại backend `{btype}`, trong khi `backup-data` chỉ hỗ trợ `drive`.",
                suggestion="Vui lòng chọn 2 remote có type `drive`.",
            )

    drive_info_map = {info.name.lower(): info for info in inspect_drive_remotes(rclone_exe)}
    src_info = drive_info_map.get(src_remote.lower()) or RemoteInfo(name=src_remote, backend_type="drive")
    dst_info = drive_info_map.get(dst_remote.lower()) or RemoteInfo(name=dst_remote, backend_type="drive")

    if args.keep_dir:
        placement = "keep-dir"
    else:
        placement = "into-dest"
    return src_info, src_path, dst_info, dst_path, placement


def run_backup_data(argv: list[str]) -> int:
    try:
        args = parse_backup_data_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else EXIT_ERROR

    try:
        noti_platform = _normalize_noti_platform(args.noti)
    except ValueError as exc:
        print(f"{RED}❌ {exc}{RESET}")
        return EXIT_ERROR

    if bool(args.src) != bool(args.dst):
        print(f"{RED}❌ Lỗi: Cần truyền đủ cả `<src_remote:path>` và `<dst_remote:path>`, hoặc bỏ trống cả hai để dùng chế độ tương tác.{RESET}")
        print(f"{YELLOW}💡 Cú pháp: mod gdrive backup-data [<src_remote:path> <dst_remote:path>] [flags]{RESET}")
        return EXIT_ERROR

    rclone_exe = resolve_rclone_exe()

    try:
        if args.src and args.dst:
            src_info, src_path, dst_info, dst_path, placement = _resolve_direct_session(rclone_exe, args)
        else:
            src_info, src_path, dst_info, dst_path, placement = _resolve_interactive_session(rclone_exe, args)
    except ValueError as exc:
        print(f"{RED}❌ {exc}{RESET}")
        return EXIT_ERROR
    except KeyboardInterrupt:
        print(f"\n{GRAY}>>> Đã hủy thao tác.{RESET}")
        return EXIT_CANCELLED

    try:
        effective_dst_path = resolve_effective_dest_path(src_path, dst_path, placement)
    except ValueError as exc:
        print(f"{RED}❌ {exc}{RESET}")
        return EXIT_ERROR

    path_errors, path_warnings = validate_transfer_paths(src_info.name, src_path, dst_info.name, effective_dst_path)
    if path_errors:
        for err in path_errors:
            print(f"{RED}❌ {err}{RESET}")
        return EXIT_ERROR

    src_spec = format_remote_spec(src_info.name, src_path)
    dst_spec = format_remote_spec(dst_info.name, effective_dst_path)

    # Preflight metadata warnings
    preflight_warnings = list(path_warnings)
    if src_info.scope == "drive":
        preflight_warnings.append(
            f"Remote nguồn `{src_info.name}` đang dùng scope `drive` (full access) thay vì `drive.readonly` — hãy kiểm tra kỹ trước khi chạy."
        )
    if src_info.has_custom_client_id is False or dst_info.has_custom_client_id is False:
        preflight_warnings.append(
            "Một hoặc cả hai remote chưa cấu hình `client_id` riêng (OAuth Client dùng chung của rclone đang bị ngừng trong 2026 & tốc độ chậm)."
        )
    if dst_info.scope == "drive.readonly":
        print(f"{RED}❌ Remote đích `{dst_info.name}` đang ở chế độ `drive.readonly` — không thể ghi dữ liệu đích!{RESET}")
        return EXIT_ERROR

    # Preflight size & quota
    print(f"\n{CYAN_BOLD}▸ Đang kiểm tra dung lượng nguồn & đích...{RESET}")
    size_info = get_source_size(rclone_exe, src_spec, skip_shortcuts=args.skip_shortcuts)
    about_info = get_remote_about(rclone_exe, dst_info.name)

    src_bytes = size_info["bytes"] if size_info else None
    src_count = size_info["count"] if size_info else None
    sizeless_count = size_info["sizeless"] if size_info else 0
    dst_free = about_info.get("free") if about_info else None

    if sizeless_count > 0:
        preflight_warnings.append(
            f"Phát hiện {sizeless_count} tệp không có kích thước byte chuẩn (Google Docs/Sheets/Slides) — cần kiểm tra thủ công sau khi copy."
        )

    insufficient_space = (
        src_bytes is not None
        and dst_free is not None
        and src_bytes > dst_free
    )

    # Preview Plan
    print()
    print(f"{CYAN_BOLD}{'=' * 74}{RESET}")
    print(f"{CYAN_BOLD}☁️  KẾ HOẠCH SAO LƯU DỮ LIỆU GOOGLE DRIVE (SERVER-SIDE COPY){RESET}")
    print(f"{GRAY}{'-' * 74}{RESET}")
    print(f"  • Chế độ          : {YELLOW + 'DRY-RUN (chỉ mô phỏng, không thay đổi dữ liệu)' if args.dry_run else GREEN_BOLD + 'COPY THẬT (Server-side across configs)'}{RESET}")
    print(f"  • Nguồn (A)       : {WHITE}{src_spec}{RESET} {_format_remote_badges(src_info)}")
    print(f"  • Đích thực tế (B): {WHITE}{dst_spec}{RESET} {_format_remote_badges(dst_info)}")
    if size_info is not None:
        print(f"  • Quy mô nguồn    : {WHITE}{src_count:,} tệp · {format_bytes(src_bytes)}{RESET}" + (f" ({sizeless_count} tệp native/sizeless)" if sizeless_count else ""))
    else:
        print(f"  • Quy mô nguồn    : {GRAY}Không lấy được từ `rclone size`{RESET}")
    if dst_free is not None:
        free_color = RED_BOLD if insufficient_space else GREEN
        print(f"  • Trống trên đích : {free_color}{format_bytes(dst_free)}{RESET}")
    else:
        print(f"  • Trống trên đích : {GRAY}Không xác định được từ `rclone about`{RESET}")
    print(f"  • Fallback local  : {YELLOW + 'CHO PHÉP (--allow-local-fallback)' if args.allow_local_fallback else GREEN + 'CHẶN DỪNG NGAY (strict server-side)'}{RESET}")
    print(f"  • Quota guard     : {GREEN + 'BẬT (--drive-stop-on-upload-limit)' if not args.no_stop_on_limit else YELLOW + 'TẮT'}{RESET}" + (f" · max-transfer={args.max_transfer}" if args.max_transfer else ""))
    if args.copy_shortcut_content:
        print(f"  • Shortcuts       : {WHITE}Copy nội dung thật (`--drive-copy-shortcut-content`){RESET}")
    elif args.skip_shortcuts:
        print(f"  • Shortcuts       : {WHITE}Bỏ qua (`--drive-skip-shortcuts`){RESET}")
    else:
        print(f"  • Shortcuts       : {GRAY}Mặc định (chỉ copy con trỏ shortcut — vẫn trỏ về nguồn){RESET}")
    print(f"  • Kiểm chứng sau  : {GRAY + 'Bỏ qua (--no-check)' if (args.no_check or args.dry_run) else GREEN + 'BẬT (`rclone check --one-way`)'}{RESET}")
    print(f"  • An toàn nguồn   : {GREEN_BOLD}KHÔNG xóa dữ liệu gốc trên `{src_info.name}`{RESET} (bạn tự xóa & dọn Trash sau khi kiểm tra).")
    print(f"  • Điều kiện Share : Đảm bảo `{src_spec}` đã Share quyền Viewer cho `{dst_info.name}` (không chặn sao chép).")
    if preflight_warnings:
        print(f"{GRAY}{'-' * 74}{RESET}")
        for w in preflight_warnings:
            print(f"  {YELLOW}⚠️  {w}{RESET}")
    print(f"{CYAN_BOLD}{'=' * 74}{RESET}")

    if insufficient_space:
        print(
            f"\n{RED_BOLD}❌ Không đủ dung lượng trống trên đích `{dst_info.name}` "
            f"(cần {format_bytes(src_bytes)}, còn trống {format_bytes(dst_free)}).{RESET}"
        )
        return EXIT_ERROR

    if not args.dry_run and not args.yes:
        try:
            confirm = input("\nXác nhận bắt đầu sao lưu dữ liệu? [y/N]: ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print(f"\n{GRAY}>>> Đã hủy thao tác.{RESET}")
            return EXIT_CANCELLED
        if confirm not in ("y", "yes"):
            print(f"{GRAY}>>> Đã hủy thao tác.{RESET}")
            return EXIT_OK

    copy_cmd = build_copy_command(
        rclone_exe,
        src_spec,
        dst_spec,
        dry_run=args.dry_run,
        copy_shortcut_content=args.copy_shortcut_content,
        skip_shortcuts=args.skip_shortcuts,
        stop_on_limit=not args.no_stop_on_limit,
        max_transfer=args.max_transfer,
        fast_list=args.fast_list,
    )

    print(f"\n{CYAN_BOLD}▸ Bắt đầu {'mô phỏng (dry-run)' if args.dry_run else 'Server-side Copy'}...{RESET}")
    print(f"{GRAY}  Nhấn Ctrl+C bất kỳ lúc nào để dừng an toàn (chạy lại sẽ tự tiếp tục các tệp còn lại).{RESET}")

    rc, state, aborted_for_fallback = run_copy_with_monitoring(
        copy_cmd,
        dry_run=args.dry_run,
        allow_local_fallback=args.allow_local_fallback,
        log_file=args.log_file,
        verbose=args.verbose,
    )

    if rc == EXIT_CANCELLED:
        print(f"\n{YELLOW}>>> Đã hủy bởi người dùng (Ctrl+C). Chạy lại cùng lệnh để tiếp tục các tệp còn thiếu.{RESET}")
        return EXIT_CANCELLED

    if rc != EXIT_OK:
        _print_diagnostic_for_failure(
            state,
            src_remote=src_info.name,
            dst_remote=dst_info.name,
            aborted_for_fallback=aborted_for_fallback,
        )
        reason = (
            "Phát hiện fallback local copy (đã dừng ngay)."
            if aborted_for_fallback
            else ("Chạm giới hạn quota Google Drive." if rc == EXIT_QUOTA_LIMIT else f"rclone thoát với mã lỗi {rc}.")
        )
        _send_notification_safe(
            noti_platform,
            "Mod CLI - GDrive backup-data dừng sớm",
            f"Nguồn: {src_spec}\nĐích: {dst_spec}\nTrạng thái: {reason}",
        )
        return rc

    if args.dry_run:
        print(f"\n{GREEN_BOLD}✅ DRY-RUN HOÀN TẤT — không có dữ liệu nào bị thay đổi trên đích.{RESET}")
        print(f"   • Số tệp sẽ được copy : {WHITE}{state.dry_run_skipped_files:,}{RESET}")
        if state.duplicate_warnings > 0:
            print(f"   • {YELLOW}Cảnh báo trùng tên    : {state.duplicate_warnings} (gợi ý kiểm tra `rclone dedupe --dry-run \"{src_spec}\"`){RESET}")
        print(f"{GRAY}💡 Khi đã kiểm tra đúng đường dẫn, bỏ cờ `--dry-run` để chạy thật.{RESET}\n")
        return EXIT_OK

    # Tóm tắt pha copy
    print(f"\n{GREEN_BOLD}✅ PHA COPY HOÀN TẤT!{RESET}")
    print(f"   • Server-side copy : {WHITE}{state.server_side_files:,} tệp ({format_bytes(state.server_side_bytes)}){RESET}")
    if state.local_fallback_files > 0:
        print(f"   • {YELLOW}Local fallback     : {state.local_fallback_files:,} tệp (cho phép do `--allow-local-fallback`){RESET}")
    if state.duplicate_warnings > 0:
        print(f"   • {YELLOW}Cảnh báo trùng tên : {state.duplicate_warnings} (nên kiểm tra `rclone dedupe --dry-run \"{src_spec}\"`){RESET}")

    check_summary = "Đã bỏ qua (--no-check)"
    final_rc = EXIT_OK
    if not args.no_check:
        print(f"\n{CYAN_BOLD}▸ Đang kiểm chứng tính toàn vẹn (`rclone check --one-way`)...{RESET}")
        chk = run_post_copy_check(
            rclone_exe,
            src_spec,
            dst_spec,
            skip_shortcuts=args.skip_shortcuts,
            fast_list=args.fast_list,
        )
        if chk.returncode == 0:
            check_summary = f"OK ({chk.matching_files} tệp khớp, {chk.differences_found} khác biệt)"
            print(f"   {GREEN}✔ {check_summary}{RESET}")
        else:
            check_summary = f"PHÁT HIỆN KHÁC BIỆT ({chk.matching_files} khớp, {chk.differences_found} khác biệt, {chk.error_count} lỗi)"
            print(f"   {YELLOW}⚠️  {check_summary}{RESET}")
            for err in chk.error_messages[:5]:
                print(f"      - {err}")
            if sizeless_count > 0:
                print(
                    f"   {GRAY}Lưu ý: Nguồn có {sizeless_count} tệp Google Docs/Sheets/Slides (sizeless) — "
                    f"sai khác có thể đến từ tệp native không có checksum chuẩn.{RESET}"
                )
            final_rc = EXIT_ERROR

    _print_final_checklist(
        dst_spec,
        src_spec,
        sizeless=sizeless_count,
        has_shortcuts_note=(not args.copy_shortcut_content and not args.skip_shortcuts),
    )

    _send_notification_safe(
        noti_platform,
        "Mod CLI - GDrive backup-data hoàn tất",
        (
            f"Nguồn: {src_spec}\n"
            f"Đích: {dst_spec}\n"
            f"Server-side copy: {state.server_side_files} tệp ({format_bytes(state.server_side_bytes)})\n"
            f"Check: {check_summary}\n"
            "Lưu ý: Dữ liệu gốc ở nguồn CHƯA bị xóa."
        ),
    )
    return final_rc


def main(argv: list[str] | None = None) -> int:
    raw = sys.argv[1:] if argv is None else list(argv)
    try:
        return run_backup_data(raw)
    except KeyboardInterrupt:
        print(f"\n{YELLOW}>>> Đã hủy bởi người dùng (KeyboardInterrupt).{RESET}")
        return EXIT_CANCELLED


if __name__ == "__main__":
    sys.exit(main())
