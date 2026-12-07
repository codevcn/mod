# Keyboard Lock (`mod lock-keyboard` / `mod run lock-keyboard`)

Công cụ khóa và mở khóa bàn phím tạm thời trên Windows 11 sử dụng **Native Win32 API** (`WH_KEYBOARD_LL` + Windows Named Mutex/Events), thuần Python Standard Library (zero third-party dependencies).

## Cú pháp nhanh

```bash
mod lock-keyboard                  # Khóa bàn phím ngay (tự mở sau 300 giây)
mod run lock-keyboard              # Tên lệnh đầy đủ trong nhóm 'run'
mod lock-keyboard --timeout 600    # Khóa bàn phím với timeout 600 giây
mod lock-keyboard unlock           # Mở khóa bàn phím ngay lập tức
mod lock-keyboard toggle           # Đảo trạng thái khóa <-> mở khóa
mod lock-keyboard status           # Kiểm tra trạng thái: LOCKED | UNLOCKED | STARTING | STOPPING
mod lock-keyboard launchers        # Mở thư mục chứa 4 file .bat để dùng bằng chuột
```

## Launcher dùng chuột (`launchers/`)

Double-click trực tiếp các file trong `src/features/lock_keyboard/launchers/`:
- `lock.bat` / `unlock.bat` / `toggle.bat`: Chạy qua `pythonw.exe` (không mở cửa sổ console).
- `status.bat`: Hiển thị trạng thái hiện tại trên console để đọc bằng mắt.

## Kiến trúc & Cơ chế đồng bộ (Win32)

```mermaid
flowchart LR
    CLI["mod lock-keyboard / .bat"] -->|"Spawn detached worker"| W["Worker (pythonw.exe)"]
    W -->|"CreateMutexW"| M["Local\\ModCLI_KeyboardLock_Instance_Mutex_v1"]
    W -->|"SetWindowsHookExW(WH_KEYBOARD_LL)"| H["Low-Level Keyboard Hook"]
    W -->|"SetEvent"| R["Local\\ModCLI_KeyboardLock_Ready_Event_v1"]
    W -->|"MsgWaitForMultipleObjectsEx + PeekMessageW"| L["Event-driven Wait (~0% CPU)"]
    U["mod lock-keyboard unlock / unlock.bat"] -->|"SetEvent"| S["Local\\ModCLI_KeyboardLock_Stop_Event_v1"]
    S -->|"Wake & UnhookWindowsHookEx"| W
```

```mermaid
sequenceDiagram
    participant User as Người dùng / Chuột
    participant CLI as CLI / Launcher
    participant Worker as Worker (pythonw)
    participant Win32 as Windows Kernel & User32

    User->>CLI: Chạy mod lock-keyboard
    CLI->>Worker: Khởi chạy nền (--worker --timeout 300)
    Worker->>Win32: CreateMutexW + SetWindowsHookExW(WH_KEYBOARD_LL)
    Worker->>Win32: SetEvent(ReadyEvent)
    CLI-->>User: Trả prompt ngay (LOCKED)
    Note over Worker,Win32: Chờ StopEvent hoặc deadline monotonic (300s)
    User->>CLI: Double-click unlock.bat
    CLI->>Win32: SetEvent(StopEvent)
    Win32-->>Worker: Đánh thức MsgWaitForMultipleObjectsEx
    Worker->>Win32: ResetEvent(Ready) + UnhookWindowsHookEx + ReleaseMutex
    Worker-->>CLI: Kết thúc tiến trình sạch sẽ
```

## Cơ chế an toàn & Khôi phục khẩn cấp

1. **Tự động mở khóa (Automatic Unlock):** Luôn giới hạn tối đa theo `time.monotonic()` (mặc định `300s`, tối đa `86400s`).
2. **Chuột/Touchpad không bị khóa:** Không sử dụng `BlockInput()`, chỉ cài `WH_KEYBOARD_LL`.
3. **Chống kẹt phím Modifier:** Ghi nhận các phím `Ctrl`/`Shift`/`Alt`/`Win` đang giữ trước thời điểm khóa để cho phép `KEYUP` tương ứng hoàn tất tự nhiên.
4. **Khôi phục khẩn cấp bằng Task Manager:** Nhấn `Ctrl + Alt + Del` (Secure Attention Sequence luôn vượt qua mọi user-mode hook), mở **Task Manager** bằng chuột → kết thúc tiến trình `pythonw.exe` / `python.exe` đang chạy `lock_keyboard.py` (Windows kernel tự động gỡ hook và thu hồi Mutex).

## Giới hạn kỹ thuật (Known Limitations)

- Công cụ chỉ chặn input ở **cấp phần mềm** trong phạm vi `WH_KEYBOARD_LL` của Windows user-mode desktop hiện tại; **không** vô hiệu hóa phần cứng bàn phím và **không** thay thế việc tắt nguồn khi tháo lắp/sửa chữa phần cứng.
- Secure Attention Sequence (`Ctrl + Alt + Del`), màn hình UAC Secure Desktop, khóa màn hình Windows (`Win + L`), và một số sự kiện cấp firmware/driver đặc biệt nằm ngoài phạm vi chặn của hook.
- Do Windows áp đặt `LowLevelHooksTimeout`, không có API cho tiến trình ngoài xác nhận tuyệt đối OS chưa tự gạt hook giữa chừng; trạng thái `LOCKED` phản ánh tiến trình chủ đang nắm giữ Mutex và đã báo hiệu `ReadyEvent`.
