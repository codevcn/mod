"""
cli.py - Điều phối các action của `mod monitor`:
  mod monitor setup
  mod monitor start [-y | --yes]
  mod monitor stop [-y | --yes]
  mod monitor file-path
  mod monitor report [--format <txt|md|markdown|html>] [--out <path>]
  mod monitor reset
"""

from __future__ import annotations

from datetime import datetime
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

from features.monitor.analytics import build_report_data  # noqa: E402
from features.monitor.config import get_reports_dir, load_monitor_config, save_monitor_config  # noqa: E402
from features.monitor.renderers import normalize_report_format, render_report  # noqa: E402
from features.monitor import setup_cmd  # noqa: E402
from features.monitor.store import check_monitor_health, reset_monitor_data  # noqa: E402
from utils.errors import InvalidActionError, ModCLIError  # noqa: E402

SUPPORTED_ACTIONS = ("file-path", "report", "reset", "setup", "start", "stop")
_SKIP_NEXT_MONITOR_LOG = False


def consume_skip_monitor_log() -> bool:
    """Cho dispatcher biết có bỏ qua ghi log cho chính lệnh vừa chạy (vd `monitor reset`) không."""
    global _SKIP_NEXT_MONITOR_LOG
    val = _SKIP_NEXT_MONITOR_LOG
    _SKIP_NEXT_MONITOR_LOG = False
    return val

CYAN_BOLD = "\033[96;1m"
GREEN_BOLD = "\033[92;1m"
YELLOW = "\033[93m"
RED = "\033[91m"
GRAY = "\033[90m"
RESET = "\033[0m"


def _parse_report_args(args: list[str]) -> tuple[str | None, str | None]:
    usage = "mod monitor report [--format <txt|md|markdown|html>] [--out <path>]"
    fmt: str | None = None
    out_path: str | None = None
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ("--format", "-f"):
            if i + 1 >= len(args):
                print(f"{RED}❌ Lỗi: Thiếu định dạng sau cờ {arg}.{RESET}")
                print(f"{YELLOW}💡 Cú pháp: {usage}{RESET}")
                sys.exit(1)
            fmt = args[i + 1].strip()
            i += 2
        elif arg.startswith(("--format=", "-f=")):
            fmt = arg.split("=", 1)[1].strip()
            i += 1
        elif arg in ("--out", "-o"):
            if i + 1 >= len(args):
                print(f"{RED}❌ Lỗi: Thiếu đường dẫn xuất tệp sau cờ {arg}.{RESET}")
                print(f"{YELLOW}💡 Cú pháp: {usage}{RESET}")
                sys.exit(1)
            out_path = args[i + 1].strip()
            i += 2
        elif arg.startswith(("--out=", "-o=")):
            out_path = arg.split("=", 1)[1].strip()
            i += 1
        else:
            print(f"{RED}❌ Lỗi: Tham số hoặc cờ không hợp lệ '{arg}'.{RESET}")
            print(f"{YELLOW}💡 Cú pháp: {usage}{RESET}")
            sys.exit(1)
    return fmt, out_path


def _resolve_report_output_path(monitor_dir: Path, fmt: str, out_arg: str | None) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    default_name = f"mod-monitor-report-{stamp}.{fmt}"
    if not out_arg:
        return get_reports_dir(monitor_dir) / default_name

    candidate = Path(out_arg).expanduser()
    if out_arg.endswith(("/", "\\")) or (candidate.exists() and candidate.is_dir()):
        return candidate / default_name
    return candidate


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


def _parse_confirm_flag(args: list[str], usage: str) -> bool:
    skip_confirm = False
    for arg in args:
        if arg in ("-y", "--yes"):
            skip_confirm = True
        else:
            print(f"{RED}❌ Lỗi: Tham số hoặc cờ không hợp lệ '{arg}'.{RESET}")
            print(f"{YELLOW}💡 Cú pháp: {usage}{RESET}")
            sys.exit(1)
    return skip_confirm


