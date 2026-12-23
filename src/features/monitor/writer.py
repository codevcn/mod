"""
Cơ chế ghi lịch sử non-blocking cho Mod CLI Monitor:
- CLI one-shot: spawn tiến trình nền ẩn (`modw.exe` / `pythonw.exe`) với `CREATE_NO_WINDOW`
  và KHÔNG import `utils.errors`/`utils.interactive_cli` trong worker (tránh bật tab terminal).
- REPL session: dùng 1 background thread + `queue.Queue` duy nhất, flush khi thoát phiên tương tác.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import threading
from typing import Any

_SRC_DIR = Path(__file__).resolve().parents[2]
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from features.monitor.config import load_enabled_monitor_config  # noqa: E402
from features.monitor.store import record_event_dict  # noqa: E402


def _find_background_python_executable() -> str:
    """Ưu tiên `pythonw.exe` trên Windows để không tạo cửa sổ/tab terminal."""
    if sys.platform.startswith("win"):
        exe_path = Path(sys.executable).resolve()
        pythonw = exe_path.with_name("pythonw.exe")
        if pythonw.is_file():
            return str(pythonw)
        found = shutil.which("pythonw")
        if found:
            return found
    return sys.executable


def _encode_event_payload(db_path: str, event: Any) -> str:
    event_dict = event.to_dict() if hasattr(event, "to_dict") else dict(event)
    envelope = {"db_path": str(db_path), "event": event_dict}
    raw_bytes = json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw_bytes).decode("ascii")


def _decode_event_payload(encoded: str) -> tuple[str, dict[str, Any]]:
    raw_bytes = base64.urlsafe_b64decode(encoded.encode("ascii"))
    envelope = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(envelope, dict) or not envelope.get("db_path") or not isinstance(envelope.get("event"), dict):
        raise ValueError("Invalid monitor worker payload")
    return str(envelope["db_path"]), envelope["event"]


def _spawn_detached_logger(encoded_payload: str) -> None:
    """Spawn tiến trình worker nền hoàn toàn ẩn (không dùng `DETACHED_PROCESS` cùng `CREATE_NO_WINDOW`)."""
    if getattr(sys, "frozen", False):
        exe_path = Path(sys.executable).resolve()
        worker_exe = exe_path.with_name("modw.exe")
        target_bin = str(worker_exe) if worker_exe.is_file() else str(exe_path)
        cmd = [target_bin, "--internal-monitor-log", encoded_payload]
    else:
        python_bin = _find_background_python_executable()
        script_path = str(Path(__file__).resolve())
        cmd = [python_bin, script_path, "--worker", encoded_payload]

    # Lưu ý Win32: KHÔNG kết hợp DETACHED_PROCESS với CREATE_NO_WINDOW vì Win32 sẽ bỏ qua CREATE_NO_WINDOW.
    creation_flags = (
        getattr(subprocess, "CREATE_NO_WINDOW", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    )
    popen_kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "creationflags": creation_flags,
        "close_fds": True,
    }
    if sys.platform.startswith("win") and hasattr(subprocess, "STARTUPINFO"):
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
        popen_kwargs["startupinfo"] = si

    subprocess.Popen(cmd, **popen_kwargs)


def enqueue_event_nonblocking(event: Any) -> bool:
    """
    Bắn sự kiện monitor sang tiến trình nền nếu monitor đã được setup & đang bật.
    Không bao giờ ném ngoại lệ hoặc làm nghẽn lệnh chính.
    """
    try:
        cfg = load_enabled_monitor_config()
        if cfg is None:
            return False
        db_path = cfg["db_path"]
        if not Path(db_path).is_file():
            return False
        encoded = _encode_event_payload(db_path, event)
        _spawn_detached_logger(encoded)
        return True
    except Exception:
        return False


class ReplMonitorWriter:
    """Ghi nền qua 1 worker thread + Queue cho toàn bộ phiên REPL sống lâu."""

    def __init__(self) -> None:
        self._queue: queue.Queue[tuple[str, dict[str, Any]] | tuple[str, threading.Event] | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._started = False

    def submit(self, event: Any) -> bool:
        try:
            cfg = load_enabled_monitor_config()
            if cfg is None:
                return False
            db_path = cfg["db_path"]
            if not Path(db_path).is_file():
                return False
            event_dict = event.to_dict() if hasattr(event, "to_dict") else dict(event)
            if not self._started:
                self._started = True
                self._thread = threading.Thread(target=self._run_loop, name="ModMonitorReplWriter", daemon=True)
                self._thread.start()
            self._queue.put_nowait((db_path, event_dict))
            return True
        except Exception:
            return False

    def _run_loop(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                if item[0] == "__flush__" and isinstance(item[1], threading.Event):
                    item[1].set()
                    continue
                db_path, event_dict = item
                record_event_dict(db_path, event_dict)  # type: ignore[arg-type]
            except Exception:
                pass
            finally:
                self._queue.task_done()

    def flush(self, timeout_sec: float = 2.0) -> None:
        if not self._started or self._thread is None:
            return
        try:
            done = threading.Event()
            self._queue.put_nowait(("__flush__", done))
            done.wait(timeout=timeout_sec)
        except Exception:
            pass

    def close(self, timeout_sec: float = 1.5) -> None:
        if not self._started or self._thread is None:
            return
        try:
            self._queue.put_nowait(None)
            self._thread.join(timeout=timeout_sec)
        except Exception:
            pass


def run_worker(encoded_payload: str) -> int:
    """Entrypoint worker nền: giải mã trực tiếp và ghi 1 sự kiện vào SQLite, không gọi shell/console."""
    try:
        db_path, event_dict = _decode_event_payload(encoded_payload)
        record_event_dict(db_path, event_dict)
    except Exception:
        pass
    return 0


def main(argv: list[str] | None = None) -> int:
    raw = sys.argv[1:] if argv is None else list(argv)
    if len(raw) >= 2 and raw[0] in ("--worker", "--internal-monitor-log"):
        return run_worker(raw[1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
