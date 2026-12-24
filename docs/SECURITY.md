# Security & Hardening Notes — Mod CLI

Tài liệu này mô tả trung thực trạng thái bảo mật, các biện pháp bảo vệ đang áp dụng và các giới hạn hiện có của **Mod CLI (`mod`)**.

## 1. Bí mật runtime (`.env`)

- **Cơ chế lưu trữ hiện tại:** Các token/khóa API (ví dụ `GITHUB_GIST_TOKEN`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `NTFY_TOKEN`) được lưu dưới dạng **văn bản thuần (plaintext)** trong `%APPDATA%\ModCLI\.env` (Dev Mode có fallback sang `<repo>\.env`). Điều này giữ khả năng tương thích đơn giản và minh bạch cho người dùng tự quản lý, nhưng **không được mã hóa ở trạng thái nghỉ (at rest)**.
- **Khuyến nghị bảo vệ trên Windows:**
  - Tuyệt đối không commit file `.env` lên Git hoặc chia sẻ file này vào issue, log, ảnh chụp màn hình hay công cụ AI bên ngoài.
  - Giới hạn quyền truy cập (Windows ACL) trên `%APPDATA%\ModCLI\.env`, sau đó **kiểm tra lại ACL hiệu lực** (lưu ý tắt inheritance và `/grant:r` không tự động xóa mọi explicit ACE đã tồn tại trước đó — cần kiểm tra với `icacls` không tham số để đảm bảo không còn tài khoản/nhóm ngoài dự kiến):
    ```powershell
    icacls "$env:APPDATA\ModCLI\.env" /inheritance:r /grant:r "$($env:USERNAME):(R,W)"
    icacls "$env:APPDATA\ModCLI\.env"
    ```
  - Dùng token theo nguyên tắc **least privilege** (ví dụ GitHub PAT chỉ cấp quyền `gist` khi dùng `mod gist`), đặt thời hạn hết hạn và thu hồi/xoay vòng ngay khi nghi lộ.

## 2. Tính toàn vẹn bản phát hành: SHA-256 vs Authenticode

- Mỗi bản phát hành trên GitHub Releases đính kèm **`SHA256SUMS.txt`**. Lệnh `mod update` luôn tải và đối chiếu **SHA-256** trước khi giải nén hoặc khởi chạy trình cài đặt; tệp sai mã băm sẽ bị xóa ngay lập tức.
- **Giới hạn quan trọng:** Các tệp phát hành (`ModCLI-Setup-v*.exe`, `mod.exe`, `modw.exe`) **hiện chưa được ký chữ ký số Authenticode** (không có chứng chỉ code-signing).
  - SHA-256 giúp kiểm tra tính toàn vẹn tệp so với tệp checksum đi kèm, **không thay thế chữ ký số xác thực danh tính nhà phát hành** và không ngăn cảnh báo SmartScreen trên Windows.
  - Người dùng cần tải bộ cài trực tiếp từ repository chính thức `https://github.com/codevcn/mod/releases` và cân nhắc kiểm tra mã nguồn khi chạy trong môi trường yêu cầu cao.

## 3. Các lớp bảo vệ an toàn đã áp dụng (P0–P1)

1. **Cập nhật Portable an toàn (Transactional Staging & Rollback):**
   - Bản Portable kiểm tra reparse point/symlink, đường dẫn disjoint, từ chối cập nhật nếu `MOD_DATA_DIR` nằm trong thư mục ứng dụng, dùng exclusive lock và tạo thư mục làm việc duy nhất cùng volume (`exist_ok=False`, không xóa recovery dir cũ).
   - Worker PowerShell ngoài thư mục ứng dụng ghi `recovery-state.json` nguyên tử trước/sau mỗi bước swap, parse chính xác phiên bản từ `mod.exe --version` kèm timeout hữu hạn, hỗ trợ đối chiếu phục hồi khi gián đoạn (`reconcile_interrupted_update`) và tự động rollback về bản cũ nếu bước thay thế hoặc xác minh thất bại. Backup được **giữ nguyên** nếu giao dịch chưa hoàn tất.
2. **Loại bỏ `shell=True` & siết chặt `cmd.exe` adapter:**
   - Các lệnh gọi tiến trình hệ thống (`System32`), IDE và trình mở file dùng argument list tường minh với `shell=False` qua `src/utils/process_exec.py`.
   - Tệp `.cmd`/`.bat` bắt buộc phải chạy qua `System32\cmd.exe /d /s /v:off /c` (không tin `COMSPEC` tùy ý, tắt AutoRun & delayed expansion), chặn ký tự xuống dòng/null/`"`/`%`/`!` và bao ngoặc kép an toàn.
3. **An toàn thao tác file phá hủy / đổi tên hàng loạt:**
   - `mod file delete`, `mod file keep` và `mod file rename` hỗ trợ `--dry-run` (không bao giờ sửa filesystem kể cả khi kèm `-y`/`--yes`), kiểm tra chặt extension/prefix (không dùng `glob`, chặn traversal/symlink/reparse point/tên thiết bị Windows), hỗ trợ `--` cho đối số bắt đầu bằng `-`, hiển thị trước kế hoạch thao tác và hỏi xác nhận mặc định `[y/N]`.
   - `mod file rename` phát hiện xung đột đích trước khi đổi tên, revalidate trước khi thực thi, tạo tên tạm ngẫu nhiên không va chạm (`secrets.token_hex`) và rollback theo thứ tự ngược kể cả khi nhận `KeyboardInterrupt` (mã thoát `130`).
4. **Quyền riêng tư lịch sử REPL (`.mod_history`):**
   - Áp dụng **persist-by-allowlist** fail-closed: từ chối `--flag=value` inline, chặn `--info`/`--help` trên token chưa nhận diện, không lưu thông tin xác thực proxy, token, password, cờ chứa nội dung nhạy cảm hay lệnh chưa phân loại được.
   - Khi nạp `.mod_history` cũ, các dòng không đạt allowlist sẽ bị lọc bỏ và ghi đè nguyên tử ngay khi đọc (không tạo bản sao backup plaintext chứa secret).
5. **Quyền riêng tư CLI Monitor (`mod_monitor.db`):**
   - Chỉ lưu `type`, `action` và tên `flag` nằm trong **allowlist theo `(cmd_type, action)`** (`ACTION_FLAG_ALLOWLIST` / `TYPE_FLAG_ALLOWLIST` trong `src/features/monitor/schema.py`), phân biệt flag có nhận giá trị để không hiểu nhầm giá trị giống flag thành tên flag, fail-closed ở cả lúc chuẩn hóa lẫn lúc worker nền giải mã payload (`MonitorEvent.from_dict`).
