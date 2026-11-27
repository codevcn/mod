"""ADB helper service dùng chung cho các lệnh Android trong `mod dev`."""

import shutil
import subprocess
import sys
from dataclasses import dataclass

from utils.errors import ModCLIError

C_RESET = "\033[0m"
C_BOLD = "\033[1m"
C_CYAN = "\033[96m"
C_GREEN = "\033[92m"
C_YELLOW = "\033[93m"
C_GRAY = "\033[90m"


@dataclass
class AdbDevice:
    """Thông tin một thiết bị Android từ lệnh `adb devices -l`."""

    serial: str
    state: str
    model: str = ""
    product: str = ""
    transport_id: str = ""


def ensure_adb_available() -> str:
    """Kiểm tra công cụ `adb` đã sẵn sàng trong PATH chưa."""
    adb_path = shutil.which("adb")
    if not adb_path:
        raise ModCLIError(
            title="Không tìm thấy công cụ 'adb' trong PATH",
            reason="Lệnh `mod dev` yêu cầu Android Debug Bridge (`adb`) để giao tiếp với thiết bị.",
            suggestion=(
                "Cài đặt Android SDK Platform-Tools và thêm thư mục chứa `adb.exe` vào biến môi trường PATH.\n"
                "💡 Bạn có thể kiểm tra lại bằng lệnh `adb version` hoặc `mod doctor`."
            ),
        )
    return adb_path


def _parse_adb_devices_output(stdout: str) -> list[AdbDevice]:
    """Parse stdout của lệnh `adb devices -l` thành danh sách AdbDevice."""
    devices: list[AdbDevice] = []
    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("List of devices attached") or line.startswith("* "):
            continue

        parts = line.split()
        if len(parts) < 2:
            continue

        serial, state = parts[0], parts[1]
        meta: dict[str, str] = {}
        for token in parts[2:]:
            if ":" in token:
                key, value = token.split(":", 1)
                meta[key] = value

        devices.append(
            AdbDevice(
                serial=serial,
                state=state,
                model=meta.get("model", ""),
                product=meta.get("product", ""),
                transport_id=meta.get("transport_id", ""),
            )
        )
    return devices


