"""Entrypoint gọn cho Mod CLI (`mod`): bootstrap, monitor fast-path, REPL & error boundary."""

from __future__ import annotations

import json
import os
import sys
import time

from configs.app_paths import get_user_data_dir
from configs.version import get_version_info
from features.registry import run_feature
from utils.command_handlers import dispatch_command, print_feature_description
from utils.errors import (
    InvalidActionError,
    InvalidTypeError,
    MissingActionError,
    handle_cli_error,
)
from utils.interactive_cli import run_interactive_session

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def print_help() -> None:
    sys.exit(run_feature("system_print_content", ["help.txt"]))


def print_version() -> None:
    print(get_version_info())
    sys.exit(0)


def _should_skip_monitor_log() -> bool:
    """Kiểm tra cờ bỏ qua log (vd sau `mod monitor reset`) mà không import thừa module."""
    mon_cli = sys.modules.get("features.monitor.cli")
    if mon_cli is not None and hasattr(mon_cli, "consume_skip_monitor_log"):
        try:
            return bool(mon_cli.consume_skip_monitor_log())
        except Exception:
            return False
    return False


def _is_monitor_enabled_fast() -> bool:
    """Fast-path: kiểm tra tệp monitor-config.json và cờ `enabled` trước khi import features.monitor.*."""
    cfg_path = get_user_data_dir() / "monitor-config.json"
    if not cfg_path.is_file():
        return False
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
        if not isinstance(data, dict):
            return False
        if not str(data.get("db_path") or "").strip():
            return False
        return bool(data.get("enabled", True))
    except Exception:
        return False


def _emit_cli_monitor_event(
    raw_args: list[str],
    *,
    info_flag: bool,
    duration_ms: int,
    exit_code: int,
    status: str,
) -> None:
    """Fast-path: bỏ qua ngay nếu chưa cấu hình hoặc `enabled` đang tắt."""
    try:
        if _should_skip_monitor_log() or not _is_monitor_enabled_fast():
            return
        from features.monitor.schema import build_monitor_event
        from features.monitor.writer import enqueue_event_nonblocking

        ev = build_monitor_event(
            raw_args,
            info_flag=info_flag,
            invocation_mode="cli",
            duration_ms=duration_ms,
            exit_code=exit_code,
            status=status,
        )
        enqueue_event_nonblocking(ev)
    except Exception:
        pass


def _run_repl_with_monitor() -> None:
    """Chạy REPL với kiểm tra động trạng thái monitor và lazy-init 1 thread Queue ghi nền."""
    repl_writer = None

    def _ensure_repl_writer():
        nonlocal repl_writer
        if repl_writer is None:
            from features.monitor.writer import ReplMonitorWriter

            repl_writer = ReplMonitorWriter()
        return repl_writer

    def _on_repl_cmd(cmd_args: list[str], cmd_info: bool, dur_ms: int, code: int, st: str) -> None:
        try:
            if _should_skip_monitor_log() or not _is_monitor_enabled_fast():
                return
            from features.monitor.schema import build_monitor_event

            _ensure_repl_writer().submit(
                build_monitor_event(
                    cmd_args,
                    info_flag=cmd_info,
                    invocation_mode="repl",
                    duration_ms=dur_ms,
                    exit_code=code,
                    status=st,
                )
            )
        except Exception:
            pass

    if _is_monitor_enabled_fast():
        try:
            from features.monitor.schema import build_monitor_event

            _ensure_repl_writer().submit(
                build_monitor_event([], info_flag=False, invocation_mode="repl", duration_ms=0, exit_code=0, status="ok")
            )
        except Exception:
            pass

    def _repl_dispatch(cmd_feature_args: list[str], cmd_info_flag: bool) -> None:
        if (
            repl_writer is not None
            and len(cmd_feature_args) >= 2
            and cmd_feature_args[0].lower() == "monitor"
            and cmd_feature_args[1].lower() in ("reset", "stop")
        ):
            repl_writer.flush(timeout_sec=2.0)
        dispatch_command(cmd_feature_args, cmd_info_flag)

    try:
        run_interactive_session(_repl_dispatch, print_help, print_version, monitor_callback=_on_repl_cmd)
    finally:
        if repl_writer is not None:
            repl_writer.close()


if __name__ == "__main__":
    raw_args = sys.argv[1:]

    # Worker nội bộ chạy nền cho lock-keyboard & monitor (tránh tự ghi đệ quy)
    if raw_args and raw_args[0] == "--internal-lock-worker":
        sys.exit(run_feature("lock_keyboard", ["--worker", *raw_args[1:]]))
    if raw_args and raw_args[0] == "--internal-monitor-log":
        from features.monitor.writer import main as _monitor_worker_main

        sys.exit(_monitor_worker_main(raw_args))

    _mon_start_ns = time.perf_counter_ns()
    _mon_info_flag = False
    _mon_exit_code = 0
    _mon_status = "ok"
    _mon_should_record = True

    try:
        if len(raw_args) == 1 and raw_args[0] in ("-h", "--help"):
            print_help()

        info_flag = False
        feature_args: list[str] = []
        for arg in raw_args:
            if arg in ("--info", "--des", "--help"):
                info_flag = True
            else:
                feature_args.append(arg)
        _mon_info_flag = info_flag

        if any(arg in ("-v", "--version") for arg in raw_args) or (feature_args and feature_args[0] == "version"):
            print_version()

        if not feature_args:
            if info_flag:
                print_feature_description(None, None)
            else:
                _mon_should_record = False
                _run_repl_with_monitor()
            sys.exit(0)

        if feature_args[0] == "-h":
            print_help()

        dispatch_command(feature_args, info_flag)

    except SystemExit as _sys_exc:
        if _sys_exc.code is None:
            _mon_exit_code = 0
        elif isinstance(_sys_exc.code, int):
            _mon_exit_code = _sys_exc.code
        else:
            _mon_exit_code = 1
        _mon_status = "ok" if _mon_exit_code == 0 else "error"
        raise
    except KeyboardInterrupt:
        _mon_exit_code = 130
        _mon_status = "cancelled"
        print("\n\n>>> Tiến trình đã bị hủy bởi người dùng (KeyboardInterrupt).")
        sys.exit(130)
    except (InvalidTypeError, InvalidActionError, MissingActionError) as e:
        _mon_exit_code = 1
        _mon_status = "invalid_usage"
        handle_cli_error(e)
    except Exception as e:
        _mon_exit_code = 1
        _mon_status = "error"
        handle_cli_error(e)
    finally:
        if _mon_should_record:
            _mon_dur_ms = max(0, (time.perf_counter_ns() - _mon_start_ns) // 1_000_000)
            _emit_cli_monitor_event(
                raw_args,
                info_flag=_mon_info_flag,
                duration_ms=_mon_dur_ms,
                exit_code=_mon_exit_code,
                status=_mon_status,
            )
