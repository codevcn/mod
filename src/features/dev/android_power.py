"""Nghiệp vụ điều khiển chế độ luôn sáng màn hình Android khi cắm sạc qua ADB."""

import sys

from features.dev.adb_helper import (
    C_BOLD,
    C_CYAN,
    C_GRAY,
    C_GREEN,
    C_RESET,
    C_YELLOW,
    run_adb_shell,
    select_adb_device,
)
from utils.errors import ModCLIError

# Danh sách lựa chọn kết nối chuẩn của Android `svc power stayon`
CONNECTION_OPTIONS = [
    {
        "key": "usb",
        "svc_arg": "usb",
        "expected": "2",
        "label": "usb      — Sạc qua USB (USB Debugging / cổng máy tính)",
        "success_msg": "Đã bật chế độ luôn sáng khi sạc USB",
    },
    {
        "key": "ac",
        "svc_arg": "ac",
        "expected": "1",
        "label": "ac       — Sạc nguồn điện AC (Adapter)",
        "success_msg": "Đã bật chế độ luôn sáng khi sạc AC",
    },
    {
        "key": "wireless",
        "svc_arg": "wireless",
        "expected": "4",
        "label": "wireless — Sạc không dây (Wireless)",
        "success_msg": "Đã bật chế độ luôn sáng khi sạc không dây",
    },
    {
        "key": "all",
        "svc_arg": "true",
        "expected": "7",
        "label": "all      — Tất cả nguồn sạc (USB + AC + Wireless)",
        "success_msg": "Đã bật chế độ luôn sáng cho mọi nguồn sạc",
    },
]

CONNECTION_MAP = {opt["key"]: opt for opt in CONNECTION_OPTIONS}
# Cho phép alias `--connection true` map về `all` cho người quen cờ gốc của `svc power stayon`
CONNECTION_ALIASES = {"true": "all"}


