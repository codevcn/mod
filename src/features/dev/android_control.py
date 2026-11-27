"""Nghiệp vụ khởi chạy `scrcpy` để hiển thị và điều khiển thiết bị Android trên máy tính."""

import csv
import io
import shutil
import subprocess
import sys

from features.dev.adb_helper import C_BOLD, C_CYAN, C_GRAY, C_GREEN, C_RESET, C_YELLOW, select_adb_device
from utils.errors import ModCLIError


def ensure_scrcpy_available() -> str:
    """Kiểm tra công cụ `scrcpy` đã có trong PATH chưa."""
    scrcpy_path = shutil.which("scrcpy")
    if not scrcpy_path:
        raise ModCLIError(
            title="Không tìm thấy công cụ 'scrcpy' trong PATH",
            reason="Lệnh `mod dev aroid-control` yêu cầu phần mềm `scrcpy` để phản chiếu và điều khiển màn hình Android.",
            suggestion=(
                "Cài đặt `scrcpy` (https://github.com/Genymobile/scrcpy) và thêm thư mục chứa `scrcpy.exe` vào PATH.\n"
                "💡 Bạn có thể kiểm tra lại bằng lệnh `scrcpy --version` hoặc `mod doctor`."
            ),
        )
    return scrcpy_path


def _split_serial_and_passthrough(args: list[str]) -> tuple[str | None, list[str], bool]:
    """Tách cờ `-s/--serial` (nếu có) và các cờ truyền thẳng sang `scrcpy`."""
    serial: str | None = None
    passthrough: list[str] = []
    skip_adb_device_select = False

    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ("-s", "--serial"):
            if i + 1 >= len(args) or args[i + 1].startswith("-"):
                raise ModCLIError(
                    title="Thiếu mã serial thiết bị sau cờ -s/--serial",
                    reason=f"Cần truyền mã serial của thiết bị ADB sau cờ `{arg}`.",
                    suggestion="Chạy `adb devices` để lấy serial (ví dụ: `mod dev aroid-control -s emulator-5554`).",
                )
            serial = args[i + 1].strip()
            i += 2
        elif arg.startswith("--serial="):
            serial = arg.split("=", 1)[1].strip()
            if not serial:
                raise ModCLIError(
                    title="Giá trị --serial bị rỗng",
                    reason="Không được để trống mã serial sau `--serial=`.",
                    suggestion="Ví dụ hợp lệ: `--serial=emulator-5554`.",
                )
            i += 1
        else:
            if arg == "--otg" or arg.startswith("--tcpip"):
                skip_adb_device_select = True
            passthrough.append(arg)
            i += 1

    return serial, passthrough, skip_adb_device_select


def run_aroid_control(args: list[str]) -> int:
    """Chạy `scrcpy` điều khiển thiết bị Android qua màn hình máy tính."""
    scrcpy_path = ensure_scrcpy_available()
    serial, passthrough, skip_adb_select = _split_serial_and_passthrough(args)

    cmd = [scrcpy_path]
    if skip_adb_select:
        if serial:
            cmd.extend(["-s", serial])
        cmd.extend(passthrough)
        print(f"{C_GREEN}{C_BOLD}>>> Đang khởi chạy scrcpy:{C_RESET} {C_CYAN}{' '.join(cmd)}{C_RESET}")
    else:
        device = select_adb_device(serial=serial)
        cmd.extend(["-s", device.serial, *passthrough])
        print(f"{C_GREEN}{C_BOLD}>>> Đang mở scrcpy điều khiển thiết bị {C_CYAN}{device.serial}{C_RESET}...")
        print(f"{C_GRAY}    Lệnh: {' '.join(cmd)}{C_RESET}")

    result = subprocess.run(cmd, check=False)
    if result.returncode != 0:
        raise ModCLIError(
            title="scrcpy kết thúc với mã lỗi",
            reason=f"Tiến trình `scrcpy` trả về mã thoát {result.returncode}.",
            suggestion="Kiểm tra kết nối USB Debugging, phiên bản adb/scrcpy hoặc các cờ truyền kèm.",
        )

    print(f"{C_GREEN}✅ Đã đóng phiên điều khiển scrcpy.{C_RESET}")
    return 0


