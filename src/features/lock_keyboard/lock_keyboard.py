"""
keyboard_lock (mod run lock-keyboard / mod lock-keyboard)
Khóa và mở khóa bàn phím tạm thời trên Windows 11 sử dụng Native Win32 API:
- WH_KEYBOARD_LL (SetWindowsHookExW / UnhookWindowsHookEx / CallNextHookEx)
- Windows Named Mutex & Named Events trong phạm vi Local\\
- MsgWaitForMultipleObjectsEx + Windows message loop (event-driven, ~0% CPU)
- Tự động mở khóa theo monotonic clock (mặc định 300 giây)
"""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any

_SRC_DIR = Path(__file__).resolve().parents[2]
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from configs.app_paths import get_app_root, is_frozen

# Hỗ trợ chạy dưới pythonw.exe (khi stdout/stderr có thể là None)
if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except OSError:
        pass
if sys.stderr is not None and hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except OSError:
        pass

if sys.platform.startswith("win") and sys.stdout is not None:
    os.system("")

# ============================================================================
# Constants & Synchronization Object Names
# ============================================================================

DEFAULT_TIMEOUT_SECONDS = 300
MIN_TIMEOUT_SECONDS = 1
MAX_TIMEOUT_SECONDS = 86400  # 24 giờ giới hạn an toàn, tránh khóa vô hạn
WORKER_READY_WAIT_SECONDS = 5.0
UNLOCK_WAIT_MS = 5000

MUTEX_NAME = r"Local\ModCLI_KeyboardLock_Instance_Mutex_v1"
READY_EVENT_NAME = r"Local\ModCLI_KeyboardLock_Ready_Event_v1"
STOP_EVENT_NAME = r"Local\ModCLI_KeyboardLock_Stop_Event_v1"

STATUS_LOCKED = "LOCKED"
STATUS_UNLOCKED = "UNLOCKED"
STATUS_STARTING = "STARTING"
STATUS_STOPPING = "STOPPING"

# Win32 Constants
WH_KEYBOARD_LL = 13
HC_ACTION = 0
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
KEYUP_MESSAGES = (WM_KEYUP, WM_SYSKEYUP)

QS_ALLINPUT = 0x04FF
PM_REMOVE = 0x0001

WAIT_OBJECT_0 = 0x00000000
WAIT_ABANDONED_0 = 0x00000080
WAIT_TIMEOUT = 0x00000102
WAIT_FAILED = 0xFFFFFFFF

ERROR_FILE_NOT_FOUND = 2
ERROR_ALREADY_EXISTS = 183

SYNCHRONIZE = 0x00100000
EVENT_MODIFY_STATE = 0x0002
MUTEX_ALL_ACCESS = 0x001F0001

MB_OK = 0x00000000
MB_ICONERROR = 0x00000010

# Virtual-key codes của nhóm phím modifier cần xử lý tránh stuck key khi bật hook
MODIFIER_VIRTUAL_KEYS = (
    0x10,  # VK_SHIFT
    0xA0,  # VK_LSHIFT
    0xA1,  # VK_RSHIFT
    0x11,  # VK_CONTROL
    0xA2,  # VK_LCONTROL
    0xA3,  # VK_RCONTROL
    0x12,  # VK_MENU (Alt)
    0xA4,  # VK_LMENU
    0xA5,  # VK_RMENU
    0x5B,  # VK_LWIN
    0x5C,  # VK_RWIN
)

# ANSI Colors (tự tắt nếu chạy dưới pythonw không có console)
HAS_CONSOLE = sys.stdout is not None
C_RESET = "\033[0m" if HAS_CONSOLE else ""
C_BOLD = "\033[1m" if HAS_CONSOLE else ""
C_GREEN = "\033[92m" if HAS_CONSOLE else ""
C_YELLOW = "\033[93m" if HAS_CONSOLE else ""
C_RED = "\033[91m" if HAS_CONSOLE else ""
C_CYAN = "\033[96m" if HAS_CONSOLE else ""
C_GRAY = "\033[90m" if HAS_CONSOLE else ""


# Pointer-sized types tương thích cả Python 64-bit và 32-bit trên Windows
ULONG_PTR = ctypes.c_size_t
LONG_PTR = ctypes.c_ssize_t
LRESULT = LONG_PTR
HHOOK = wintypes.HANDLE


