<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/branding/logos/mod-wordmark-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./docs/branding/logos/mod-wordmark-light.svg">
    <img alt="Mod CLI — Modular Grid Prompt Logo" src="./docs/branding/logos/mod-wordmark-light.svg" width="420">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/codevcn/mod/releases/latest">
    <img src="https://img.shields.io/badge/release-v3.2.0-0f172a?style=flat-square&logo=github" alt="Latest release v3.0.1">
  </a>
  <img src="https://img.shields.io/badge/platform-Windows%2010%20%7C%2011%20(x64)-0078D6?style=flat-square&logo=windows" alt="Windows x64">
  <img src="https://img.shields.io/badge/python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.12+">
  <img src="https://img.shields.io/badge/installer-PyInstaller%20%2B%20Inno%20Setup-0f172a?style=flat-square" alt="PyInstaller + Inno Setup">
  <a href="./LICENSE">
    <img src="https://img.shields.io/badge/license-MIT-green?style=flat-square" alt="MIT License">
  </a>
</p>

<h1 align="center">Mod CLI (<code>mod</code>)</h1>

<p align="center">
  <strong>Bộ công cụ dòng lệnh hợp nhất &amp; Interactive REPL cho Windows</strong> — gom thao tác tệp/thư mục, AI Skills &amp; MCP, đồng bộ Google Drive, GitHub Gist, nén thư mục, thông báo đa kênh, điều khiển Android ADB/scrcpy và khóa bàn phím Win32 vào một lệnh duy nhất: <code>mod &lt;type&gt; &lt;action&gt; [args...]</code>.
</p>

---

## Tính Năng Nổi Bật

- **Đóng gói độc lập cho người dùng cuối (Standalone Windows Installer):** Phát hành dưới dạng PyInstaller `--onedir` (`mod.exe` + worker nền `modw.exe`) kèm bộ cài Inno Setup (`ModCLI-Setup-v<version>.exe`, phiên bản hiện hành `v3.0.1`).
- **Cô lập cấu hình 2 tầng (Zero Hardcoded Paths):** Toàn bộ tài nguyên chỉ đọc nằm trong gói cài đặt, còn cấu hình người dùng (`setup-config.json`, `.env`, `.mod_history`, alias, note) lưu tách biệt trong `%APPDATA%\ModCLI` và quản lý qua `mod setup-config`.
- **Điều phối In-Process & REPL thông minh:** 61 entrypoint tính năng đăng ký tĩnh trong `features/registry.py`, chạy trực tiếp trong tiến trình với Tab Autocomplete đa tầng và lịch sử an toàn theo allowlist (`↑`/`↓`).
- **Quản lý AI Skills, MCP & Prompts:** Cài đặt và bật/tắt tự động gọi cho `.agents/skills` theo project hoặc Global AI Agent (`Antigravity`, `OpenAI Codex`, `Claude Code`), quản lý file cấu hình MCP và quản lý thư viện prompt (`mod prompt`).
- **CLI Monitor cục bộ (Local Telemetry):** Theo dõi tần suất dùng từng `type`, `action` và flag theo allowlist (không lưu giá trị nhạy cảm), ghi nền bất đồng bộ vào SQLite (`mod monitor setup/start/stop/file-path/report/reset`) và xuất báo cáo `txt` / `md` / `html` offline.
- **Tự động hóa Git, GitHub Gist & Google Drive:** Mở repository trên trình duyệt (`mod git remote --open`), tải folder/file đơn lẻ từ GitHub không cần clone (`mod git dl-folder` / `dl-file`), quản lý & kiểm toán dung lượng GitHub Gist (`mod gist`), đồng bộ/chia sẻ link Google Drive (`mod gdrive`).
- **Tiện ích Hệ điều hành & Developer:** Khóa bàn phím Win32 `WH_KEYBOARD_LL` kèm `.bat` launcher chạy độc lập (`mod lock-keyboard`), thông báo đa kênh `ntfy` / `Telegram` / `Windows Toast` có âm thanh, giữ sáng màn hình, tạo mã QR PNG, tìm kiếm DFS cắt tỉa thư mục rác, nén thư mục có tiến độ `%` / `ETA` và điều khiển Android (`adb`, `scrcpy`).
- **Tự chẩn đoán & Tự tài liệu hóa:** Kiểm tra sức khỏe toàn diện qua `mod doctor`, tra cứu chi tiết cú pháp với `--info` / `--help` hoặc tìm kiếm nhanh với `mod ls` / `mod seek`.

---

## Mục Lục