def _list_running_scrcpy_pids_windows() -> list[str]:
    """Lấy danh sách PID của các tiến trình `scrcpy.exe` đang chạy trên Windows."""
    res = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq scrcpy.exe", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if res.returncode != 0:
        details = (res.stderr or res.stdout or "").strip()
        raise ModCLIError(
            title="Không thể kiểm tra danh sách tiến trình scrcpy",
            reason=f"Lệnh `tasklist` thất bại với mã lỗi {res.returncode}.",
            suggestion="Kiểm tra quyền thực thi của tài khoản Windows hiện tại.",
            details=details,
        )

    pids: list[str] = []
    reader = csv.reader(io.StringIO(res.stdout))
    for row in reader:
        if len(row) >= 2 and row[0].strip().lower() == "scrcpy.exe":
            pids.append(row[1].strip())
    return pids


def _kill_scrcpy_windows() -> int:
    """Tìm và hủy tất cả tiến trình `scrcpy.exe` trên Windows."""
    pids = _list_running_scrcpy_pids_windows()
    if not pids:
        print(f"{C_YELLOW}ℹ️  Không có tiến trình scrcpy nào đang chạy.{C_RESET}")
        return 0

    pid_summary = ", ".join(pids)
    print(f">>> Phát hiện {len(pids)} tiến trình scrcpy (PID: {C_CYAN}{pid_summary}{C_RESET}). Đang hủy...")
    kill_res = subprocess.run(
        ["taskkill", "/F", "/IM", "scrcpy.exe", "/T"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if kill_res.returncode != 0:
        # Nếu tiến trình vừa tự thoát ngay trước khi taskkill chạy thì coi như sạch
        remaining = _list_running_scrcpy_pids_windows()
        if not remaining:
            print(f"{C_GREEN}{C_BOLD}✅ Đã kết thúc tất cả tiến trình scrcpy.{C_RESET}")
            return 0
        details = (kill_res.stderr or kill_res.stdout or "").strip()
        raise ModCLIError(
            title="Không thể hủy hết các tiến trình scrcpy",
            reason=f"Lệnh `taskkill /F /IM scrcpy.exe /T` trả về mã lỗi {kill_res.returncode}.",
            suggestion="Thử mở Terminal với quyền Administrator nếu tiến trình được chạy ở mức nâng cao.",
            details=details,
        )

    print(
        f"{C_GREEN}{C_BOLD}✅ Thành công:{C_RESET} Đã hủy {len(pids)} tiến trình scrcpy "
        f"{C_GRAY}(PID: {pid_summary}){C_RESET}."
    )
    return 0


def _kill_scrcpy_posix() -> int:
    """Tìm và hủy tất cả tiến trình `scrcpy` trên Linux/macOS."""
    pgrep = subprocess.run(
        ["pgrep", "-x", "scrcpy"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if pgrep.returncode == 1 or not pgrep.stdout.strip():
        print(f"{C_YELLOW}ℹ️  Không có tiến trình scrcpy nào đang chạy.{C_RESET}")
        return 0
    if pgrep.returncode != 0:
        raise ModCLIError(
            title="Không thể kiểm tra tiến trình scrcpy",
            reason=f"Lệnh `pgrep -x scrcpy` thất bại với mã lỗi {pgrep.returncode}.",
            details=(pgrep.stderr or pgrep.stdout or "").strip(),
        )

    pids = [ln.strip() for ln in pgrep.stdout.splitlines() if ln.strip()]
    pid_summary = ", ".join(pids)
    print(f">>> Phát hiện {len(pids)} tiến trình scrcpy (PID: {C_CYAN}{pid_summary}{C_RESET}). Đang hủy...")
    pkill = subprocess.run(
        ["pkill", "-KILL", "-x", "scrcpy"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if pkill.returncode not in (0, 1):
        raise ModCLIError(
            title="Không thể hủy tiến trình scrcpy",
            reason=f"Lệnh `pkill -KILL -x scrcpy` trả về mã lỗi {pkill.returncode}.",
            details=(pkill.stderr or pkill.stdout or "").strip(),
        )

    print(
        f"{C_GREEN}{C_BOLD}✅ Thành công:{C_RESET} Đã hủy {len(pids)} tiến trình scrcpy "
        f"{C_GRAY}(PID: {pid_summary}){C_RESET}."
    )
    return 0


def run_scrcpy_exit(args: list[str]) -> int:
    """Hủy tất cả các tiến trình `scrcpy` đang chạy."""
    if args:
        raise ModCLIError(
            title=f"Tham số không hợp lệ: '{args[0]}'",
            reason="Lệnh `mod dev scrcpy-exit` (hoặc `scrcpy-quit`) không nhận tham số bổ sung.",
            suggestion="Chạy trực tiếp `mod dev scrcpy-exit` hoặc `mod dev scrcpy-quit`.",
        )

    if sys.platform.startswith("win"):
        return _kill_scrcpy_windows()
    return _kill_scrcpy_posix()