class KBDLLHOOKSTRUCT(ctypes.Structure):
    """Cấu trúc dữ liệu sự kiện bàn phím low-level do Windows truyền vào callback."""

    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KeyboardLockError(RuntimeError):
    """Lỗi nghiệp vụ hoặc lỗi Win32 API của tính năng keyboard lock."""


def _is_windows() -> bool:
    return sys.platform.startswith("win")


def _print_console(msg: str, is_error: bool = False) -> None:
    """In log an toàn cả khi chạy dưới python.exe lẫn pythonw.exe (không có console)."""
    stream = sys.stderr if is_error else sys.stdout
    if stream is not None:
        print(msg, file=stream, flush=True)
    elif is_error and _is_windows():
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.MessageBoxW(None, msg, "Mod CLI - Keyboard Lock Error", MB_OK | MB_ICONERROR)
        except OSError:
            pass


# ============================================================================
# Native Win32 API Bindings (ctypes)
# ============================================================================


class Win32API:
    """Wrapper khai báo đầy đủ argtypes/restype cho các Win32 API cần thiết."""

    def __init__(self) -> None:
        if not _is_windows():
            raise KeyboardLockError("Tính năng `lock-keyboard` chỉ hỗ trợ trên hệ điều hành Windows.")

        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        # Prototype chuẩn __stdcall cho WH_KEYBOARD_LL callback
        self.HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

        # user32.dll
        self.user32.SetWindowsHookExW.argtypes = [ctypes.c_int, self.HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
        self.user32.SetWindowsHookExW.restype = HHOOK

        self.user32.UnhookWindowsHookEx.argtypes = [HHOOK]
        self.user32.UnhookWindowsHookEx.restype = wintypes.BOOL

        self.user32.CallNextHookEx.argtypes = [HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        self.user32.CallNextHookEx.restype = LRESULT

        self.user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        self.user32.GetAsyncKeyState.restype = ctypes.c_short

        self.user32.PeekMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG),
            wintypes.HWND,
            wintypes.UINT,
            wintypes.UINT,
            wintypes.UINT,
        ]
        self.user32.PeekMessageW.restype = wintypes.BOOL

        self.user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        self.user32.TranslateMessage.restype = wintypes.BOOL

        self.user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        self.user32.DispatchMessageW.restype = LRESULT

        self.user32.MsgWaitForMultipleObjectsEx.argtypes = [
            wintypes.DWORD,
            ctypes.POINTER(wintypes.HANDLE),
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
        ]
        self.user32.MsgWaitForMultipleObjectsEx.restype = wintypes.DWORD

        # kernel32.dll
        self.kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        self.kernel32.GetModuleHandleW.restype = wintypes.HMODULE

        self.kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        self.kernel32.CreateMutexW.restype = wintypes.HANDLE

        self.kernel32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        self.kernel32.OpenMutexW.restype = wintypes.HANDLE

        self.kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
        self.kernel32.ReleaseMutex.restype = wintypes.BOOL

        self.kernel32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        self.kernel32.CreateEventW.restype = wintypes.HANDLE

        self.kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        self.kernel32.OpenEventW.restype = wintypes.HANDLE

        self.kernel32.SetEvent.argtypes = [wintypes.HANDLE]
        self.kernel32.SetEvent.restype = wintypes.BOOL

        self.kernel32.ResetEvent.argtypes = [wintypes.HANDLE]
        self.kernel32.ResetEvent.restype = wintypes.BOOL

        self.kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.kernel32.WaitForSingleObject.restype = wintypes.DWORD

        self.kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel32.CloseHandle.restype = wintypes.BOOL


def _safe_close_handle(api: Win32API, handle: Any) -> None:
    """Đóng Win32 handle an toàn nếu khác NULL."""
    if handle:
        api.kernel32.CloseHandle(handle)


def _format_win_error(err_code: int) -> str:
    return f"Win32 Error {err_code}: {ctypes.FormatError(err_code).strip()}"


# ============================================================================
# Synchronization State Inspection
# ============================================================================


