"""
setup_cmd.py - Logic cho lệnh `mod monitor setup`:
- Chạy lần đầu: giải thích mục đích, cho user chọn thư mục lưu `mod_monitor.db`, khởi tạo & kiểm thử DB rồi kích hoạt monitor.
- Chạy lần 2 trở đi: kiểm tra tệp monitor còn tồn tại, quyền đọc/ghi và tính toàn vẹn SQLite (kèm menu khôi phục nếu lỗi).
"""

from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import sys

if sys.platform.startswith("win"):
    os.system("")

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
if hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

_SRC_DIR = Path(__file__).resolve().parents[2]
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from configs.version import __version__  # noqa: E402
from features.monitor.config import (  # noqa: E402
    DEFAULT_DB_FILENAME,
    get_default_monitor_dir,
    get_monitor_config_path,
    load_monitor_config,
    save_monitor_config,
)
from features.monitor.store import check_monitor_health, init_monitor_db  # noqa: E402
from utils.errors import ModCLIError  # noqa: E402

CYAN_BOLD = "\033[96;1m"
GREEN = "\033[92m"
GREEN_BOLD = "\033[92;1m"
YELLOW = "\033[93m"
RED_BOLD = "\033[91;1m"
WHITE = "\033[97m"
WHITE_BOLD = "\033[97;1m"
GRAY = "\033[90m"
RESET = "\033[0m"


def _fmt_epoch_local(epoch_ms: int | None) -> str:
    if epoch_ms is None:
        return "—"
    return datetime.fromtimestamp(epoch_ms / 1000.0).astimezone().strftime("%Y-%m-%d %H:%M")


def _fmt_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def _prompt_monitor_directory() -> Path | None:
    """Hiển thị menu tương tác cho user chọn thư mục đặt file `mod_monitor.db`."""
    default_dir = get_default_monitor_dir()
    options: list[tuple[str, str, Path | None]] = [
        ("default", "Thư mục mặc định (Enter = chọn)", default_dir),
    ]
    if sys.platform.startswith("win"):
        options.append(("gui", "Mở hộp thoại chọn thư mục (Windows Explorer)", None))

    while True:
        print(f"\n{CYAN_BOLD}📁 CHỌN THƯ MỤC LƯU TỆP MONITOR (`{DEFAULT_DB_FILENAME}`){RESET}")
        print(f"{GRAY}{'─' * 74}{RESET}")
        for idx, (kind, label, path_obj) in enumerate(options, 1):
            if kind == "gui":
                print(f"  {GREEN}[{idx}]{RESET} {label}")
            else:
                exists_tag = (
                    f"{GRAY}[tồn tại]{RESET}" if path_obj and path_obj.is_dir() else f"{YELLOW}[sẽ tạo mới]{RESET}"
                )
                print(f"  {GREEN}[{idx}]{RESET} {label:<34}: {CYAN_BOLD}{path_obj}{RESET} {exists_tag}")
        print(f"  {GREEN}[*]{RESET} Hoặc nhập/dán trực tiếp đường dẫn thư mục bất kỳ (vd: D:\\ModData\\Monitor)")
        print(f"  {GREEN}[q]{RESET} Hủy thiết lập (monitor sẽ KHÔNG được kích hoạt)")
        print(f"{GRAY}{'─' * 74}{RESET}")

        try:
            raw = input(f"Chọn số (1-{len(options)}), dán đường dẫn thư mục (Enter = [1], 'q' = hủy): ").strip()
        except (KeyboardInterrupt, EOFError):
            print(f"\n{GRAY}>>> Đã hủy thiết lập monitor.{RESET}\n")
            return None

        if raw.lower() in ("q", "quit", "exit"):
            print(f"{GRAY}>>> Đã hủy thiết lập monitor.{RESET}\n")
            return None

        if not raw:
            raw = "1"

        candidate: Path | None = None
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            kind, _, opt_path = options[int(raw) - 1]
            if kind == "gui":
                from features.git_download import open_windows_folder_dialog

                picked = open_windows_folder_dialog(str(default_dir.parent), "Chọn thư mục lưu tệp mod_monitor.db")
                if not picked:
                    print(f"{YELLOW}⚠️  Bạn chưa chọn thư mục nào trong hộp thoại. Vui lòng thử lại.{RESET}")
                    continue
                candidate = Path(picked).expanduser().resolve()
            else:
                candidate = opt_path.resolve() if opt_path else default_dir.resolve()
        else:
            cleaned = raw.strip('"').strip("'")
            if not cleaned:
                print(f"{YELLOW}⚠️  Đường dẫn không được để trống.{RESET}")
                continue
            candidate = Path(cleaned).expanduser().resolve()

        if candidate.exists() and candidate.is_file():
            print(f"{RED_BOLD}❌ Đường dẫn bạn nhập là một tệp tin, vui lòng chọn THƯ MỤC.{RESET}")
            continue

        if not candidate.exists():
            print(f"{YELLOW}⚠️  Thư mục `{candidate}` hiện chưa tồn tại.{RESET}")
            try:
                ans = input("   Bạn có muốn tạo thư mục này không? [Y/n]: ").strip().lower()
            except (KeyboardInterrupt, EOFError):
                print(f"\n{GRAY}>>> Đã hủy thiết lập monitor.{RESET}\n")
                return None
            if ans in ("n", "no"):
                print(f"{GRAY}>>> Vui lòng chọn thư mục khác.{RESET}")
                continue
            try:
                candidate.mkdir(parents=True, exist_ok=True)
                print(f"{GREEN}📁 Đã tạo thư mục:{RESET} {candidate}")
            except OSError as exc:
                print(f"{RED_BOLD}❌ Không thể tạo thư mục `{candidate}`: {exc}{RESET}")
                continue

        return candidate