def _parse_android_power_args(args: list[str], action_name: str) -> tuple[str | None, str | None]:
    """Parse cờ `--connection` / `-c` và `--serial` / `-s`."""
    connection: str | None = None
    serial: str | None = None

    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ("--connection", "-c"):
            if i + 1 >= len(args) or args[i + 1].startswith("-"):
                raise ModCLIError(
                    title="Thiếu giá trị cho cờ --connection",
                    reason=f"Lệnh `mod dev {action_name}` cần truyền loại kết nối sau cờ `{arg}`.",
                    suggestion="Các giá trị hỗ trợ: `usb`, `ac`, `wireless`, `all` (ví dụ: `--connection usb`).",
                )
            connection = args[i + 1].strip().lower()
            i += 2
        elif arg.startswith("--connection="):
            connection = arg.split("=", 1)[1].strip().lower()
            if not connection:
                raise ModCLIError(
                    title="Giá trị --connection bị rỗng",
                    reason="Không được để trống giá trị sau `--connection=`.",
                    suggestion="Ví dụ hợp lệ: `--connection=usb`.",
                )
            i += 1
        elif arg in ("--serial", "-s"):
            if i + 1 >= len(args) or args[i + 1].startswith("-"):
                raise ModCLIError(
                    title="Thiếu mã serial thiết bị sau cờ -s/--serial",
                    reason=f"Cần truyền mã serial của thiết bị ADB sau `{arg}`.",
                    suggestion="Chạy `adb devices` để lấy mã serial (ví dụ: `-s emulator-5554`).",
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
            raise ModCLIError(
                title=f"Tham số không hợp lệ: '{arg}'",
                reason=f"Action `mod dev {action_name}` không hỗ trợ tham số `{arg}`.",
                suggestion=(
                    f"Cú pháp: `mod dev {action_name} [--connection <usb|ac|wireless|all>] [-s <serial>]`\n"
                    f"💡 Gõ `mod dev {action_name} --info` để xem tài liệu chi tiết."
                ),
            )

    return connection, serial


def _resolve_connection_option(raw_connection: str) -> dict:
    """Chuẩn hóa tên loại kết nối và trả về cấu hình tương ứng."""
    normalized = CONNECTION_ALIASES.get(raw_connection.lower(), raw_connection.lower())
    option = CONNECTION_MAP.get(normalized)
    if option is None:
        valid_keys = ", ".join(f"`{opt['key']}`" for opt in CONNECTION_OPTIONS)
        raise ModCLIError(
            title=f"Loại kết nối không hợp lệ: '{raw_connection}'",
            reason=f"Chế độ kết nối `{raw_connection}` không nằm trong các lựa chọn chuẩn của Android.",
            suggestion=f"Vui lòng chọn một trong các giá trị: {valid_keys}.",
        )
    return option


def _prompt_connection_type() -> dict:
    """Hiển thị menu tương tác đánh số thứ tự để chọn loại kết nối Android."""
    if not sys.stdin.isatty():
        raise ModCLIError(
            title="Thiếu cờ --connection trong môi trường không tương tác",
            reason="`mod dev aroid-keep` cần biết loại kết nối sạc nhưng không thể mở menu chọn do thiếu TTY.",
            suggestion="Truyền trực tiếp cờ `--connection <usb|ac|wireless|all>`, ví dụ: `mod dev aroid-keep --connection usb`.",
        )

    print(f"\n{C_CYAN}{C_BOLD}🔌 CHỌN LOẠI KẾT NỐI SẠC ANDROID (STAY ON){C_RESET}")
    print(f"{C_GRAY}{'─' * 65}{C_RESET}")
    for idx, opt in enumerate(CONNECTION_OPTIONS, start=1):
        print(f"  {C_GREEN}[{idx}]{C_RESET} {opt['label']}")
    print(f"  {C_YELLOW}[q]{C_RESET} Hủy thao tác")
    print(f"{C_GRAY}{'─' * 65}{C_RESET}")

    while True:
        try:
            choice = input(f"Nhập số thứ tự (1..{len(CONNECTION_OPTIONS)}) hoặc tên kết nối ('q' để hủy): ").strip().lower()
        except EOFError as exc:
            raise KeyboardInterrupt from exc

        if not choice or choice in ("q", "quit", "exit"):
            raise KeyboardInterrupt

        if choice.isdigit():
            index = int(choice)
            if 1 <= index <= len(CONNECTION_OPTIONS):
                return CONNECTION_OPTIONS[index - 1]

        normalized = CONNECTION_ALIASES.get(choice, choice)
        if normalized in CONNECTION_MAP:
            return CONNECTION_MAP[normalized]

        print(
            f"{C_YELLOW}⚠️  Lựa chọn không hợp lệ. Vui lòng nhập 1..{len(CONNECTION_OPTIONS)}, "
            f"tên kết nối (usb/ac/wireless/all) hoặc 'q'.{C_RESET}"
        )


def _read_stay_on_value(serial: str) -> str:
    """Đọc giá trị `stay_on_while_plugged_in` hiện tại trên thiết bị Android."""
    res = run_adb_shell(["settings", "get", "global", "stay_on_while_plugged_in"], serial=serial)
    return res.stdout.strip()


def run_aroid_keep(args: list[str]) -> int:
    """Bật chế độ giữ sáng màn hình khi cắm sạc (`svc power stayon <type>`)."""
    raw_connection, serial = _parse_android_power_args(args, "aroid-keep")
    option = _resolve_connection_option(raw_connection) if raw_connection else _prompt_connection_type()

    device = select_adb_device(serial=serial)
    svc_cmd = ["svc", "power", "stayon", option["svc_arg"]]

    print(f">>> Đang chạy: adb -s {device.serial} shell {' '.join(svc_cmd)}")
    run_adb_shell(svc_cmd, serial=device.serial)

    raw_value = _read_stay_on_value(device.serial)
    normalized_value = "0" if raw_value in ("", "null") else raw_value

    if normalized_value == option["expected"]:
        print(
            f"{C_GREEN}{C_BOLD}✅ Thành công:{C_RESET} {option['success_msg']} "
            f"{C_GRAY}(stay_on_while_plugged_in = {raw_value}){C_RESET}."
        )
        return 0

    raise ModCLIError(
        title="Xác minh trạng thái stay_on_while_plugged_in thất bại",
        reason=(
            f"Đã chạy `adb shell {' '.join(svc_cmd)}` nhưng giá trị kiểm tra "
            f"`stay_on_while_plugged_in` là `{raw_value}` thay vì `{option['expected']}`."
        ),
        suggestion="Kiểm tra lại quyền Developer Options hoặc thử mở khóa màn hình thiết bị trước khi chạy lại.",
    )


def run_aroid_shut(args: list[str]) -> int:
    """Tắt chế độ giữ sáng màn hình khi cắm sạc (`svc power stayon false`)."""
    raw_connection, serial = _parse_android_power_args(args, "aroid-shut")
    if raw_connection:
        # Validate tên kết nối nếu user truyền kèm cờ --connection cho đồng nhất cú pháp
        option = _resolve_connection_option(raw_connection)
        if option["key"] != "all":
            print(
                f"{C_YELLOW}ℹ️  Lưu ý:{C_RESET} Lệnh `adb shell svc power stayon false` sẽ tắt toàn bộ "
                f"chế độ giữ sáng khi cắm sạc (bao gồm `{option['key']}`) về `0`."
            )

    device = select_adb_device(serial=serial)
    svc_cmd = ["svc", "power", "stayon", "false"]

    print(f">>> Đang chạy: adb -s {device.serial} shell {' '.join(svc_cmd)}")
    run_adb_shell(svc_cmd, serial=device.serial)

    raw_value = _read_stay_on_value(device.serial)
    normalized_value = "0" if raw_value in ("", "null") else raw_value

    if normalized_value == "0":
        print(
            f"{C_GREEN}{C_BOLD}✅ Thành công:{C_RESET} Đã tắt chế độ luôn sáng khi cắm sạc "
            f"{C_GRAY}(stay_on_while_plugged_in = {raw_value}){C_RESET}."
        )
        return 0

    raise ModCLIError(
        title="Xác minh tắt stay_on_while_plugged_in thất bại",
        reason=(
            f"Đã chạy `adb shell svc power stayon false` nhưng `stay_on_while_plugged_in` "
            f"vẫn trả về `{raw_value}` thay vì `0`."
        ),
        suggestion="Kiểm tra lại kết nối ADB hoặc đặt thủ công bằng `adb shell settings put global stay_on_while_plugged_in 0`.",
    )