def get_lock_status(api: Win32API | None = None) -> str:
    """
    Kiểm tra trạng thái khóa hiện tại thông qua Windows Named Mutex & Named Events.
    Không dùng file trạng thái hay PID file.

    Lưu ý: Windows không có API trực tiếp để tiến trình ngoài kiểm tra hook còn hiệu lực
    hay đã bị gạt bởi LowLevelHooksTimeout; trạng thái LOCKED phản ánh tiến trình khóa
    đang giữ Mutex và đã báo hiệu ReadyEvent sau khi cài hook thành công.
    """
    api = api or Win32API()
    mutex = api.kernel32.OpenMutexW(SYNCHRONIZE, False, MUTEX_NAME)
    if not mutex:
        err = ctypes.get_last_error()
        if err == ERROR_FILE_NOT_FOUND:
            return STATUS_UNLOCKED
        raise KeyboardLockError(f"Không thể truy vấn trạng thái khóa ({_format_win_error(err)}).")

    try:
        wait_res = api.kernel32.WaitForSingleObject(mutex, 0)
        if wait_res in (WAIT_OBJECT_0, WAIT_ABANDONED_0):
            # Không có tiến trình khóa nào đang giữ mutex -> nhả lại ngay rồi báo UNLOCKED
            api.kernel32.ReleaseMutex(mutex)
            return STATUS_UNLOCKED
        if wait_res != WAIT_TIMEOUT:
            err = ctypes.get_last_error()
            raise KeyboardLockError(f"Lỗi WaitForSingleObject khi đọc trạng thái ({_format_win_error(err)}).")

        # Đã có tiến trình giữ mutex: kiểm tra thêm StopEvent và ReadyEvent
        stop_ev = api.kernel32.OpenEventW(SYNCHRONIZE, False, STOP_EVENT_NAME)
        if stop_ev:
            try:
                if api.kernel32.WaitForSingleObject(stop_ev, 0) == WAIT_OBJECT_0:
                    return STATUS_STOPPING
            finally:
                _safe_close_handle(api, stop_ev)

        ready_ev = api.kernel32.OpenEventW(SYNCHRONIZE, False, READY_EVENT_NAME)
        if not ready_ev:
            return STATUS_STARTING
        try:
            if api.kernel32.WaitForSingleObject(ready_ev, 0) == WAIT_OBJECT_0:
                return STATUS_LOCKED
            return STATUS_STARTING
        finally:
            _safe_close_handle(api, ready_ev)
    finally:
        _safe_close_handle(api, mutex)


# ============================================================================
# Worker Process (WH_KEYBOARD_LL + Native Event-Driven Message Loop)
# ============================================================================


def _snapshot_pressed_modifiers(api: Win32API) -> set[int]:
    """Thu thập các phím modifier đang được giữ ngay trước thời điểm cài hook."""
    pressed: set[int] = set()
    for vk in MODIFIER_VIRTUAL_KEYS:
        if api.user32.GetAsyncKeyState(vk) & 0x8000:
            pressed.add(vk)
    return pressed


def _pump_pending_messages(api: Win32API) -> None:
    """Rút hết toàn bộ message đang chờ trong hàng đợi của thread giữ hook."""
    msg = wintypes.MSG()
    while api.user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
        api.user32.TranslateMessage(ctypes.byref(msg))
        api.user32.DispatchMessageW(ctypes.byref(msg))