- [Tech Stack](#tech-stack)
- [Yêu Cầu Hệ Thống (Prerequisites)](#yêu-cầu-hệ-thống-prerequisites)
- [Cài Đặt & Bắt Đầu Nhanh (Getting Started)](#cài-đặt--bắt-đầu-nhanh-getting-started)
- [Kiến Trúc Hệ Thống (Architecture)](#kiến-trúc-hệ-thống-architecture)
- [Cấu Hình & Biến Môi Trường](#cấu-hình--biến-môi-trường)
- [Bảng Tra Cứu Lệnh & Chế Độ REPL](#bảng-tra-cứu-lệnh--chế-độ-repl)
- [Đóng Gói & Phát Hành Production](#đóng-gói--phát-hành-production)
- [Kiểm Thử (Testing)](#kiểm-thử-testing)
- [Xử Lý Sự Cố (Troubleshooting)](#xử-lý-sự-cố-troubleshooting)
- [Bộ Nhận Diện Thương Hiệu & Tài Liệu Tham Khảo](#bộ-nhận-diện-thương-hiệu--tài-liệu-tham-khảo)

---

## Tech Stack

| Thành phần | Công nghệ / Thư viện | Vai trò trong hệ thống |
| :--- | :--- | :--- |
| **Runtime & Ngôn ngữ** | Python 3.12+ (Windows UTF-8) | Nền tảng cốt lõi và thực thi script in-process |
| **CLI & Giao diện Terminal** | Custom manual parser, `msvcrt`, `rich >= 13.0.0`, `colorama >= 0.4.6` | Giữ nguyên tham số forward, bảng Rich, tô màu ANSI & REPL Tab completion |
| **Catalog & Cấu hình** | `PyYAML >= 6.0.1`, `python-dotenv >= 1.0.1` | Đọc catalog `app_features.yml` (`--info` / `seek`) và nạp bí mật `.env` |
| **Mạng & Đám mây** | `requests >= 2.31.0`, `gdown >= 5.2.0` | API GitHub Gist, Telegram Bot, Ntfy, proxy check và tải Google Drive |
| **Hình ảnh & Mã QR** | `qrcode >= 7.4.2`, `Pillow >= 10.0.0` | Tạo mã QR PNG và sinh bộ icon đa độ phân giải `modcli.ico` |
| **Tích hợp Windows** | `ctypes` (`user32`, `kernel32`, `winmm`), `BurntToast` | Hook bàn phím `WH_KEYBOARD_LL`, `SetThreadExecutionState`, phát audio & Toast |
| **Đóng gói & Cài đặt** | PyInstaller 6 (`--onedir`), Inno Setup 6 (`ISCC.exe`) | Tạo `mod.exe` / `modw.exe` và bộ cài đặt `ModCLI-Setup-v<version>.exe` |

---

## Yêu Cầu Hệ Thống (Prerequisites)

### Đối với Người dùng cuối (Bản cài đặt Windows / Portable)
- **Hệ điều hành:** Windows 10 hoặc Windows 11 (64-bit). **Không cần cài Python.**
- **Công cụ CLI ngoài (tùy chọn theo lệnh sử dụng):** `rclone` (`mod gdrive`), `cloudflared` (`mod tunnel`), `adb` & `scrcpy` (`mod dev` / `mod aroidkeep`), `code` (`mod code` / `-c`), PowerShell module `BurntToast` (`mod notify --channel toast`).

### Đối với Lập trình viên (Dev Mode & Tự Build)
- **Python:** >= 3.12 (kèm `py` launcher và `python` trong `PATH`).
- **Git** (cần cho `mod git commit` / `stash` / `remote` ở Dev Mode).
- **PyInstaller `>= 6.x`** và **Inno Setup 6** (chỉ cần khi chạy script đóng gói trong `packaging/`).

---

## Cài Đặt & Bắt Đầu Nhanh (Getting Started)

### Cách 1: Cài đặt cho người dùng cuối (Khuyến nghị)

1. Tải về **`ModCLI-Setup-v<version>.exe`** (hoặc bản giải nén tay **`ModCLI-Portable-v<version>-win64.zip`**, bản phát hành mới nhất hiện là `v3.0.0`; working tree hiện ở `v3.0.1` chưa publish) từ [GitHub Releases](https://github.com/codevcn/mod/releases/latest).
2. Chạy trình cài đặt:
   - Mặc định cài cho người dùng hiện tại tại `%LOCALAPPDATA%\Programs\ModCLI` (không yêu cầu quyền Admin), hoặc chọn cài cho mọi người dùng nếu chạy với quyền nâng cao.
   - Tích tùy chọn **Add Mod CLI install folder to PATH** (bật sẵn) để gọi lệnh `mod` ở mọi thư mục; tùy chọn thêm shortcut Desktop `unlock.bat` nếu dùng tính năng khóa bàn phím.
3. Mở **Terminal / PowerShell mới** và kiểm tra:
   ```powershell
   mod --version
   mod doctor
   mod setup-config
   ```
   Và sau khi đã cài đặt, để kiểm tra hoặc cập nhật lên bản phát hành mới nhất về sau:
   ```powershell
   mod update --check   # Chỉ kiểm tra bản mới trên GitHub Releases
   mod update           # Tải bộ cài, đối chiếu SHA256SUMS.txt & tự khởi chạy trình cập nhật
   ```
   Ví dụ kết quả mong đợi khi chạy `mod --version`:
   ```text
   Mod CLI (mod) v3.2.0 - A modular automation and developer productivity CLI tool.
   ```

### Cách 2: Thiết lập phát triển từ mã nguồn (Dev Mode)

1. Clone repository về máy:
   ```powershell
   git clone https://github.com/codevcn/mod.git
   cd mod
   ```
2. Cài đặt dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
3. Kiểm tra môi trường và tính đồng bộ nội bộ:
   ```powershell
   python src/main.py doctor
   ```
4. *(Tùy chọn)* Thêm thư mục gốc repo vào User `PATH` để dùng `mod.cmd` từ mọi vị trí:
   ```powershell
   $repo = (Get-Location).Path
   $current = [Environment]::GetEnvironmentVariable("Path", "User")
   [Environment]::SetEnvironmentVariable("Path", "$current;$repo", "User")
   ```
   Khởi động lại terminal và chạy `mod --version`.

---

## Kiến Trúc Hệ Thống (Architecture)

### Cấu trúc thư mục dự án

```text
mod/
├── mod.cmd                          # Wrapper Dev Mode gọi `py src\main.py %*`
├── compress.cmd                     # Shortcut nén project (Dev Mode)
├── requirements.txt                 # Dependencies runtime chính thức
├── packaging/                       # Hệ thống đóng gói & nhận diện bộ cài đặt
│   ├── assets/modcli.ico            # Biểu tượng chính thức (Modular Grid Prompt)
│   ├── generate_icon.py             # Sinh .ico & .png từ bản vẽ Pillow phân giải cao
│   ├── modcli.spec                  # Cấu hình PyInstaller --onedir (mod.exe + modw.exe)
│   ├── modcli.iss                   # Script Inno Setup 6 (PATH, shortcuts, uninstall)
│   ├── build_onedir.ps1             # Script build bản portable dist\ModCLI\
│   └── build_installer.ps1          # Script build trọn gói Setup .exe, .zip & SHA256SUMS.txt
├── data/
│   └── media/audio/                 # Âm thanh mặc định cho Windows Toast
├── docs/
│   ├── branding/logos/              # Bộ 8 SVG concepts, lockups & showcase.html
│   └── diagrams/                    # Sơ đồ kiến trúc hệ thống (system-architecture.html)
├── src/
│   ├── main.py                      # Central Dispatcher & routing cấp 1/cấp 2
│   ├── configs/
│   │   ├── app_paths.py             # Phân giải 2 vùng BUNDLE_DIR vs USER_DATA_DIR
│   │   ├── setup_config.py          # Schema & resolver cho setup-config.json
│   │   ├── build_profile.py         # Tách hành vi Dev Mode vs Packaged Mode
│   │   ├── paths.py                 # Xuất hằng số đường dẫn cho toàn bộ feature
│   │   ├── commands.py              # Single Source of Truth cho command/action/security metadata
│   │   └── version.py               # Single Source of Truth cho phiên bản (`3.2.0`)
│   ├── contents/                    # Dữ liệu Read-Only (help.txt, app_features.yml, note.txt...)
│   ├── utils/
│   │   ├── command_handlers.py      # Declarative dispatcher & handler registry
│   │   ├── desktop_ops.py           # Thao tác desktop/OS Windows (Explorer, IDE, Notepad, UniKey)
│   │   ├── inprocess.py             # Chạy feature in-process & làm mới binding cấu hình đã đăng ký tường minh
│   │   ├── process_exec.py          # Helper thực thi tiến trình an toàn (tránh `shell=True`)
│   │   ├── multiline_input.py       # Trình nhập liệu đa dòng dùng chung (init-tree, prompt)
│   │   ├── interactive_cli.py       # REPL + Tab Autocomplete + history allowlist
│   │   ├── errors.py                # Hệ thống Exception & hiển thị lỗi thống nhất
│   │   └── notifications/           # Adapter đa kênh (ntfy, telegram, toast)
│   └── features/
│       ├── registry.py              # Bảng đăng ký tĩnh 61 feature loaders cho PyInstaller
│       ├── monitor/                 # CLI Monitor (setup/start/stop/file-path/report/reset) + SQLite
│       ├── system/                  # Helper nội bộ (_print_feature_description, _git, _statuses...)
│       ├── lock_keyboard/           # Khóa bàn phím Win32 + launchers/*.bat dual-mode
│       ├── sync_to_gdrive/          # Đồng bộ & tải file Google Drive (rclone / gdown)
│       ├── gist/                    # Quản lý & kiểm toán GitHub Gist
│       ├── notify/                  # CLI gửi thông báo đa kênh
│       ├── dev/                     # Công cụ Android ADB & scrcpy
│       └── cloudflare/              # Cloudflare Quick Tunnel wrapper
└── tests/                           # Bộ unit tests tự động (unittest)
```

### Luồng điều phối In-Process & Cô lập 2 tầng

```text
User Input: mod <type> <action> [args...] [--info | --help]
    │
    ▼
mod.exe (Console) / modw.exe (Windowless worker) / mod.cmd (Dev wrapper)
    │
    ▼
src/main.py
    ├── Nếu args[0] == "--internal-lock-worker": chạy thẳng worker khóa phím nền
    ├── Tách dispatcher flags (--version/-v, --info/--des, --help/-h)
    ├── Áp dụng Build Profile (configs/build_profile.py: Dev vs Packaged Mode)
    ├── Nếu không có tham số: khởi chạy REPL (utils/interactive_cli.py)
    └── Điều hướng qua features/registry.py -> utils/inprocess.run_inprocess()
            ├── Tạm gán sys.argv cho script đích
            ├── Bắt SystemExit để trả exit code mà không làm văng REPL
            └── Nếu chạy setup-config: gọi refresh_runtime_path_bindings() đồng bộ PATH tức thì
```

**Phân tách dữ liệu Read-Only & Read-Write (`src/configs/app_paths.py`):**
- **Tài nguyên nội bộ (`BUNDLE_DIR`):** Nằm ở `sys._MEIPASS` (`_internal/`) khi đóng gói hoặc thư mục gốc repo khi chạy Dev Mode (`src/contents/`, `data/media/audio/`).
- **Dữ liệu người dùng (`USER_DATA_DIR`):** Mặc định tại `%APPDATA%\ModCLI` (có thể ghi đè qua `MOD_DATA_DIR`), lưu trữ `setup-config.json`, `.env`, `.mod_history`, `open_aliases.json`, `gdrive_configs.json` và bản chỉnh sửa riêng của `note.txt`.

**Chế độ Packaged Mode vs Dev Mode (`src/configs/build_profile.py`):**
- Khi chạy bản đóng gói (`sys.frozen`) hoặc `MOD_PACKAGED_MODE=1`, các lệnh bảo trì riêng của repo mã nguồn sẽ tự ẩn khỏi `ls`/`seek`/`--info`/REPL và bị chặn khi gọi:
  - `mod compress` (nén cả repo) bị ẩn; **`mod compress folder`** và **`mod compress init-ignore`** vẫn hoạt động đầy đủ.
  - `mod git commit`, `mod git remote`, `mod git stash`, `mod git drop` bị ẩn; **`mod git dl-folder`** và **`mod git dl-file`** vẫn hoạt động đầy đủ.

---

## Cấu Hình & Biến Môi Trường

### 1. Tệp cấu hình người dùng (`%APPDATA%\ModCLI\setup-config.json`)

File được tự động khởi tạo sạch khi chạy lần đầu (không chứa đường dẫn riêng của máy dev) và quản lý qua `mod setup-config`:

```powershell
mod setup-config                                # Mở Wizard thiết lập từng bước
mod setup-config show [-k <keyword>]            # Xem tất cả khóa, nguồn ([USER] / [MẶC ĐỊNH] / [SUY DIỄN])
mod setup-config set skills_dir "D:/AI/SKILLs" [--mkdir|--create] # Đặt khóa (thêm --mkdir/--create/-m/-c để tự tạo thư mục nếu thiếu)
mod setup-config unset skills_dir               # Xóa tùy chỉnh về mặc định
mod setup-config reset [-y]                     # Khôi phục cấu hình mặc định sạch
mod setup-config secrets                        # Hướng dẫn tạo/nạp %APPDATA%\ModCLI\.env
mod setup-config path                           # In vị trí USER_DATA_DIR, setup-config.json và .env active
```

| Nhóm | Khóa (`setup-config.json`) | Biến tương ứng (`configs/paths.py`) | Mặc định | Ghi chú / Env override |
| :--- | :--- | :--- | :--- | :--- |
| **Core** | `appdata_dir` | `APPDATA_FOLDER` | `%APPDATA%\ModCLI` | Ghi đè qua `MOD_APPDATA_DIR` |
| **Core** | `downloads_dir` | `DEFAULT_DOWNLOAD_DIR` | `~/Downloads` | Ghi đè qua `MOD_DOWNLOADS_DIR` |
| **Core** | `chrome_user_data_dir` | `CHROME_USER_DATA_DIR` | `%LOCALAPPDATA%\Google\Chrome\User Data` | Dùng cho `mod folder dld-path` |
| **Dev / Optional** | `skills_dir` | `SKILLS_FOLDER_PATH` | `""` (trống) | Kho AI Skills tập trung (`mod skill`) |
| **Dev / Optional** | `mcp_dir` | `LOCAL_ABSOLUTE_FOLDER_PATH` | `""` (trống) | Kho MCP server templates (`mod mcp set`) |
| **Dev / Optional** | `workspaces_dir`, `vscode_main_ws_dir` | `VSCODE_WORKSPACES_FOLDER`, `VSCODE_MAIN_WS_FOLDER` | `""` / `<workspaces_dir>/main-ws` | Tự suy diễn `main-ws` nếu đặt `workspaces_dir` |
| **Dev / Optional** | `testing_dir`, `testing_js_ts_dir`, `testing_py_dir` | `TESTING_FOLDER`, `TESTING_JS_TS_FOLDER`, `TESTING_PY_FOLDER` | `""` / `js-ts`, `py` | Tự suy diễn nhánh con khi đặt `testing_dir` |
| **Dev / Optional** | `source_files_dir`, `browser_extensions_dir`, `template_replacer_dir`, `nestjs_template_dir`, `express_ts_template_dir`, `unikey_path` | `SOURCE_FILES_FOLDER`, `BROWSER_EXTENSIONS_FOLDER`, ... | `""` (trống) | Các đường dẫn Dev/IDE tùy chọn |
| **Agent / SSH** | `ssh_config_path`, `antigravity_*`, `codex_*`, `claude_*` | `SSH_CONFIG_PATH`, `ANTIGRAVITY_*`, `CODEX_*`, `CLAUDE_*` | Theo thư mục `$HOME` chuẩn | Tự động theo hồ sơ người dùng hiện tại |

### 2. Biến môi trường & Bí mật runtime (`.env`)

Hệ thống ưu tiên nạp `%APPDATA%\ModCLI\.env` (và fallback sang `<repo>\.env` khi chạy Dev Mode):

| Biến môi trường | Bắt buộc | Mặc định / Mô tả |
| :--- | :--- | :--- |
| `MOD_DATA_DIR` | Không | Ghi đè thư mục lưu dữ liệu người dùng (hữu ích cho sandbox/CI test) |
| `MOD_PACKAGED_MODE` | Không | Đặt `1` để giả lập Packaged Mode khi chạy trực tiếp từ nguồn Python |
| `GITHUB_GIST_TOKEN` | Cho `mod gist` | Personal Access Token có quyền `gist` |
| `GITHUB_REQUEST_TIMEOUT` | Không | Timeout gọi GitHub API tính bằng giây (mặc định `15`) |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Cho Telegram | Token & Chat ID dùng bởi `mod notify --channel telegram` |
| `NTFY_SERVER_URL`, `NTFY_TOKEN` | Không | Endpoint & token ntfy tùy chỉnh (mặc định server `https://ntfy.sh`, topic `any-mod-automation-N3RT8P2L`) |

---

## Bảng Tra Cứu Lệnh & Chế Độ REPL

> Chi tiết tham số đầy đủ của toàn bộ các lệnh nằm tại [`src/contents/help.txt`](./src/contents/help.txt) và [`src/contents/app_features.yml`](./src/contents/app_features.yml), hoặc chạy trực tiếp `mod <type> <action> --info`.

### Chế độ tương tác REPL
Gõ `mod` không kèm tham số để mở REPL: hỗ trợ bắt phím thời gian thực (`msvcrt`), nhấn **`Tab`** tự động xoay vòng hoàn thành `Type` / `Action`, phím **`↑`/`↓`** duyệt lịch sử từ `%APPDATA%\ModCLI\.mod_history`, **`h`/`help`** xem hướng dẫn và **`q`/`exit`** để thoát.

### Tóm tắt các nhóm lệnh chính

| Nhóm lệnh (`type`) | Các hành động tiêu biểu |
| :--- | :--- |
| `setup-config`, `paths`, `doctor`, `update` | Wizard & CLI quản lý `setup-config.json`, kiểm tra trạng thái đường dẫn, chẩn đoán hệ thống & tự cập nhật từ GitHub Releases |
| `ls`, `list`, `seek` | Liệt kê tên lệnh (`mod ls -k <kw>`) hoặc tìm kiếm lệnh kèm giải thích (`mod seek <kw>`) |
| `open`, `code`, `edit` | Mở thư mục hệ thống/IDE, quản lý alias đường dẫn cá nhân (`add`, `list`, `rm`, `<alias>`), mở file kèm Focus/Browser (`open file`) |
| `file`, `folder`, `find` | Tạo/đổi tên/xóa/lọc đuôi file hàng loạt (`--dry-run`, `-y/--yes`, rollback cho `rename`), tạo cây linear (`cr-linear`), khởi tạo cấu trúc từ folder tree (`init-tree`), merge thư mục, cấu hình Chrome downloads, tìm kiếm DFS |
| `compress` | `compress folder <path>` (tiến độ `%` / `ETA`, `.compressignore` / JSON config, hủy an toàn bằng `q`/`Esc`/`Ctrl+C`), `compress init-ignore`; Dev Mode có thêm `mod compress` nén cả repo |
| `git`, `gist`, `gdrive` | Tải thư mục/file lẻ từ GitHub repo (`dl-folder`, `dl-file`); Dev Mode có `commit`, `stash`, `drop`, `remote [--open]`; CRUD & kiểm toán GitHub Gist; đồng bộ Google Drive qua `rclone` / `gdown` |
| `skill`, `mcp`, `prompt` | Cài đặt AI Skills vào project (`.agents/skills`) hoặc Global Agent (`agy`, `codex`, `claude`, `all`), `add` từ thư mục/zip/rar, `import`, `find`, `list`, `on-invo` / `off-invo`, mở cấu hình MCP; quản lý thư viện prompt (`ls`, `print`, `seek`, `add`, `open`, `edit [--inline]`, `copy`) |
| `monitor` | Theo dõi tần suất sử dụng cục bộ bằng SQLite (`setup`, `start [-y]`, `stop [-y]`, `file-path`, `report [--format txt\|md\|html]`, `reset`) với flag allowlist & ghi nền không chặn |
| `notify`, `toast` | Gửi thông báo `ntfy` (mặc định), `telegram`, Windows `toast` kèm âm thanh `.mp3`/`.wav` |
| `lock-keyboard`, `keep`, `run` | Khóa/mở khóa bàn phím Windows (`lock`, `unlock`, `toggle`, `status`, `launchers`), giữ sáng màn hình (`keep`), tạo mã QR (`run gen-qr`), giữ server không ngủ (`run keep-awake`), đếm dòng `.srt`, mở UniKey |
| `dev`, `aroidkeep`, `tunnel`, `proxy`, `py`, `print` | Điều khiển Android qua ADB & `scrcpy`, mở Cloudflare Quick Tunnel (`tunnel`), kiểm tra proxy (`proxy test`), tạo venv Python (`py env`), in cURL/OS/Power/Note |
| `package`, `publish`, `production` | **[Dev Mode]** Tự động hóa quy trình đóng gói (`package`), gắn tag SemVer & tạo GitHub Release (`publish`), hoặc chạy tuần tự cả 2 chỉ với 1 lần xác nhận (`production`) |

---

## Đóng Gói & Phát Hành Production

Với môi trường phát triển (**Dev Mode**), bạn có thể dùng trực tiếp 3 lệnh tự động hóa tích hợp sẵn (tự động ẩn trong bản đóng gói người dùng cuối):

| Lệnh Mod CLI | Mô tả tác vụ |
| :--- | :--- |
| `mod package [--skip-tests] [--portable-only] [-y]` | Chạy preflight + audit AST import vs `modcli.spec`/`requirements.txt`, Quality Gates (`compileall`, `unittest`, `doctor`), build PyInstaller `--onedir` + Inno Setup `.exe` + Portable `.zip` + `SHA256SUMS.txt` và smoke test trên `dist\ModCLI\mod.exe` |
| `mod publish [--bump patch\|minor\|major\|none \| --version X.Y.Z] [-m "..."] [--no-assets] [-y]` | Xác minh artifact khớp `vX.Y.Z`, tự commit/push (bỏ qua commit nếu working tree sạch), tạo annotated tag & phát hành GitHub Release kèm Release Notes nhóm theo Conventional Commits |
| `mod production [--bump patch\|minor\|major\|none \| --version X.Y.Z] [-m "..."] [--skip-tests] [-y]` | Chạy tuần tự `package` -> `publish` với **đúng 1 lần hỏi xác nhận** ở đầu quy trình và tự rollback phiên bản nếu bước đóng gói gặp lỗi |

Ngoài ra, các script cấp thấp nằm trong [`packaging/`](./packaging) vẫn có thể gọi thủ công và xuất sản phẩm ra `dist/` (đã được ignore khỏi Git):

| Lệnh PowerShell | Mô tả tác vụ |
| :--- | :--- |
| `python packaging/generate_icon.py --png docs/branding/logos/mod-app-icon-512.png` | Tái tạo biểu tượng `packaging/assets/modcli.ico` (16..256px) và PNG từ hình mẫu Modular Grid Prompt |
| `powershell -ExecutionPolicy Bypass -File .\packaging\build_onedir.ps1` | Build PyInstaller `--onedir` (`dist\ModCLI\mod.exe`, `modw.exe`, `launchers\*.bat`, `_internal\`) và kiểm tra không rò rỉ `.env` / tệp nhạy cảm |
| `powershell -ExecutionPolicy Bypass -File .\packaging\build_installer.ps1` | Chạy build `--onedir`, biên dịch Inno Setup thành `ModCLI-Setup-v<ver>.exe`, đóng gói `ModCLI-Portable-v<ver>-win64.zip` và tạo `SHA256SUMS.txt` trong `dist\installer\` |

---

## Kiểm Thử (Testing)

```powershell
# 1. Kiểm tra biên dịch bytecode toàn bộ mã nguồn và tests
python -m compileall -q src tests

# 2. Chạy toàn bộ bộ unit tests
python -m unittest discover -s tests -v

# 3. Kiểm tra giả lập Packaged Mode từ mã nguồn
$env:MOD_PACKAGED_MODE = "1"; python src/main.py doctor; Remove-Item Env:MOD_PACKAGED_MODE
```

| File test (`tests/`) | Phạm vi bao phủ |
| :--- | :--- |
| `tests/test_setup_config.py` | Phân giải đường dẫn 2 tầng, nạp `setup-config.json`, reload `paths` và không hardcode đường dẫn cá nhân |
| `tests/test_inprocess_and_profile.py` | Điều phối in-process, toàn bộ 61 loaders trong `FEATURE_LOADERS`, lọc/chặn lệnh ở Packaged Mode và worker đóng gói |
| `tests/test_lock_keyboard.py` | Mock Win32 Mutex/Event và kiểm tra vòng đời khóa/mở khóa/trạng thái mà không cài hook thật |
| `tests/test_packaging_artifacts.py` | Kiểm tra tính hợp lệ file `.ico` và đồng bộ phiên bản giữa `version.py`, `modcli.spec` và `modcli.iss` |
| `tests/test_release_pipeline.py` | Kiểm tra SemVer, đồng bộ/rollback version, AST spec/dependency audit, luồng `package`/`publish`/`production` và cô lập Packaged Mode |
| `tests/test_git_download.py` | Kiểm tra `mod git dl-folder` / `dl-file`: hỏi thư mục lưu tương tác, hộp thoại Windows Explorer, `@alias`, tạo thư mục mới và truyền đích trực tiếp |
| `tests/test_git_remote.py` | Kiểm tra `mod git remote [--open]`: normalize URL HTTPS/SSH, gộp trùng `fetch`/`push`, mở ngay khi 1 repo và menu chọn khi nhiều repo |
| `tests/test_init_folder_tree.py` | Kiểm tra `mod folder init-tree`: trình nhập liệu đa dòng, parse Unicode/ASCII tree, tạo file rỗng và báo lỗi không ghi đè |
| `tests/test_prompt_cli.py` | Kiểm tra `mod prompt`: `ls`/`list`/`print`/`seek`/`add`/`open`/`edit [--inline]`/`copy`, placeholder replacement và retry dòng `@@@` |
| `tests/test_monitor.py` | Kiểm tra `mod monitor`: `setup`/`start`/`stop`/`file-path`/`report`/`reset`, fast-path khi tắt và ghi nền SQLite |
| `tests/test_skill_add.py` | Kiểm tra `mod skill add`: nhận folder/zip/rar, chống Zip Slip, quét `SKILL.md` đơn & đa skill, chọn category từng skill và cờ `--category` |
| `tests/test_update_cli.py` | Kiểm tra `mod update`: SemVer 2.0.0 prerelease, parse `SHA256SUMS.txt`, fallback API GitHub, từ chối sai SHA-256 và updater giao dịch |
| `tests/test_hardening_p0_p1.py` | Kiểm tra P0–P1: rollback updater thật trên Windows, không còn `shell=True`, metacharacters, `--dry-run`/`-y`/rollback `delete`/`keep`/`rename`, history/monitor allowlist, binding refresh an toàn, exit code `130` và YAML CI |
| `tests/test_command_catalog.py` | Kiểm tra SSOT `configs/commands.py`, tính bất biến, declarative dispatcher `COMMAND_HANDLERS`, `src/main.py` mỏng (`<= 250` dòng), negative drift tests và `scripts/sync_command_docs.py` |

---

## Xử Lý Sự Cố (Troubleshooting)

- **Gõ `mod` báo không tìm thấy lệnh sau khi cài đặt:** Mở cửa sổ Terminal / PowerShell mới để Windows nạp lại `PATH` được `ChangesEnvironment=yes` cập nhật, hoặc gọi trực tiếp `"%LOCALAPPDATA%\Programs\ModCLI\mod.exe"`.
- **Không gõ được phím khi dùng `mod lock-keyboard`:** Bàn phím đang ở trạng thái khóa tạm thời (chuột vẫn dùng bình thường). Click đúp file `launchers\unlock.bat` (trong thư mục cài đặt hoặc Desktop shortcut nếu đã tạo) hoặc chờ hết timeout (mặc định 300s).
- **`mod doctor` báo `[WARN]` ở các CLI ngoài (`rclone`, `adb`, `scrcpy`, `cloudflared`):** Đây là công cụ tùy chọn; các tính năng cốt lõi vẫn chạy bình thường, chỉ cần cài và thêm vào `PATH` khi dùng nhóm lệnh tương ứng.
- **`mod gist` hoặc `mod notify --channel telegram` báo thiếu token:** Chạy `mod setup-config secrets` hoặc thêm `GITHUB_GIST_TOKEN` / `TELEGRAM_BOT_TOKEN` & `TELEGRAM_CHAT_ID` vào `%APPDATA%\ModCLI\.env`.
- **Cần đưa cấu hình đường dẫn về trạng thái sạch ban đầu:** Chạy `mod setup-config reset`.

---

## Bộ Nhận Diện Thương Hiệu & Tài Liệu Tham Khảo

- **Bộ logo chính thức (Modular Grid Prompt):** Xem bản trình diễn tương tác tại [`docs/branding/logos/showcase.html`](./docs/branding/logos/showcase.html) (`mod open file "./docs/branding/logos/showcase.html" --browser`), cùng 8 biến thể SVG và app icon tại [`docs/branding/logos/`](./docs/branding/logos).
- **Tài liệu bảo mật & kiến trúc:** [`docs/SECURITY.md`](./docs/SECURITY.md), [`ARCHITECTURE.md`](./ARCHITECTURE.md), [`PROJECT_CONTEXT.md`](./PROJECT_CONTEXT.md), [`docs/diagrams/system-architecture.html`](./docs/diagrams/system-architecture.html), [`.agent/skills/mod-cli-developer/SKILL.md`](./.agent/skills/mod-cli-developer/SKILL.md), [`.agent/skills/mod-release/SKILL.md`](./.agent/skills/mod-release/SKILL.md).
- **Bảo mật bản phát hành:** Các gói cài đặt hiện có đối chiếu toàn vẹn **`SHA256SUMS.txt`** nhưng **chưa được ký số Authenticode**; token runtime lưu trong `%APPDATA%\ModCLI\.env` (xem chi tiết tại [`docs/SECURITY.md`](./docs/SECURITY.md)).

---

## Giấy Phép & Tác Quyền (License)

Phát hành theo giấy phép **MIT License** — xem chi tiết toàn văn tại [`LICENSE`](./LICENSE). Copyright &copy; 2026 **codevcn**.

<!-- BEGIN GENERATED COMMAND CATALOG -->
> **Tự động sinh bởi `scripts/sync_command_docs.py` từ `src/configs/commands.py` — `v3.2.0` · `35` canonical types · `61` static lazy loaders · `19` test files (`241` test methods).**

| Type | Aliases | Invocation | Actions | Packaged | Mô tả |
| :--- | :--- | :--- | :--- | :---: | :--- |
| `aroidkeep` | — | `no action` | *(no action)* | Yes | Giữ màn hình Android luôn sáng khi sạc qua ADB (alias của 'mod dev aroid-keep') |
| `code` | — | `optional action` | `ext`, `js`, `nestjs`, `py`, `test`, `ts`, `ts-template`, `ws` | Yes | Mở các dự án, template, workspace trong IDE |
| `compress` | — | `optional action (packaged: required)` | `folder`, `init-ignore` | Yes | Nén toàn bộ dự án hoặc nén thư mục theo cấu hình JSON |
| `dev` | — | `required action` | `aroid-control`, `aroid-ctrl`, `aroid-keep`, `aroid-scrcpy`, `aroid-shut`, `scrcpy-exit`, `scrcpy-quit` | Yes | Các công cụ hỗ trợ lập trình viên & kiểm thử thiết bị (Android ADB...) |
| `doctor` | — | `no action` | *(no action)* | Yes | Kiểm tra sức khỏe môi trường, dependencies và đồng bộ nội bộ của Mod CLI |
| `edit` | — | `required action` | `agy-mcp-conf`, `claude-mcp-conf`, `codex-mcp-conf`, `note`, `ssh`, `ssh-conf`, `to` (+ aliases: `clau-mcp-conf`) | Yes | Mở và chỉnh sửa nhanh cấu hình hoặc profile PowerShell |
| `file` | — | `required action` | `add-src`, `create`, `delete`, `keep`, `open`, `open-src`, `rename` (+ aliases: `open-source`) | Yes | Thao tác xử lý file (create, open, open-src, add-src, rename, delete, keep) |
| `find` | — | `required action` | `file`, `folder` | Yes | Tìm kiếm file hoặc folder trong project theo tên tối ưu |
| `folder` | — | `required action` | `cr-linear`, `create`, `dld-path`, `init-tree`, `merge`, `tree` | Yes | Thao tác xử lý folder (create, cr-linear, dld-path, init-tree, merge, tree) |
| `gdrive` | — | `optional action` | `del-fd`, `dl`, `fd-size`, `guide`, `link`, `list`, `ls`, `backup-data`, `remote`, `reset`, `setup`, `sync`, `url` | Yes | Quản lý và đồng bộ Google Drive qua rclone |
| `gist` | — | `required action` | `audit`, `create`, `delete`, `get`, `list`, `rate`, `reset`, `update` | Yes | Quản lý CRUD và kiểm toán dung lượng GitHub Gist |
| `git` | — | `required action` | `commit`, `dl-file`, `dl-folder`, `drop`, `remote`, `stash` (+ aliases: `dld-file`, `dld-folder`, `download-file`, `download-folder`, `drop-stash`, `stashes`) | Yes | Tự động hóa các thao tác Git (commit & push, download, stash, drop, remote) |
| `keep` | — | `no action` | *(no action)* | Yes | Giữ màn hình Windows luôn sáng (alias rút gọn của 'run keep-screen') |
| `list` | — | `no action` | *(no action)* | Yes | Liệt kê danh sách tất cả các type và action hiện có (hỗ trợ cờ -k/--key) |
| `lock-keyboard` | — | `optional action` | `launchers`, `lock`, `status`, `toggle`, `unlock` | Yes | Khóa/mở khóa bàn phím tạm thời trên Windows 11 (alias của 'run lock-keyboard') |
| `ls` | — | `no action` | *(no action)* | Yes | Liệt kê danh sách tất cả các type và action hiện có (alias của 'list') |
| `mcp` | — | `required action` | `open-config`, `set` | Yes | Thiết lập và copy các thư mục MCP |
| `monitor` | — | `required action` | `file-path`, `report`, `reset`, `setup`, `start`, `stop` | Yes | Thiết lập, tạm ngưng/tiếp tục, kiểm tra, phân tích và báo cáo lịch sử sử dụng Mod CLI (`mod_monitor.db`) |
| `notify` | — | `required action` | `channels`, `config`, `send`, `test` | Yes | Gửi thông báo qua các kênh ntfy (mặc định), Telegram, Toast... |
| `open` | — | `optional action` | `add`, `agy-mcp-conf`, `agy-skills`, `appdata`, `clau-mcp-conf`, `clau-skills`, `codex-mcp-conf`, `codex-skills`, `env`, `file`, `list`, `mcp`, `rm`, `skills`, `src-files`, `ssh-conf`, `ws` (+ aliases: `aliases`, `del`, `ls`, `mcps`, `remove`, `skill`, `source-file`, `source-files`, `src-file`) | Yes | Mở thư mục dự án, tài nguyên hệ thống hoặc đường dẫn bất kỳ trong Explorer |
| `package` | — | `no action` | *(no action)* | Dev only | Đóng gói bản Production (PyInstaller, Inno Setup, Portable & Smoke Test) [Dev Mode] |
| `paths` | `path` | `no action` | *(no action)* | Yes | In danh sách các đường dẫn cấu hình tập trung (đọc từ setup-config.json) |
| `print` | — | `required action` | `curl`, `dir`, `note`, `os`, `pc-power`, `stts`, `ws` | Yes | In thông tin cấu hình hệ thống, cURL, status, lệnh hữu ích |
| `production` | — | `no action` | *(no action)* | Dev only | Chạy trọn gói đóng gói & xuất bản GitHub Release tuần tự [Dev Mode] |
| `prompt` | — | `required action` | `add`, `copy`, `edit`, `list`, `ls`, `open`, `print`, `seek` | Yes | Quản lý, tìm kiếm, thêm mới và copy nhanh thư viện prompt từ prompts.txt |
| `proxy` | — | `required action` | `test` | Yes | Kiểm tra kết nối và tính hợp lệ của proxy |
| `publish` | — | `no action` | *(no action)* | Dev only | Commit, gắn tag SemVer & phát hành GitHub Release [Dev Mode] |
| `py` | — | `required action` | `env` | Yes | Thiết lập môi trường ảo Python (venv) cho dự án |
| `run` | — | `required action` | `gen-qr`, `keep-awake`, `keep-screen`, `lock-keyboard`, `srt-count-line`, `unikey` | Yes | Thực thi các script tiện ích (unikey, gen-qr, keep-awake...) |
| `seek` | — | `no action` | *(no action)* | Yes | Tìm kiếm các nhóm lệnh (type) và hành động (action) kèm ý nghĩa theo từ khóa |
| `setup-config` | — | `optional action` | `edit`, `path`, `reset`, `secrets`, `set`, `show`, `unset`, `wizard` (+ aliases: `env`, `list`, `ls`, `paths`, `secret`) | Yes | Thiết lập & quản lý cấu hình đường dẫn, API tokens lưu trong setup-config.json |
| `skill` | — | `required action` | `add`, `commit`, `find`, `git-commit`, `import`, `list`, `list-project`, `list-prj`, `ls`, `ls-prj`, `ls-project`, `off-invo`, `off-invocation`, `on-invo`, `on-invocation`, `open`, `p`, `prj`, `project`, `remove`, `rm`, `search`, `set` | Yes | Thiết lập, thêm mới và quản lý các thư mục Skill AI từ kho lưu trữ |
| `toast` | — | `optional action` | `--syntax` | Yes | Gửi Windows Toast notification kèm âm thanh tùy chỉnh |
| `tunnel` | — | `optional action` | *(no action)* | Yes | Mở Cloudflare Quick Tunnel cho cổng cục bộ |
| `update` | — | `no action` | *(no action)* | Yes | Kiểm tra bản phát hành mới nhất trên GitHub Releases, đối chiếu SHA-256 và cập nhật Mod CLI |
<!-- END GENERATED COMMAND CATALOG -->
