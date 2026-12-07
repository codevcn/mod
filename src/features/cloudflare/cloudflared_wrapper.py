import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import qrcode

if sys.platform.startswith("win"):
    os.system("")
    import msvcrt
else:
    msvcrt = None  # type: ignore[assignment]

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SRC_DIR = Path(__file__).resolve().parents[2]
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from utils.errors import ModCLIError, handle_cli_error

C_RESET = "\033[0m"
C_BOLD = "\033[1m"
C_GREEN = "\033[92m"
C_YELLOW = "\033[93m"
C_CYAN = "\033[96m"
C_GRAY = "\033[90m"


def poll_cancel_key() -> str | None:
    """Kiểm tra non-blocking xem user có nhấn 'q', 'Esc' hoặc 'Ctrl+C' không."""
    if not sys.platform.startswith("win") or msvcrt is None:
        return None
    try:
        if not sys.stdin.isatty():
            return None
        while msvcrt.kbhit():
            ch = msvcrt.getch()
            if ch in (b"\x00", b"\xe0"):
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


def check_cloudflared_installed() -> None:
    """Kiểm tra `cloudflared` đã được cài đặt và sẵn sàng trong PATH."""
    print("[mod tunnel] Đang kiểm tra cloudflared...")
    if shutil.which("cloudflared") is None:
        handle_cli_error(
            ModCLIError(
                title="Không tìm thấy công cụ 'cloudflared' trong PATH",
                reason="Lệnh `mod tunnel` yêu cầu `cloudflared` để tạo Cloudflare Quick Tunnel.",
                suggestion="Cài đặt cloudflared tại: https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/",
            )
        )

    try:
        result = subprocess.run(
            ["cloudflared", "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
        print(f"✅ Đã tìm thấy: {result.stdout.strip()}")
    except subprocess.CalledProcessError as exc:
        handle_cli_error(
            ModCLIError(
                title="Không thể thực thi 'cloudflared --version'",
                reason=f"Lệnh kiểm tra `cloudflared --version` thất bại với mã lỗi {exc.returncode}.",
                suggestion="Kiểm tra lại bản cài đặt `cloudflared` trong PATH.",
                details=(exc.stderr or exc.stdout or "").strip(),
            )
        )


def _shutdown_tunnel_process(process: subprocess.Popen, timeout_sec: float = 5.0) -> None:
    """Dừng tiến trình `cloudflared` một cách an toàn trước khi ép buộc kill."""
    if process.poll() is not None:
        return

    try:
        if sys.platform.startswith("win"):
            # Gửi CTRL_BREAK_EVENT để cloudflared trong process group riêng đóng tunnel session sạch sẽ
            ctrl_break = getattr(signal, "CTRL_BREAK_EVENT", None)
            if ctrl_break is not None:
                try:
                    process.send_signal(ctrl_break)
                except Exception:
                    process.terminate()
            else:
                process.terminate()
        else:
            process.send_signal(signal.SIGINT)

        process.wait(timeout=timeout_sec)
        return
    except subprocess.TimeoutExpired:
        pass
    except Exception:
        pass

    if process.poll() is None:
        try:
            process.terminate()
            process.wait(timeout=2.0)
            return
        except subprocess.TimeoutExpired:
            pass
        except Exception:
            pass

    if process.poll() is None:
        try:
            process.kill()
            process.wait(timeout=2.0)
        except Exception:
            pass


def _stream_tunnel_output(process: subprocess.Popen, state: dict, stop_event: threading.Event) -> None:
    """Đọc và in output của cloudflared theo thời gian thực ở thread riêng."""
    if process.stdout is None:
        return
    try:
        for line in iter(process.stdout.readline, ""):
            if stop_event.is_set() and process.poll() is not None:
                break
            print(line, end="", flush=True)

            if (
                "Error unmarshaling QuickTunnel response" in line
                or "500 Internal Server Error" in line
                or "error code: 1101" in line
            ):
                state["cloudflare_error"] = True

            if not state["url_found"] and "trycloudflare.com" in line:
                match = re.search(r"(https://[a-zA-Z0-9-]+\.trycloudflare\.com)", line)
                if match:
                    url = match.group(1)
                    print("\n" + "=" * 50)
                    print(f"🔗 Public URL: {C_CYAN}{C_BOLD}{url}{C_RESET}")
                    print("=" * 50)

                    qr = qrcode.QRCode()
                    qr.add_data(url)
                    qr.make()
                    qr.print_ascii(invert=True)
                    print("=" * 50)
                    print(
                        f"{C_YELLOW}💡 Nhấn 'q' hoặc 'Esc' để đóng tunnel an toàn "
                        f"(hoặc 'Ctrl+C').{C_RESET}\n",
                        flush=True,
                    )
                    state["url_found"] = True
    except Exception:
        pass


def run_quick_tunnel(port: str) -> None:
    """Khởi động Cloudflare Quick Tunnel tới localhost:<port> và hỗ trợ thoát graceful."""
    print(f"[mod tunnel] Đang khởi động quick tunnel tại http://localhost:{port}...")
    cmd = ["cloudflared", "tunnel", "--url", f"http://localhost:{port}"]
    print(f"[mod tunnel] Lệnh: {' '.join(cmd)}")
    print(f"{C_GRAY}💡 Nhấn 'q' hoặc 'Esc' để đóng tunnel sạch sẽ (tránh hỏi batch job), hoặc 'Ctrl+C'.{C_RESET}")
    print("-" * 50)

    popen_kwargs: dict = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
        "bufsize": 1,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if sys.platform.startswith("win"):
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        popen_kwargs["start_new_session"] = True

    process: subprocess.Popen | None = None
    stop_event = threading.Event()
    stop_reason: str | None = None
    state = {"url_found": False, "cloudflare_error": False}
    reader_thread: threading.Thread | None = None

    prev_sigint = signal.getsignal(signal.SIGINT)

    def _on_sigint(_signum, _frame):
        nonlocal stop_reason
        if stop_reason is None:
            stop_reason = "tổ hợp 'Ctrl+C'"
        stop_event.set()

    signal.signal(signal.SIGINT, _on_sigint)

    try:
        process = subprocess.Popen(cmd, **popen_kwargs)
        reader_thread = threading.Thread(
            target=_stream_tunnel_output,
            args=(process, state, stop_event),
            daemon=True,
        )
        reader_thread.start()

        while True:
            key_reason = poll_cancel_key()
            if key_reason:
                stop_reason = key_reason
                stop_event.set()
                break

            if stop_event.is_set():
                break

            if process.poll() is not None:
                break

            time.sleep(0.08)

        if stop_reason is not None:
            print(f"\n{C_YELLOW}[mod tunnel] Đang đóng tunnel an toàn ({stop_reason})...{C_RESET}", flush=True)
            _shutdown_tunnel_process(process)
            stop_event.set()
            if process.stdout is not None:
                try:
                    process.stdout.close()
                except Exception:
                    pass
            if reader_thread is not None:
                reader_thread.join(timeout=1.5)
            print(f"{C_GREEN}{C_BOLD}✅ [mod tunnel] Đã đóng tunnel an toàn.{C_RESET}")
            return

        # Tiến trình cloudflared tự kết thúc
        return_code = process.wait()
        if reader_thread is not None:
            reader_thread.join(timeout=1.5)
        if process.stdout is not None:
            try:
                process.stdout.close()
            except Exception:
                pass

        if state["cloudflare_error"]:
            print("\n" + "!" * 50)
            print("⚠️ CẢNH BÁO: Máy chủ Cloudflare đang gặp sự cố (Lỗi 500/1101)!")
            print("Đây là lỗi tạm thời từ hệ thống cấp phát Quick Tunnel miễn phí của Cloudflare.")
            print("Vui lòng đợi vài phút và thử chạy lại lệnh.")
            print("!" * 50 + "\n")
            sys.exit(1)

        if return_code != 0:
            handle_cli_error(
                ModCLIError(
                    title="Cloudflare Tunnel kết thúc bất ngờ",
                    reason=f"Tiến trình `cloudflared` đã dừng với mã lỗi {return_code}.",
                    suggestion="Kiểm tra kết nối mạng hoặc thử khởi động lại `mod tunnel`.",
                )
            )
    except KeyboardInterrupt:
        if process is not None:
            print(f"\n{C_YELLOW}[mod tunnel] Đang đóng tunnel an toàn (tổ hợp 'Ctrl+C')...{C_RESET}", flush=True)
            _shutdown_tunnel_process(process)
        print(f"{C_GREEN}{C_BOLD}✅ [mod tunnel] Đã đóng tunnel an toàn.{C_RESET}")
    except ModCLIError as exc:
        handle_cli_error(exc)
    except Exception as exc:
        handle_cli_error(
            ModCLIError(
                title="Lỗi khi chạy Cloudflare Tunnel",
                reason=str(exc),
                suggestion="Kiểm tra lại cổng cục bộ và trạng thái cài đặt `cloudflared`.",
            )
        )
    finally:
        stop_event.set()
        if process is not None and process.poll() is None:
            _shutdown_tunnel_process(process)
        try:
            signal.signal(signal.SIGINT, prev_sigint)
        except Exception:
            pass


def main() -> None:
    args = sys.argv[1:]
    port = "3000"

    if args:
        if args[0].isdigit():
            port = args[0]
        else:
            handle_cli_error(
                ModCLIError(
                    title=f"Cổng tunnel không hợp lệ: '{args[0]}'",
                    reason=f"Tham số `{args[0]}` không phải số port hợp lệ.",
                    suggestion="Cách dùng: `mod tunnel [port]` (ví dụ: `mod tunnel 3000` hoặc `mod tunnel 8080`).",
                )
            )

    check_cloudflared_installed()
    run_quick_tunnel(port)


if __name__ == "__main__":
    main()