def run_worker(timeout_seconds: int, api: Win32API | None = None) -> int:
    """
    Tiến trình giữ hook bàn phím mức thấp WH_KEYBOARD_LL.
    Chạy event-driven bằng MsgWaitForMultipleObjectsEx, tự mở khóa khi nhận StopEvent
    hoặc hết thời gian timeout_seconds (tính theo time.monotonic()).
    """
    api = api or Win32API()
    mutex = None
    ready_ev = None
    stop_ev = None
    hhook = None
    mutex_owned = False

    # Giữ reference callback ở local scope suốt thời gian hook tồn tại để tránh GC
    hook_callback_ref = None

    try:
        mutex = api.kernel32.CreateMutexW(None, False, MUTEX_NAME)
        if not mutex:
            raise KeyboardLockError(f"Không thể tạo Mutex ({_format_win_error(ctypes.get_last_error())}).")

        acquire_res = api.kernel32.WaitForSingleObject(mutex, 0)
        if acquire_res == WAIT_TIMEOUT:
            # Đã có tiến trình khóa khác đang hoạt động -> thoát an toàn (idempotent)
            return 0
        if acquire_res not in (WAIT_OBJECT_0, WAIT_ABANDONED_0):
            raise KeyboardLockError(f"Không thể chiếm quyền Mutex ({_format_win_error(ctypes.get_last_error())}).")
        mutex_owned = True

        ready_ev = api.kernel32.CreateEventW(None, True, False, READY_EVENT_NAME)
        if not ready_ev:
            raise KeyboardLockError(f"Không thể tạo ReadyEvent ({_format_win_error(ctypes.get_last_error())}).")
        api.kernel32.ResetEvent(ready_ev)

        stop_ev = api.kernel32.CreateEventW(None, True, False, STOP_EVENT_NAME)
        if not stop_ev:
            raise KeyboardLockError(f"Không thể tạo StopEvent ({_format_win_error(ctypes.get_last_error())}).")
        api.kernel32.ResetEvent(stop_ev)

        # Ghi nhận modifier đang được giữ tại thời điểm bắt đầu lock để tránh stuck key
        pending_release_vks = _snapshot_pressed_modifiers(api)

        def low_level_keyboard_proc(nCode: int, wParam: int, lParam: int) -> int:
            # Theo tài liệu Microsoft: nếu nCode < 0 bắt buộc chuyển tiếp qua CallNextHookEx
            if nCode < 0:
                return api.user32.CallNextHookEx(None, nCode, wParam, lParam)

            if nCode == HC_ACTION and pending_release_vks and wParam in KEYUP_MESSAGES:
                kb_struct = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if kb_struct.vkCode in pending_release_vks:
                    pending_release_vks.discard(kb_struct.vkCode)
                    return api.user32.CallNextHookEx(None, nCode, wParam, lParam)

            # Chặn sự kiện bàn phím thông thường (key-down & key-up), không log hay chặn chuột
            return 1

        hook_callback_ref = api.HOOKPROC(low_level_keyboard_proc)
        hmod = api.kernel32.GetModuleHandleW(None)
        hhook = api.user32.SetWindowsHookExW(WH_KEYBOARD_LL, hook_callback_ref, hmod, 0)
        if not hhook:
            raise KeyboardLockError(
                f"Không thể cài đặt WH_KEYBOARD_LL hook ({_format_win_error(ctypes.get_last_error())})."
            )

        # Chỉ báo hiệu READY sau khi SetWindowsHookExW đã cài đặt thành công
        if not api.kernel32.SetEvent(ready_ev):
            raise KeyboardLockError(f"Không thể bật ReadyEvent ({_format_win_error(ctypes.get_last_error())}).")

        wait_handles = (wintypes.HANDLE * 1)(stop_ev)
        deadline = time.monotonic() + timeout_seconds

        while True:
            _pump_pending_messages(api)

            remaining_sec = deadline - time.monotonic()
            if remaining_sec <= 0:
                break

            wait_ms = max(1, int(remaining_sec * 1000))
            wait_res = api.user32.MsgWaitForMultipleObjectsEx(1, wait_handles, wait_ms, QS_ALLINPUT, 0)

            if wait_res == WAIT_OBJECT_0:
                # Nhận tín hiệu StopEvent từ lệnh unlock / toggle
                break
            if wait_res == WAIT_OBJECT_0 + 1:
                # Có message mới trong Windows message queue -> tiếp tục vòng lặp để pump
                continue
            if wait_res == WAIT_TIMEOUT:
                break
            if wait_res == WAIT_FAILED:
                raise KeyboardLockError(
                    f"Lỗi MsgWaitForMultipleObjectsEx ({_format_win_error(ctypes.get_last_error())})."
                )
            break

        return 0
    finally:
        # Reset trạng thái sẵn sàng trước khi gỡ hook để status phản ánh chính xác quá trình dừng
        if ready_ev:
            api.kernel32.ResetEvent(ready_ev)
        if hhook:
            api.user32.UnhookWindowsHookEx(hhook)
        hook_callback_ref = None
        _safe_close_handle(api, stop_ev)
        _safe_close_handle(api, ready_ev)
        if mutex_owned and mutex:
            api.kernel32.ReleaseMutex(mutex)
        _safe_close_handle(api, mutex)


# ============================================================================
# CLI Commands (lock / unlock / toggle / status / launchers)
# ============================================================================


def _find_background_python_executable() -> str:
    """Ưu tiên chọn pythonw.exe (không hiện console) để chạy worker nền."""
    exe_path = Path(sys.executable)
    if exe_path.name.lower() == "pythonw.exe":
        return str(exe_path)

    sibling_pythonw = exe_path.with_name("pythonw.exe")
    if sibling_pythonw.is_file():
        return str(sibling_pythonw)

    path_pythonw = shutil.which("pythonw")
    if path_pythonw:
        return path_pythonw

    return str(exe_path)


