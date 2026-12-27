import os
from pathlib import Path
import subprocess
import sys
import threading
import time

if sys.platform.startswith("win"):
    import msvcrt
else:
    msvcrt = None  # type: ignore[assignment]

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

_SRC_DIR = str(Path(__file__).resolve().parents[1])
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from utils.process_exec import resolve_executable  # noqa: E402


class _CancelledByUser(Exception):
    """Ngoại lệ nội bộ khi người dùng hủy thu thập thông tin bằng phím 'q' hoặc 'Ctrl+C'."""

    def __init__(self, trigger: str, exit_code: int = 0) -> None:
        super().__init__(f"Đã hủy bởi {trigger}.")
        self.trigger = trigger
        self.exit_code = exit_code


def poll_cancel_key() -> tuple[str, int] | None:
    """Kiểm tra phím nhấn không chặn trên Windows console ('q' hoặc 'Ctrl+C')."""
    if not sys.platform.startswith("win") or msvcrt is None or sys.stdin is None:
        return None
    try:
        if not sys.stdin.isatty():
            return None
        while msvcrt.kbhit():
            ch = msvcrt.getch()
            if ch in (b"\x00", b"\xe0"):
                # Đọc bỏ byte thứ 2 của phím mở rộng để tránh kẹt buffer
                if msvcrt.kbhit():
                    msvcrt.getch()
                continue
            if ch in (b"q", b"Q"):
                return ("phím 'q'", 0)
            if ch == b"\x03":
                return ("tổ hợp 'Ctrl+C'", 130)
    except Exception:
        return None
    return None


def _terminate_process(proc: subprocess.Popen, timeout_sec: float = 2.0) -> None:
    """Dừng tiến trình con an toàn trước khi ép buộc kill."""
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


def _run_cancellable_system_command(cmd_args: list[str], *, encoding: str = "utf-8") -> str:
    """Chạy lệnh hệ thống đáng tin cậy (`shell=False`) và hỗ trợ hủy graceful bằng 'q' / 'Ctrl+C'."""
    if not cmd_args:
        raise ValueError("Danh sách lệnh hệ thống không được rỗng.")
    exe = resolve_executable(cmd_args[0])
    if exe is None:
        raise FileNotFoundError(f"Không tìm thấy lệnh hệ thống đáng tin cậy: '{cmd_args[0]}'.")

    cancel_before = poll_cancel_key()
    if cancel_before is not None:
        raise _CancelledByUser(*cancel_before)

    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if sys.platform.startswith("win") else 0
    proc = subprocess.Popen(
        [exe, *cmd_args[1:]],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding=encoding,
        errors="replace",
        shell=False,
        creationflags=creationflags,
    )

    out_chunks: list[str] = []
    err_chunks: list[str] = []

    def _drain(stream, bucket: list[str]) -> None:
        if stream is None:
            return
        try:
            data = stream.read()
            if data:
                bucket.append(data)
        except Exception:
            pass

    t_out = threading.Thread(target=_drain, args=(proc.stdout, out_chunks), daemon=True)
    t_err = threading.Thread(target=_drain, args=(proc.stderr, err_chunks), daemon=True)
    t_out.start()
    t_err.start()

    try:
        while proc.poll() is None:
            hit = poll_cancel_key()
            if hit is not None:
                _terminate_process(proc)
                raise _CancelledByUser(*hit)
            time.sleep(0.05)
    except KeyboardInterrupt:
        _terminate_process(proc)
        raise _CancelledByUser("tổ hợp 'Ctrl+C'", 130) from None

    t_out.join(timeout=1.0)
    t_err.join(timeout=1.0)
    if proc.returncode != 0:
        err_msg = "".join(err_chunks).strip()
        raise RuntimeError(err_msg or f"Lệnh '{cmd_args[0]}' kết thúc với mã lỗi {proc.returncode}.")
    return "".join(out_chunks)


def get_systeminfo_output():
    try:
        return _run_cancellable_system_command(["systeminfo"], encoding="utf-8")
    except _CancelledByUser:
        raise
    except Exception as e:
        print(f"\033[91m❌ Lỗi khi chạy systeminfo:\033[0m {e}")
        return ""


def get_cpu_output():
    try:
        return _run_cancellable_system_command(["wmic", "cpu", "get", "name"], encoding="utf-8")
    except _CancelledByUser:
        raise
    except Exception as e:
        print(f"\033[91m❌ Lỗi khi chạy wmic cpu get name:\033[0m {e}")
        return ""


def get_ipconfig_output():
    try:
        return _run_cancellable_system_command(["ipconfig"], encoding="utf-8")
    except _CancelledByUser:
        raise
    except Exception as e:
        print(f"\033[91m❌ Lỗi khi chạy ipconfig:\033[0m {e}")
        return ""


def main(argv: list[str] | None = None) -> None:
    _ = argv
    print(">>> Please wait... Gathering system information.")
    print("💡 Nhấn phím 'q' (hủy gọn) hoặc 'Ctrl+C' để dừng bất cứ lúc nào.\n", flush=True)
    try:
        print("============================")
        print("  OPERATING SYSTEM", flush=True)
        sysinfo = get_systeminfo_output()
        for line in sysinfo.splitlines():
            if line.startswith("OS Name") or line.startswith("OS Version") or line.startswith("System Manufacturer") or line.startswith("System Model"):
                print(line)
        print("============================")
        print("  BIOS")
        for line in sysinfo.splitlines():
            if "System Type" in line:
                print(line)
        print("============================")
        print("  MEMORY")
        for line in sysinfo.splitlines():
            if line.startswith("Total Physical Memory") or line.startswith("Available Physical Memory") or line.startswith("Virtual Memory: Max Size") or line.startswith("Virtual Memory: Available") or line.startswith("Virtual Memory: In Use"):
                print(line)
        print("============================")
        print("  CPU", flush=True)
        cpu_output = get_cpu_output()
        for line in cpu_output.splitlines():
            if "Name" not in line and line.strip():
                print(line)
        print("============================")
        print("  NETWORK ADDRESS", flush=True)
        ipconfig = get_ipconfig_output()
        for line in ipconfig.splitlines():
            if "IPv4" in line or "IPv6" in line:
                print(line)
        print("============================")
    except _CancelledByUser as exc:
        print(f"\n>>> Đã hủy thu thập thông tin hệ thống ({exc.trigger}).")
        if exc.exit_code != 0:
            sys.exit(exc.exit_code)
    except KeyboardInterrupt:
        print("\n>>> Đã hủy thu thập thông tin hệ thống (tổ hợp 'Ctrl+C').")
        sys.exit(130)


if __name__ == "__main__":
    main()