def _initialize_and_activate(monitor_dir: Path) -> None:
    db_path = (monitor_dir / DEFAULT_DB_FILENAME).resolve()
    try:
        health = init_monitor_db(db_path)
    except Exception as exc:
        raise ModCLIError(
            title="Không thể khởi tạo tệp monitor",
            reason=f"Khởi tạo SQLite tại `{db_path}` thất bại: {exc}",
            suggestion="Kiểm tra lại quyền ghi vào thư mục đã chọn rồi chạy lại `mod monitor setup`.",
        ) from exc

    if not health["ok"]:
        raise ModCLIError(
            title="Tệp monitor chưa vượt qua kiểm tra sức khỏe",
            reason="; ".join(health["errors"]) or "Không thể đọc/ghi vào tệp SQLite vừa tạo.",
            suggestion="Thử chọn một thư mục khác có đầy đủ quyền đọc/ghi.",
        )

    cfg_path = save_monitor_config(
        {
            "enabled": True,
            "monitor_dir": str(monitor_dir),
            "db_path": str(db_path),
            "setup_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "created_by_version": __version__,
        }
    )

    print(f"\n{GREEN_BOLD}✅ Đã thiết lập và kích hoạt Mod CLI Monitor thành công!{RESET}")
    print(f"   • Tệp dữ liệu : {CYAN_BOLD}{db_path}{RESET} ({_fmt_size(health['file_size_bytes'])})")
    print(f"   • Tệp cấu hình: {GRAY}{cfg_path}{RESET}")
    print(f"   • Thư mục xuất: {GRAY}{monitor_dir / 'reports'}{RESET} (khi chạy `mod monitor report --format ...`)")
    print(f"   • Tổng bản ghi: {health['event_count']} lượt chạy hiện có")
    print(f"\n{GRAY}💡 Từ bây giờ, mỗi lệnh `mod` sẽ được ghi nền không chặn (non-blocking) vào tệp này.")
    print(f"💡 Gõ `mod monitor report` để xem báo cáo, hoặc `mod monitor report --format html` để xuất dashboard.{RESET}\n")