def _spawn_detached_worker(timeout_seconds: int) -> subprocess.Popen:
    """Khởi chạy tiến trình worker nền ở chế độ detached không chiếm terminal."""
    if getattr(sys, "frozen", False):
        exe_path = Path(sys.executable).resolve()
        worker_exe = exe_path.with_name("modw.exe")
        target_bin = str(worker_exe) if worker_exe.is_file() else str(exe_path)
        cmd = [target_bin, "--internal-lock-worker", "--timeout", str(timeout_seconds)]
    else:
        python_bin = _find_background_python_executable()
        script_path = str(Path(__file__).resolve())
        cmd = [python_bin, script_path, "--worker", "--timeout", str(timeout_seconds)]

    creation_flags = (
        getattr(subprocess, "DETACHED_PROCESS", 0)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    )
    return subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creation_flags,
        close_fds=True,
    )


def handle_lock(timeout_seconds: int, foreground: bool = False, api: Win32API | None = None) -> int:
    """Kích hoạt khóa bàn phím (idempotent nếu đang khóa)."""
    api = api or Win32API()
    current = get_lock_status(api)
    if current in (STATUS_LOCKED, STATUS_STARTING):
        _print_console(
            f"{C_YELLOW}🔒 Bàn phím hiện đang ở trạng thái KHÓA ({current}). "
            f"Dùng `unlock.bat` hoặc `mod lock-keyboard unlock` để mở khóa.{C_RESET}"
        )
        return 0

    if foreground:
        _print_console(
            f"{C_CYAN}🔒 Đang khóa bàn phím ở chế độ foreground (tự mở sau {timeout_seconds}s)...{C_RESET}"
        )
        return run_worker(timeout_seconds, api=api)

    worker_proc = _spawn_detached_worker(timeout_seconds)
    deadline = time.monotonic() + WORKER_READY_WAIT_SECONDS

    while time.monotonic() < deadline:
        status = get_lock_status(api)
        if status == STATUS_LOCKED:
            _print_console(
                f"{C_GREEN}{C_BOLD}🔒 Đã khóa bàn phím tạm thời{C_RESET} "
                f"{C_GRAY}(tự động mở sau {timeout_seconds} giây).{C_RESET}"
            )
            _print_console(
                f"{C_YELLOW}💡 Mở khóa bằng chuột qua `unlock.bat` / `toggle.bat`, "
                f"hoặc lệnh `mod lock-keyboard unlock`.{C_RESET}"
            )
            return 0

        rc = worker_proc.poll()
        if rc is not None:
            raise KeyboardLockError(
                f"Tiến trình khóa bàn phím thoát sớm bất ngờ (exit code {rc})."
            )
        time.sleep(0.03)

    if worker_proc.poll() is None:
        worker_proc.terminate()
    raise KeyboardLockError("Quá thời gian chờ tiến trình khóa xác nhận cài đặt keyboard hook.")


def handle_unlock(api: Win32API | None = None) -> int:
    """Gửi tín hiệu mở khóa qua Named Event và đợi worker nhả hook hoàn toàn (idempotent)."""
    api = api or Win32API()
    status = get_lock_status(api)
    if status == STATUS_UNLOCKED:
        _print_console(f"{C_YELLOW}🔓 Bàn phím hiện đã mở khóa (UNLOCKED).{C_RESET}")
        return 0

    stop_ev = api.kernel32.OpenEventW(EVENT_MODIFY_STATE | SYNCHRONIZE, False, STOP_EVENT_NAME)
    if stop_ev:
        try:
            if not api.kernel32.SetEvent(stop_ev):
                raise KeyboardLockError(
                    f"Không thể gửi tín hiệu mở khóa qua StopEvent ({_format_win_error(ctypes.get_last_error())})."
                )
        finally:
            _safe_close_handle(api, stop_ev)

    # Đợi tiến trình khóa gỡ hook và nhả mutex hoàn toàn để tránh race condition
    mutex = api.kernel32.OpenMutexW(SYNCHRONIZE, False, MUTEX_NAME)
    if mutex:
        try:
            wait_res = api.kernel32.WaitForSingleObject(mutex, UNLOCK_WAIT_MS)
            if wait_res in (WAIT_OBJECT_0, WAIT_ABANDONED_0):
                api.kernel32.ReleaseMutex(mutex)
            elif wait_res == WAIT_TIMEOUT:
                raise KeyboardLockError("Quá thời gian chờ tiến trình khóa bàn phím gỡ hook và kết thúc.")
            else:
                raise KeyboardLockError(
                    f"Lỗi chờ Mutex giải phóng ({_format_win_error(ctypes.get_last_error())})."
                )
        finally:
            _safe_close_handle(api, mutex)

    _print_console(f"{C_GREEN}{C_BOLD}🔓 Đã mở khóa bàn phím và dọn sạch tiến trình khóa.{C_RESET}")
    return 0


