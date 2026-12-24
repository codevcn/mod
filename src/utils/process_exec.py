"""Helper thực thi tiến trình con an toàn (tránh `shell=True` không cần thiết)."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys

_TRUSTED_SYSTEM_COMMANDS: dict[str, tuple[str, ...]] = {
    "explorer": (r"explorer.exe",),
    "explorer.exe": (r"explorer.exe",),
    "systeminfo": (r"System32\systeminfo.exe",),
    "ipconfig": (r"System32\ipconfig.exe",),
    "wmic": (r"System32\wbem\WMIC.exe", r"System32\wmic.exe"),
    "rundll32": (r"System32\rundll32.exe",),
    "rundll32.exe": (r"System32\rundll32.exe",),
    "notepad": (r"System32\notepad.exe",),
    "notepad.exe": (r"System32\notepad.exe",),
}


def _get_windows_root() -> Path | None:
    if not sys.platform.startswith("win"):
        return None
    for env_key in ("SystemRoot", "WINDIR"):
        val = os.environ.get(env_key, "").strip()
        if val:
            candidate = Path(val)
            if candidate.is_dir():
                return candidate.resolve()
    fallback = Path(r"C:\Windows")
    return fallback if fallback.is_dir() else None


def _get_trusted_cmd_exe() -> str:
    """Phân giải `cmd.exe` đáng tin cậy từ System32 (không tin tùy ý biến môi trường `COMSPEC`)."""
    win_root = _get_windows_root()
    if win_root is not None:
        cmd_candidate = win_root / "System32" / "cmd.exe"
        if cmd_candidate.is_file():
            return str(cmd_candidate)
    raise FileNotFoundError("Không tìm thấy System32\\cmd.exe đáng tin cậy trên hệ thống.")


def resolve_executable(name_or_path: str) -> str | None:
    """Tìm đường dẫn thực thi đáng tin cậy (ưu tiên System32 cho system command, sau đó PATH/file tồn tại)."""
    raw = str(name_or_path or "").strip().strip('"')
    if not raw:
        return None

    if sys.platform.startswith("win"):
        low = raw.lower()
        if low in _TRUSTED_SYSTEM_COMMANDS:
            win_root = _get_windows_root()
            if win_root is not None:
                for rel in _TRUSTED_SYSTEM_COMMANDS[low]:
                    sys_cand = win_root / rel
                    if sys_cand.is_file():
                        return str(sys_cand)
            return None

    candidate = Path(raw).expanduser()
    if candidate.is_file():
        return str(candidate.resolve())
    return shutil.which(raw)


def _quote_cmd_token(token: str) -> str:
    """Bao ngoặc kép an toàn khi bắt buộc chạy `.cmd`/`.bat` qua `cmd.exe /d /s /v:off /c`.

    Chặn ký tự điều khiển (`\\r`, `\\n`, `\\x00`), dấu ngoặc kép (`"`), `%` và `!`
    vì `cmd.exe` có thể thoát ngoặc kép hoặc thực hiện env/delayed expansion ngay cả bên trong ngoặc kép.
    """
    forbidden = ("\r", "\n", "\x00", '"', "%", "!")
    if any(ch in token for ch in forbidden):
        raise ValueError(
            "Tham số chứa ký tự không an toàn cho cmd.exe (xuống dòng, null, '\"', '%' hoặc '!')."
        )
    return f'"{token}"'


def run_cmd_script(
    script_path: str | Path,
    args: list[str] | None = None,
    *,
    cwd: str | Path | None = None,
) -> subprocess.CompletedProcess:
    """
    Adapter giới hạn để chạy tệp `.cmd`/`.bat` đã xác minh tồn tại mà KHÔNG bật `shell=True`.
    Trên Windows dùng `System32\\cmd.exe /d /s /v:off /c ""script" "arg1" ..."` để tắt
    AutoRun & delayed expansion và chặn thoát ngoặc kép/biến môi trường.
    """
    resolved = Path(script_path).expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"Không tìm thấy script: {resolved}")
    if sys.platform.startswith("win") and resolved.suffix.lower() not in (".cmd", ".bat"):
        raise ValueError(f"Adapter chỉ cho phép tệp .cmd/.bat: {resolved}")

    extra_args = [str(a) for a in (args or [])]
    if sys.platform.startswith("win"):
        cmd_exe = _get_trusted_cmd_exe()
        inner = " ".join([_quote_cmd_token(str(resolved)), *(_quote_cmd_token(a) for a in extra_args)])
        cmd_str = f'"{cmd_exe}" /d /s /v:off /c "{inner}"'
        return subprocess.run(
            cmd_str,
            cwd=str(cwd) if cwd is not None else None,
            shell=False,
        )

    return subprocess.run(
        [str(resolved), *extra_args],
        cwd=str(cwd) if cwd is not None else None,
        shell=False,
    )


def run_ide(ide_prefix: str, target_path: str | Path) -> subprocess.CompletedProcess:
    """Mở thư mục/workspace trong IDE (VS Code, Cursor...) an toàn không dùng `shell=True`."""
    resolved_exe = resolve_executable(ide_prefix)
    if resolved_exe is None:
        raise FileNotFoundError(f"Không tìm thấy lệnh IDE '{ide_prefix}' trong PATH.")

    target_str = str(Path(target_path).expanduser().resolve())
    if sys.platform.startswith("win") and resolved_exe.lower().endswith((".cmd", ".bat")):
        return run_cmd_script(resolved_exe, [target_str])

    return subprocess.run([resolved_exe, target_str], shell=False)


def open_windows_file(target_path: str | Path) -> None:
    """Mở tệp/ứng dụng Windows bằng API chuẩn (`os.startfile` hoặc `Popen` list, không `shell=True`)."""
    resolved = Path(target_path).expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"Không tìm thấy đường dẫn: {resolved}")
    if sys.platform.startswith("win") and hasattr(os, "startfile"):
        os.startfile(str(resolved))
        return
    subprocess.Popen([str(resolved)], shell=False)


def run_system_command(cmd_args: list[str], *, encoding: str = "utf-8") -> str:
    """Chạy lệnh hệ thống đọc stdout với argument list tường minh, `shell=False` và resolve System32."""
    if not cmd_args:
        raise ValueError("Danh sách lệnh hệ thống không được rỗng.")
    exe = resolve_executable(cmd_args[0])
    if exe is None:
        raise FileNotFoundError(f"Không tìm thấy lệnh hệ thống đáng tin cậy: '{cmd_args[0]}'.")
    resolved_args = [exe, *cmd_args[1:]]
    return subprocess.check_output(
        resolved_args,
        shell=False,
        encoding=encoding,
        errors="replace",
    )