def list_adb_devices(timeout: int = 10) -> list[AdbDevice]:
    """Liệt kê các thiết bị Android hiện đang kết nối qua ADB."""
    adb_path = ensure_adb_available()
    try:
        result = subprocess.run(
            [adb_path, "devices", "-l"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ModCLIError(
            title="Hết thời gian chờ lệnh 'adb devices'",
            reason=f"Lệnh `adb devices -l` không phản hồi sau {timeout} giây.",
            suggestion="Thử chạy `adb kill-server && adb start-server` rồi thử lại.",
        ) from exc

    if result.returncode != 0:
        details = (result.stderr or result.stdout or "").strip()
        raise ModCLIError(
            title="Không thể truy vấn danh sách thiết bị ADB",
            reason="`adb devices -l` trả về mã lỗi khác 0.",
            suggestion="Kiểm tra dịch vụ ADB hoặc khởi động lại bằng `adb kill-server`.",
            details=details,
        )

    return _parse_adb_devices_output(result.stdout)


def _format_device_label(dev: AdbDevice) -> str:
    extras = []
    if dev.model:
        extras.append(f"model: {dev.model}")
    if dev.transport_id:
        extras.append(f"transport: {dev.transport_id}")
    suffix = f" ({', '.join(extras)})" if extras else ""
    return f"{dev.serial}{suffix}"


def _prompt_select_device(ready_devices: list[AdbDevice]) -> AdbDevice:
    """Hiển thị menu đánh số thứ tự để người dùng chọn thiết bị ADB khi có nhiều máy."""
    if not sys.stdin.isatty():
        device_hints = ", ".join(f"`{d.serial}`" for d in ready_devices)
        raise ModCLIError(
            title="Phát hiện nhiều thiết bị ADB cùng lúc",
            reason=f"Đang có {len(ready_devices)} thiết bị sẵn sàng ({device_hints}) nhưng môi trường hiện tại không hỗ trợ nhập tương tác.",
            suggestion="Truyền thêm cờ `-s <serial>` hoặc `--serial <serial>` để chỉ định thiết bị cụ thể.",
        )

    print(f"\n{C_CYAN}{C_BOLD}📱 PHÁT HIỆN {len(ready_devices)} THIẾT BỊ ADB ĐANG KẾT NỐI{C_RESET}")
    print(f"{C_GRAY}{'─' * 65}{C_RESET}")
    for idx, dev in enumerate(ready_devices, start=1):
        model_info = f" {C_GRAY}│ model: {dev.model}{C_RESET}" if dev.model else ""
        print(f"  {C_GREEN}[{idx}]{C_RESET} {C_BOLD}{dev.serial}{C_RESET}{model_info}")
    print(f"  {C_YELLOW}[q]{C_RESET} Hủy thao tác")
    print(f"{C_GRAY}{'─' * 65}{C_RESET}")

    serial_map = {dev.serial: dev for dev in ready_devices}
    while True:
        try:
            choice = input(f"Chọn thiết bị (1..{len(ready_devices)} hoặc nhập serial, 'q' để hủy): ").strip()
        except EOFError as exc:
            raise KeyboardInterrupt from exc

        if not choice or choice.lower() in ("q", "quit", "exit"):
            raise KeyboardInterrupt

        if choice.isdigit():
            index = int(choice)
            if 1 <= index <= len(ready_devices):
                return ready_devices[index - 1]

        if choice in serial_map:
            return serial_map[choice]

        print(f"{C_YELLOW}⚠️  Lựa chọn không hợp lệ. Vui lòng nhập số từ 1 đến {len(ready_devices)} hoặc 'q'.{C_RESET}")


def select_adb_device(serial: str | None = None) -> AdbDevice:
    """Xác định và kiểm tra trạng thái thiết bị ADB mục tiêu."""
    devices = list_adb_devices()

    if serial:
        matched = next((d for d in devices if d.serial == serial), None)
        if matched is None:
            available = ", ".join(d.serial for d in devices) if devices else "không có thiết bị nào"
            raise ModCLIError(
                title=f"Không tìm thấy thiết bị ADB '{serial}'",
                reason=f"Serial `{serial}` không nằm trong danh sách thiết bị đang kết nối ({available}).",
                suggestion="Chạy `adb devices` để kiểm tra lại chính xác mã serial của thiết bị.",
            )
        if matched.state != "device":
            raise ModCLIError(
                title=f"Thiết bị '{serial}' chưa sẵn sàng ({matched.state})",
                reason=f"Thiết bị `{serial}` hiện ở trạng thái `{matched.state}` nên không thể thực thi lệnh `adb shell`.",
                suggestion=(
                    "Nếu trạng thái là `unauthorized`, hãy mở màn hình điện thoại và bấm 'Allow USB debugging'.\n"
                    "💡 Nếu là `offline`, thử rút cắm lại cáp USB hoặc chạy `adb reconnect`."
                ),
            )
        return matched

    if not devices:
        raise ModCLIError(
            title="Không tìm thấy thiết bị Android nào",
            reason="`adb devices` không phát hiện thiết bị hoặc máy ảo nào đang kết nối.",
            suggestion="Kiểm tra cáp USB, bật Developer Options → USB Debugging trên thiết bị rồi thử lại.",
        )

    ready_devices = [d for d in devices if d.state == "device"]
    if not ready_devices:
        states_summary = ", ".join(f"`{d.serial}` ({d.state})" for d in devices)
        raise ModCLIError(
            title="Thiết bị ADB chưa ở trạng thái sẵn sàng",
            reason=f"Các thiết bị phát hiện được đều chưa sẵn sàng: {states_summary}.",
            suggestion=(
                "Nếu thấy `unauthorized`, hãy xác nhận hộp thoại 'Allow USB debugging' trên màn hình Android.\n"
                "💡 Nếu thấy `offline`, thử cắm lại cáp hoặc chạy `adb kill-server && adb devices`."
            ),
        )

    if len(ready_devices) == 1:
        selected = ready_devices[0]
        print(f"{C_GRAY}>>> Đang nhắm tới thiết bị ADB: {C_CYAN}{_format_device_label(selected)}{C_RESET}")
        return selected

    selected = _prompt_select_device(ready_devices)
    print(f"{C_GRAY}>>> Đã chọn thiết bị ADB: {C_CYAN}{_format_device_label(selected)}{C_RESET}")
    return selected


def run_adb_shell(shell_args: list[str], serial: str | None = None, timeout: int = 15) -> subprocess.CompletedProcess:
    """Thực thi lệnh `adb [-s <serial>] shell ...` và xử lý lỗi chuẩn hóa."""
    adb_path = ensure_adb_available()
    cmd = [adb_path]
    if serial:
        cmd.extend(["-s", serial])
    cmd.append("shell")
    cmd.extend(shell_args)

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ModCLIError(
            title="Hết thời gian chờ lệnh ADB",
            reason=f"Lệnh `{' '.join(cmd)}` vượt quá {timeout} giây không phản hồi.",
            suggestion="Kiểm tra kết nối USB/mạng của thiết bị Android rồi thử lại.",
        ) from exc

    if result.returncode != 0:
        details = (result.stderr or result.stdout or "").strip()
        raise ModCLIError(
            title="Lệnh ADB thực thi thất bại",
            reason=f"Lệnh `{' '.join(cmd)}` trả về mã lỗi {result.returncode}.",
            suggestion="Kiểm tra quyền USB Debugging hoặc kết nối của thiết bị rồi thử lại.",
            details=details,
        )

    return result