def handle_toggle(timeout_seconds: int, foreground: bool = False, api: Win32API | None = None) -> int:
    """Chuyển đổi trạng thái khóa <-> mở khóa dựa trên trạng thái thực tế của kernel objects."""
    api = api or Win32API()
    status = get_lock_status(api)
    if status in (STATUS_LOCKED, STATUS_STARTING, STATUS_STOPPING):
        return handle_unlock(api=api)
    return handle_lock(timeout_seconds=timeout_seconds, foreground=foreground, api=api)


def handle_status(api: Win32API | None = None) -> int:
    """In trạng thái hiện tại của công cụ khóa bàn phím."""
    status = get_lock_status(api)
    color = C_RED if status == STATUS_LOCKED else (C_GREEN if status == STATUS_UNLOCKED else C_YELLOW)
    _print_console(f"{color}{C_BOLD}{status}{C_RESET}")
    return 0


def handle_open_launchers() -> int:
    """Mở thư mục chứa các file .bat launcher trong File Explorer để dùng chuột."""
    if is_frozen():
        app_launchers = get_app_root() / "launchers"
        launchers_dir = app_launchers if app_launchers.is_dir() else Path(__file__).resolve().parent / "launchers"
    else:
        launchers_dir = Path(__file__).resolve().parent / "launchers"
    if not launchers_dir.is_dir():
        raise KeyboardLockError(f"Không tìm thấy thư mục launchers: {launchers_dir}")
    if _is_windows():
        subprocess.Popen(["explorer", str(launchers_dir)])
    _print_console(f"{C_GREEN}📂 Đã mở thư mục BAT launchers:{C_RESET} {launchers_dir}")
    return 0


# ============================================================================
# Argument Parsing & Entrypoint
# ============================================================================


def parse_positive_timeout(value: str) -> int:
    """Validate --timeout là số nguyên dương trong giới hạn an toàn."""
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Timeout phải là số nguyên dương (nhận được '{value}').") from exc
    if parsed < MIN_TIMEOUT_SECONDS or parsed > MAX_TIMEOUT_SECONDS:
        raise argparse.ArgumentTypeError(
            f"Timeout phải nằm trong khoảng {MIN_TIMEOUT_SECONDS}..{MAX_TIMEOUT_SECONDS} giây."
        )
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mod lock-keyboard",
        description="Khóa và mở khóa bàn phím tạm thời trên Windows 11 bằng Win32 WH_KEYBOARD_LL.",
    )
    parser.add_argument(
        "action",
        nargs="?",
        default="lock",
        choices=("lock", "unlock", "toggle", "status", "launchers"),
        help="Hành động cần thực thi (mặc định nếu bỏ trống: 'lock').",
    )
    parser.add_argument(
        "-t",
        "--timeout",
        type=parse_positive_timeout,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"Thời gian tự động mở khóa tính bằng giây (mặc định: {DEFAULT_TIMEOUT_SECONDS}s).",
    )
    parser.add_argument(
        "--foreground",
        action="store_true",
        help="Chạy worker giữ hook trực tiếp trong terminal hiện tại thay vì tách nền.",
    )
    parser.add_argument(
        "--worker",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.worker:
            return run_worker(args.timeout)
        if args.action == "lock":
            return handle_lock(args.timeout, foreground=args.foreground)
        if args.action == "unlock":
            return handle_unlock()
        if args.action == "toggle":
            return handle_toggle(args.timeout, foreground=args.foreground)
        if args.action == "status":
            return handle_status()
        if args.action == "launchers":
            return handle_open_launchers()
        parser.error(f"Hành động không hợp lệ: {args.action}")
        return 2
    except KeyboardInterrupt:
        _print_console(f"\n{C_YELLOW}⚠️  Đã dừng thao tác khóa bàn phím.{C_RESET}")
        return 1
    except KeyboardLockError as exc:
        _print_console(f"{C_RED}{C_BOLD}❌ Lỗi: {exc}{C_RESET}", is_error=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