def _run_first_time_setup() -> None:
    cfg_path = get_monitor_config_path()
    print()
    print(f"{CYAN_BOLD}{'=' * 74}{RESET}")
    print(f"{CYAN_BOLD}📊 THIẾT LẬP MOD CLI MONITOR (CHẠY LẦN ĐẦU){RESET}")
    print(f"{GRAY}{'-' * 74}{RESET}")
    print(f"  {WHITE}Bạn sắp bật tính năng theo dõi tần suất sử dụng các lệnh của Mod CLI.{RESET}")
    print(f"  • {WHITE_BOLD}Mục đích:{RESET} Thống kê lệnh dùng nhiều/ít, lệnh lâu không đụng đến, lệnh chưa")
    print(f"    từng dùng, tần suất dùng Mod CLI theo ngày/giờ và các cờ (flag) phổ biến.")
    print(f"  • {WHITE_BOLD}Định dạng:{RESET} Cơ sở dữ liệu SQLite (`{DEFAULT_DB_FILENAME}`, chế độ WAL an toàn).")
    print(f"  • {WHITE_BOLD}Hiệu năng:{RESET} Ghi song song ở tiến trình nền (non-blocking), không làm chậm lệnh.")
    print(f"  • {WHITE_BOLD}Riêng tư:{RESET} CHỈ lưu tên `type`, `action` và tên `flag` — KHÔNG lưu giá trị,")
    print(f"    token hay raw arguments nhạy cảm.")
    print(f"  • {WHITE_BOLD}Cấu hình:{RESET} Lưu riêng tại `{cfg_path}`.")
    print(f"{CYAN_BOLD}{'=' * 74}{RESET}")

    chosen_dir = _prompt_monitor_directory()
    if chosen_dir is None:
        sys.exit(0)
    _initialize_and_activate(chosen_dir)
    sys.exit(0)