def handle_setup(args: list[str]) -> None:
    setup_cmd.main(args)


def handle_stop(args: list[str]) -> None:
    skip_confirm = _parse_confirm_flag(args, "mod monitor stop [-y | --yes]")

    cfg = load_monitor_config()
    if cfg is None:
        raise ModCLIError(
            title="Monitor chưa được thiết lập",
            reason="Bạn chưa chạy `mod monitor setup` để tạo tệp `mod_monitor.db`.",
            suggestion="Hãy chạy `mod monitor setup` trước khi sử dụng `mod monitor stop`.",
        )

    if not bool(cfg.get("enabled", True)):
        print(f"\n{YELLOW}ℹ️  Mod CLI Monitor hiện đã ở trạng thái TẠM NGƯNG (enabled: false).{RESET}")
        print(f"{GRAY}💡 Chạy `mod monitor start` khi bạn muốn tiếp tục lưu lịch sử lệnh.{RESET}\n")
        sys.exit(0)

    db_path = Path(cfg["db_path"]).resolve()
    monitor_dir = Path(cfg["monitor_dir"]).resolve()
    health = check_monitor_health(db_path, verify_write=False)

    if not skip_confirm:
        print()
        print(f"{YELLOW}{'=' * 74}{RESET}")
        print(f"{YELLOW}⏸️  XÁC NHẬN TẠM NGƯNG LƯU LỊCH SỬ MOD CLI MONITOR{RESET}")
        print(f"{GRAY}{'-' * 74}{RESET}")
        print(f"  • Tệp dữ liệu       : {db_path}")
        if health["ok"]:
            print(f"  • Dữ liệu hiện có   : {health['event_count']} bản ghi lệnh, {health['flag_count']} lượt flag ({_fmt_size(health['file_size_bytes'])})")
        else:
            print(f"  • Trạng thái DB     : {YELLOW}Không truy cập được — vẫn có thể tạm ngưng an toàn{RESET}")
        print("  • Tác động          : Tạm ngưng ghi lịch sử cho mọi lệnh Mod CLI mới.")
        print(f"  • An toàn dữ liệu   : GIỮ NGUYÊN `mod_monitor.db` và `{get_reports_dir(monitor_dir)}`.")
        print(f"{YELLOW}{'=' * 74}{RESET}")

        try:
            confirm = input("Bạn có muốn tạm ngưng lưu lịch sử mọi lệnh Mod CLI không? [y/N]: ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print(f"\n{GRAY}>>> Đã hủy — Mod CLI Monitor vẫn tiếp tục hoạt động.{RESET}\n")
            sys.exit(0)

        if confirm not in ("y", "yes"):
            print(f"{GRAY}>>> Đã hủy — Mod CLI Monitor vẫn tiếp tục hoạt động.{RESET}\n")
            sys.exit(0)

    updated = dict(cfg)
    updated["enabled"] = False
    save_monitor_config(updated)

    print(f"\n{YELLOW}⏸️  Đã tạm ngưng Mod CLI Monitor thành công.{RESET}")
    print(f"   • Dữ liệu đã lưu được giữ nguyên tại: {GRAY}{db_path}{RESET}")
    print(f"{GRAY}💡 Chạy `mod monitor start` bất cứ lúc nào để tiếp tục lưu lịch sử lệnh.{RESET}\n")
    sys.exit(0)


def handle_start(args: list[str]) -> None:
    skip_confirm = _parse_confirm_flag(args, "mod monitor start [-y | --yes]")

    cfg = load_monitor_config()
    if cfg is None:
        raise ModCLIError(
            title="Monitor chưa được thiết lập",
            reason="Bạn chưa chạy `mod monitor setup` để tạo tệp `mod_monitor.db`.",
            suggestion="Hãy chạy `mod monitor setup` trước khi sử dụng `mod monitor start`.",
        )

    if bool(cfg.get("enabled", True)):
        print(f"\n{GREEN_BOLD}ℹ️  Mod CLI Monitor hiện đang HOẠT ĐỘNG (enabled: true).{RESET}")
        print(f"{GRAY}💡 Chạy `mod monitor stop` nếu bạn muốn tạm ngưng lưu lịch sử lệnh.{RESET}\n")
        sys.exit(0)

    db_path = Path(cfg["db_path"]).resolve()
    health = check_monitor_health(db_path, verify_write=True)
    if not health["ok"]:
        raise ModCLIError(
            title="Không thể kích hoạt lại monitor",
            reason="; ".join(health["errors"]) or f"Tệp `{db_path}` không truy cập được.",
            suggestion="Chạy `mod monitor setup` để kiểm tra và khôi phục tệp monitor trước khi chạy `mod monitor start`.",
        )

    if not skip_confirm:
        print()
        print(f"{CYAN_BOLD}{'=' * 74}{RESET}")
        print(f"{CYAN_BOLD}▶️  XÁC NHẬN TIẾP TỤC LƯU LỊCH SỬ MOD CLI MONITOR{RESET}")
        print(f"{GRAY}{'-' * 74}{RESET}")
        print(f"  • Tệp dữ liệu       : {db_path} ({_fmt_size(health['file_size_bytes'])})")
        print(f"  • Dữ liệu hiện có   : {health['event_count']} bản ghi lệnh, {health['flag_count']} lượt flag")
        print("  • Tác động          : Tiếp tục ghi nền không chặn (non-blocking) cho mọi lệnh Mod CLI.")
        print("  • Riêng tư          : Chỉ lưu tên `type`, `action` và tên `flag` (không lưu giá trị nhạy cảm).")
        print(f"{CYAN_BOLD}{'=' * 74}{RESET}")

        try:
            confirm = input("Bạn có muốn tiếp tục lưu lịch sử mọi lệnh Mod CLI không? [y/N]: ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print(f"\n{GRAY}>>> Đã hủy — Mod CLI Monitor vẫn đang tạm ngưng.{RESET}\n")
            sys.exit(0)

        if confirm not in ("y", "yes"):
            print(f"{GRAY}>>> Đã hủy — Mod CLI Monitor vẫn đang tạm ngưng.{RESET}\n")
            sys.exit(0)

    updated = dict(cfg)
    updated["enabled"] = True
    save_monitor_config(updated)

    print(f"\n{GREEN_BOLD}▶️  Đã tiếp tục kích hoạt Mod CLI Monitor thành công!{RESET}")
    print(f"   • Tệp dữ liệu : {CYAN_BOLD}{db_path}{RESET}")
    print(f"{GRAY}💡 Chạy `mod monitor stop` bất cứ lúc nào để tạm ngưng lưu lịch sử lệnh.{RESET}\n")
    sys.exit(0)


def handle_reset(args: list[str]) -> None:
    global _SKIP_NEXT_MONITOR_LOG

    if args:
        print(f"{RED}❌ Lỗi: `mod monitor reset` không nhận tham số thừa: {' '.join(args)}{RESET}")
        print(f"{YELLOW}💡 Cú pháp: mod monitor reset{RESET}")
        sys.exit(1)

    cfg = load_monitor_config()
    if cfg is None:
        raise ModCLIError(
            title="Monitor chưa được thiết lập",
            reason="Bạn chưa chạy `mod monitor setup` để tạo tệp `mod_monitor.db`.",
            suggestion="Hãy chạy `mod monitor setup` trước khi sử dụng `mod monitor reset`.",
        )

    db_path = Path(cfg["db_path"]).resolve()
    monitor_dir = Path(cfg["monitor_dir"]).resolve()
    health = check_monitor_health(db_path, verify_write=False)
    if not health["ok"]:
        raise ModCLIError(
            title="Không thể truy cập tệp monitor",
            reason="; ".join(health["errors"]) or f"Tệp `{db_path}` không truy cập được.",
            suggestion="Chạy `mod monitor setup` để kiểm tra và khôi phục tệp monitor.",
        )

    if health["event_count"] == 0 and health["flag_count"] == 0:
        _SKIP_NEXT_MONITOR_LOG = True
        print(f"\n{YELLOW}ℹ️  Cơ sở dữ liệu monitor hiện đang trống (0 bản ghi) — không cần reset.{RESET}")
        print(f"   • Số lần reset hiện tại: {health.get('reset_count', 0)}\n")
        sys.exit(0)

    current_resets = int(health.get("reset_count", 0))
    print()
    print(f"{YELLOW}{'=' * 74}{RESET}")
    print(f"{RED}⚠️  XÁC NHẬN RESET TOÀN BỘ DỮ LIỆU MOD CLI MONITOR{RESET}")
    print(f"{GRAY}{'-' * 74}{RESET}")
    print(f"  • Tệp dữ liệu       : {db_path} ({_fmt_size(health['file_size_bytes'])})")
    print(f"  • Sẽ xóa vĩnh viễn  : {health['event_count']} bản ghi lệnh, {health['flag_count']} lượt flag")
    if health["event_count"] > 0:
        print(f"  • Khoảng thời gian  : {_fmt_epoch_local(health['first_epoch_ms'])} → {_fmt_epoch_local(health['last_epoch_ms'])}")
    print(f"  • Số lần reset      : {current_resets} → sẽ tăng thành {current_resets + 1} (KHÔNG bị reset)")
    print(f"  • Thư mục reports   : Giữ nguyên ({get_reports_dir(monitor_dir)})")
    print(f"{YELLOW}{'=' * 74}{RESET}")

    try:
        confirm = input("Gõ chính xác 'RESET' để xác nhận xóa toàn bộ dữ liệu (Enter/'q' để hủy): ").strip()
    except (KeyboardInterrupt, EOFError):
        print(f"\n{GRAY}>>> Đã hủy reset dữ liệu monitor.{RESET}\n")
        sys.exit(0)

    if confirm != "RESET":
        print(f"{GRAY}>>> Không khớp 'RESET' — đã hủy, toàn bộ dữ liệu monitor được giữ nguyên.{RESET}\n")
        sys.exit(0)

    result = reset_monitor_data(db_path)
    _SKIP_NEXT_MONITOR_LOG = True
    if not result["reset"]:
        print(f"\n{YELLOW}ℹ️  Dữ liệu monitor hiện đang trống (0 bản ghi) — không tăng số lần reset.{RESET}")
        print(f"   • Số lần reset hiện tại: {result['reset_count']}\n")
        sys.exit(0)

    print(f"\n{GREEN_BOLD}✅ Đã reset toàn bộ dữ liệu Mod CLI Monitor thành công!{RESET}")
    print(f"   • Đã xóa            : {result['deleted_events']} bản ghi lệnh, {result['deleted_flags']} lượt flag")
    print(f"   • Tổng số lần reset : {CYAN_BOLD}{result['reset_count']}{RESET} (gần nhất: {result['last_reset_at']})")
    print(f"   • Dung lượng mới    : {_fmt_size(result['file_size_bytes'])}")
    print(f"   • Tệp dữ liệu       : {GRAY}{db_path}{RESET}\n")
    sys.exit(0)


def handle_file_path(args: list[str]) -> None:
    if args:
        print(f"{RED}❌ Lỗi: `mod monitor file-path` không nhận tham số thừa: {' '.join(args)}{RESET}")
        print(f"{YELLOW}💡 Cú pháp: mod monitor file-path{RESET}")
        sys.exit(1)

    cfg = load_monitor_config()
    if cfg is None:
        raise ModCLIError(
            title="Monitor chưa được thiết lập",
            reason="Bạn chưa chạy `mod monitor setup` để tạo tệp `mod_monitor.db`.",
            suggestion="Hãy chạy `mod monitor setup` trước khi tra cứu đường dẫn tệp monitor.",
        )

    db_path = Path(cfg["db_path"]).resolve()
    print(str(db_path))
    if not db_path.is_file():
        print(
            f"{YELLOW}⚠️  Lưu ý: Tệp monitor hiện chưa tồn tại trên đĩa — chạy `mod monitor setup` để kiểm tra hoặc khôi phục.{RESET}",
            file=sys.stderr,
        )
    sys.exit(0)


def handle_report(args: list[str]) -> None:
    fmt_raw, out_arg = _parse_report_args(args)

    cfg = load_monitor_config()
    if cfg is None:
        raise ModCLIError(
            title="Monitor chưa được thiết lập",
            reason="Bạn chưa chạy `mod monitor setup` để chọn thư mục lưu tệp `mod_monitor.db`.",
            suggestion="Hãy chạy `mod monitor setup` trước khi sử dụng `mod monitor report`.",
        )

    db_path = Path(cfg["db_path"])
    monitor_dir = Path(cfg["monitor_dir"])
    health = check_monitor_health(db_path, verify_write=False)
    if not health["ok"]:
        raise ModCLIError(
            title="Không thể truy cập tệp monitor",
            reason="; ".join(health["errors"]) or f"Tệp `{db_path}` không truy cập được.",
            suggestion="Chạy `mod monitor setup` để kiểm tra và khôi phục tệp monitor.",
        )

    # Xác định định dạng xuất
    resolved_fmt: str | None = None
    if fmt_raw is not None:
        try:
            resolved_fmt = normalize_report_format(fmt_raw)
        except ValueError as exc:
            raise ModCLIError(
                title="Định dạng báo cáo không hợp lệ",
                reason=str(exc),
                suggestion="Dùng một trong các định dạng: `txt`, `md`, `markdown`, `html`.",
            ) from exc
    elif out_arg is not None:
        suffix = Path(out_arg).suffix.lstrip(".").lower()
        if suffix in ("md", "markdown", "html", "txt"):
            resolved_fmt = normalize_report_format(suffix)
        else:
            resolved_fmt = "txt"

    data = build_report_data(db_path)

    # Không truyền --format và không truyền --out -> in plain text thẳng ra terminal
    if resolved_fmt is None:
        _, text_content = render_report(data, "txt")
        print(text_content, end="")
        sys.exit(0)

    # Có --format (hoặc --out) -> xuất file báo cáo UTF-8
    norm_fmt, content = render_report(data, resolved_fmt)
    target_file = _resolve_report_output_path(monitor_dir, norm_fmt, out_arg)
    target_file.parent.mkdir(parents=True, exist_ok=True)
    target_file.write_text(content, encoding="utf-8")
    size_bytes = target_file.stat().st_size

    print(f"\n{GREEN_BOLD}✅ Đã xuất báo cáo Mod CLI Monitor thành công!{RESET}")
    print(f"   • Định dạng : {CYAN_BOLD}{norm_fmt.upper()}{RESET}")
    print(f"   • Tổng lượt : {data.total_runs} bản ghi")
    print(f"   • Dung lượng: {size_bytes:,} bytes")
    print(f"   • Tệp xuất  : {CYAN_BOLD}{target_file.resolve()}{RESET}\n")
    sys.exit(0)


def main(argv: list[str] | None = None) -> None:
    raw_args = sys.argv[1:] if argv is None else list(argv)
    if not raw_args:
        print(f"{RED}❌ Lỗi: Thiếu action cho nhóm lệnh `monitor`.{RESET}")
        print(f"{YELLOW}💡 Các action hợp lệ: {', '.join(SUPPORTED_ACTIONS)}{RESET}")
        sys.exit(1)

    action = raw_args[0].strip().lower()
    remaining = raw_args[1:]
    if action == "setup":
        handle_setup(remaining)
    elif action == "start":
        handle_start(remaining)
    elif action == "stop":
        handle_stop(remaining)
    elif action == "report":
        handle_report(remaining)
    elif action == "file-path":
        handle_file_path(remaining)
    elif action == "reset":
        handle_reset(remaining)
    else:
        raise InvalidActionError("monitor", action, list(SUPPORTED_ACTIONS))


if __name__ == "__main__":
    main()
