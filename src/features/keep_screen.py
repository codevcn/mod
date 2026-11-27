import os
import sys
import ctypes
import msvcrt
import time
from pathlib import Path

# Cấu hình UTF-8 cho Windows Console
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from utils.errors import ModCLIError, handle_cli_error

# Các hằng số cho SetThreadExecutionState của Windows API
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002

def main():
    if sys.platform != "win32":
        handle_cli_error(
            ModCLIError(
                title="Không hỗ trợ hệ điều hành",
                reason="Tính năng `keep-screen` sử dụng Windows API (`SetThreadExecutionState`), chỉ hỗ trợ trên Windows.",
                suggestion="Chạy lệnh này trên môi trường Windows 10/11.",
            )
        )

    print(">>> Đang cấu hình hệ thống...")
    
    # Yêu cầu hệ thống giữ màn hình luôn sáng
    success = ctypes.windll.kernel32.SetThreadExecutionState(
        ES_CONTINUOUS | ES_DISPLAY_REQUIRED | ES_SYSTEM_REQUIRED
    )
    
    if not success:
        handle_cli_error(
            ModCLIError(
                title="Không thể giữ màn hình luôn sáng",
                reason="Lời gọi Windows API `SetThreadExecutionState` bị từ chối.",
                suggestion="Kiểm tra lại chính sách nguồn (Power Policy) hoặc quyền thực thi của terminal.",
            )
        )

    print(">>> [SUCCESS] Đã kích hoạt chế độ giữ màn hình luôn sáng.")
    print(">>> Nhấn phím 'q' hoặc tổ hợp 'Ctrl+C' để thoát và trả lại cài đặt ban đầu.\n")

    try:
        while True:
            if msvcrt.kbhit():
                # Bắt phím nhấn
                char = msvcrt.getch().decode("utf-8", errors="ignore").lower()
                if char == 'q':
                    print("\n>>> Đã nhận lệnh dừng từ phím 'q'.")
                    break
            # Nghỉ ngắn để không ngốn CPU
            time.sleep(0.1)
    except KeyboardInterrupt:
        print("\n>>> Đã nhận lệnh dừng từ 'Ctrl+C'.")
    finally:
        # Xóa các cờ, khôi phục lại trạng thái sleep mặc định của hệ thống
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
        print(">>> Đã khôi phục cài đặt hệ thống. Tắt chương trình.")

if __name__ == "__main__":
    main()