def _run_existing_check(cfg: dict) -> None:
    cfg_path = get_monitor_config_path()
    db_path = Path(cfg["db_path"])
    monitor_dir = Path(cfg["monitor_dir"])
    enabled = bool(cfg.get("enabled", True))
    health = check_monitor_health(db_path, verify_write=True)

    print()
    print(f"{CYAN_BOLD}📊 KIỂM TRA TRẠNG THÁI MOD CLI MONITOR{RESET}")
    print(f"{GRAY}{'─' * 74}{RESET}")
    print(f"  • Tệp cấu hình : {GRAY}{cfg_path}{RESET}")
    print(f"  • Thư mục      : {WHITE}{monitor_dir}{RESET} {'[TỒN TẠI]' if health['dir_exists'] else f'{RED_BOLD}[BỊ THIẾU]{RESET}'}")
    print(f"  • Tệp SQLite   : {WHITE}{db_path}{RESET} {'[TỒN TẠI]' if health['file_exists'] else f'{RED_BOLD}[BỊ THIẾU]{RESET}'}")
    print(f"  • Trạng thái   : {f'{GREEN_BOLD}ĐANG BẬT{RESET}' if enabled else f'{YELLOW}ĐANG TẮT{RESET}'}")

    if health["ok"]:
        print(f"  • Toàn vẹn DB  : {GREEN_BOLD}OK{RESET} (schema v{health['schema_version']}, đọc/ghi bình thường)")
        print(f"  • Dung lượng   : {_fmt_size(health['file_size_bytes'])}")
        print(f"  • Tổng bản ghi : {WHITE_BOLD}{health['event_count']}{RESET} lượt chạy ({health['flag_count']} lượt flag)")
        reset_suffix = f" (gần nhất: {health['last_reset_at']})" if health.get("last_reset_at") else ""
        print(f"  • Số lần reset : {health.get('reset_count', 0)}{reset_suffix}")
        if health["event_count"] > 0:
            print(
                f"  • Thời gian    : {_fmt_epoch_local(health['first_epoch_ms'])} → {_fmt_epoch_local(health['last_epoch_ms'])}"
            )
        print(f"{GRAY}{'─' * 74}{RESET}")
        if not enabled:
            print(f"{YELLOW}⚠️  Monitor hiện đang ở trạng thái TẮT (dùng `mod monitor start` để tiếp tục).{RESET}")
            try:
                ans = input("Bạn có muốn BẬT lại monitor không? [y/N]: ").strip().lower()
            except (KeyboardInterrupt, EOFError):
                sys.exit(0)
            if ans in ("y", "yes"):
                updated = dict(cfg)
                updated["enabled"] = True
                save_monitor_config(updated)
                print(f"{GREEN_BOLD}✅ Đã bật lại Mod CLI Monitor.{RESET}\n")
                sys.exit(0)
        else:
            print(f"{GREEN_BOLD}✅ Tệp monitor còn nguyên vẹn và truy cập bình thường.{RESET}")
            print(f"{GRAY}💡 Gõ `mod monitor report` (hoặc `--format html`) để xem báo cáo, hoặc `mod monitor stop` để tạm ngưng.{RESET}\n")
        sys.exit(0)

    # Tệp monitor gặp sự cố -> hiển thị nguyên nhân và menu khôi phục
    print(f"  • Chẩn đoán    : {RED_BOLD}KHÔNG TRUY CẬP ĐƯỢC{RESET}")
    for err in health["errors"]:
        print(f"    {RED_BOLD}✖{RESET} {err}")
    print(f"{GRAY}{'─' * 74}{RESET}")
    print(f"\n{YELLOW}Chọn cách xử lý:{RESET}")
    print(f"  {GREEN}[1]{RESET} Khởi tạo lại tệp `{DEFAULT_DB_FILENAME}` tại thư mục cũ ({monitor_dir})")
    print(f"  {GREEN}[2]{RESET} Chọn thư mục khác cho tệp monitor")
    print(f"  {GREEN}[3]{RESET} Tắt monitor tạm thời (không ghi lỗi khi chạy `mod`)")
    print(f"  {GREEN}[q]{RESET} Thoát giữ nguyên cấu hình")

    try:
        choice = input("Chọn phương án (1-3 hoặc 'q'): ").strip().lower()
    except (KeyboardInterrupt, EOFError):
        print(f"\n{GRAY}>>> Đã thoát.{RESET}\n")
        sys.exit(0)

    if choice == "1":
        _initialize_and_activate(monitor_dir)
    elif choice == "2":
        new_dir = _prompt_monitor_directory()
        if new_dir is not None:
            _initialize_and_activate(new_dir)
    elif choice == "3":
        updated = dict(cfg)
        updated["enabled"] = False
        save_monitor_config(updated)
        print(f"{YELLOW}⏸️  Đã tắt Mod CLI Monitor.{RESET}\n")
    else:
        print(f"{GRAY}>>> Đã thoát giữ nguyên cấu hình hiện tại.{RESET}\n")
    sys.exit(0)


def main(argv: list[str] | None = None) -> None:
    raw = sys.argv[1:] if argv is None else list(argv)
    if raw:
        print(f"{YELLOW}ℹ️  `mod monitor setup` không nhận tham số bổ sung, bỏ qua: {' '.join(raw)}{RESET}")

    cfg_path = get_monitor_config_path()
    if not cfg_path.is_file():
        _run_first_time_setup()
        return

    cfg = load_monitor_config()
    if cfg is None:
        print(f"\n{RED_BOLD}⚠️  Tệp cấu hình `{cfg_path}` bị lỗi hoặc không hợp lệ.{RESET}")
        chosen_dir = _prompt_monitor_directory()
        if chosen_dir is None:
            sys.exit(0)
        _initialize_and_activate(chosen_dir)
        sys.exit(0)

    _run_existing_check(cfg)


if __name__ == "__main__":
    main()
