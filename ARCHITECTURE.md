# Kiến Trúc Hệ Thống Mod CLI (`ARCHITECTURE.md`)

Tài liệu này mô tả kiến trúc **hiện hành** của **Mod CLI (`mod`)** ở phiên bản **`v3.0.1`**, khớp với mã nguồn thực tế trong `src/`, `packaging/` và `.github/workflows/`.

---

## 1. Mô Hình Tổng Quan: Modular Monolith + Static Registry + In-Process Execution

```text
User / Automation / AI Agent
    │
    ▼
mod.exe (Console) / modw.exe (Windowless worker) / mod.cmd (Dev wrapper)
    │
    ▼
src/main.py (Central Dispatcher)
    ├── Worker hooks nội bộ: --internal-lock-worker, --internal-monitor-log
    ├── Tách dispatcher flags: -v/--version, --info/--des/--help, -h/--help
    ├── Build Profile (src/configs/build_profile.py): Dev Mode vs Packaged Mode
    ├── Không có tham số -> Interactive REPL (src/utils/interactive_cli.py)
    ├── Route type/action -> src/configs/commands.py (SSOT) + src/utils/command_handlers.py -> src/features/registry.py (61 static lazy loaders)
    └── Thực thi in-process -> src/utils/inprocess.py:run_inprocess()
            ├── Tạm gán sys.argv cho feature entrypoint
            ├── Bắt SystemExit để giữ sống phiên REPL
            └── Refresh các binding cấu hình đã đăng ký tường minh sau `setup-config`
    │
    ▼
finally: Monitor fast-path (kiểm tra monitor-config.json & cờ `enabled`)
    ├── Nếu đang tắt hoặc chưa setup -> dừng ngay trước khi import `features.monitor.*`
    └── Nếu đang bật -> ghi nền không chặn (worker `modw.exe`/`pythonw.exe` hoặc REPL Queue)
```

---

## 2. Phân Tách Thành Phần

| Tầng / File | Trách nhiệm chính |
| :--- | :--- |
| `mod.cmd` / `mod.exe` / `modw.exe` | Entry point CLI (Dev wrapper gọi `py src\main.py %*`; bản đóng gói gồm console `mod.exe` và worker nền `modw.exe`). |
| `src/main.py` | Entrypoint gọn (`<= 250` dòng): bootstrap UTF-8, fast-path monitor guard, REPL loop, `KeyboardInterrupt` (`130`) và error boundary. |
| `src/configs/commands.py` | **Single Source of Truth (SSOT)** cho metadata lệnh công khai (`CommandSpec`/`ActionSpec` bất biến), aliases, visibility và security allowlist (default-deny). |
| `src/utils/command_handlers.py` | Declarative dispatcher tra cứu `resolve_command_spec()` + `COMMAND_HANDLERS` (thay chuỗi `if/elif` trung tâm). |
| `src/utils/desktop_ops.py` | Các thao tác Windows Explorer, IDE, Environment Variables, SSH/Note Notepad, UniKey (dùng `process_exec.py` an toàn, `shell=False`). |
| `scripts/sync_command_docs.py` | Sinh/đồng bộ các block tài liệu do catalog quản lý (`--write`, idempotent) và kiểm tra drift read-only (`--check` chạy trong CI, gồm kiểm tra action position & coverage trong `app_features.yml`). Ranh giới quản lý: chỉ các block có marker `BEGIN/END GENERATED` được sinh tự động; mô tả nghiệp vụ và ví dụ thủ công trong `app_features.yml`, `help.txt`, `README.md` và `ARCHITECTURE.md` được giữ nguyên và đối chiếu cấu trúc. |
| `src/features/registry.py` | Static Feature Registry gồm **61 lazy loaders** tường minh — khởi động nhanh và giúp PyInstaller phân tích đầy đủ dependency. |
| `src/utils/inprocess.py` | Chạy feature ngay trong tiến trình (`run_inprocess`) và làm mới binding đường dẫn theo bản đồ ownership tường minh (`EXPLICIT_RUNTIME_PATH_BINDINGS` + dynamic registration), không quét globals hay đoán theo giá trị. |
| `src/utils/process_exec.py` | Thực thi tiến trình con an toàn với `shell=False` (`resolve_executable`, `run_ide`, `run_system_command`, `open_windows_file`, và adapter giới hạn `run_cmd_script` cho tệp `.cmd`/`.bat`). |
| `src/utils/multiline_input.py` | Bộ nhập liệu đa dòng dùng chung (`msvcrt.getwch()`, xóa/gộp ngược qua dòng, manual wrap, `/end` lưu, `/quit` hủy) cho `folder init-tree`, `prompt add`, `prompt edit --inline`. |
| `src/utils/interactive_cli.py` | REPL với Tab Autocomplete đa tầng và lịch sử `.mod_history` theo chính sách **persist-by-allowlist** fail-closed (chặn inline `--flag=val` và `--info`/`--help` trên token lạ; lọc & ghi đè nguyên tử khi nạp). |
| `src/utils/errors.py` | Hệ thống exception chuẩn hóa (`ModCLIError`, `InvalidTypeError`, `InvalidActionError`, `MissingActionError`). |
| `src/configs/` | `app_paths.py`, `setup_config.py`, `paths.py`, `build_profile.py`, `version.py`. |
| `src/contents/` | Tài nguyên chỉ đọc: `help.txt`, `app_features.yml`, `statuses.txt`, `note.txt`. |
| `src/features/` | Các module nghiệp vụ độc lập (gồm `monitor/`, `gist/`, `notify/`, `sync_to_gdrive/`, `dev/`, `cloudflare/`, `lock_keyboard/`, `release/` và các script đơn lẻ). |

---

## 3. Cô Lập Dữ Liệu 2 Tầng (`src/configs/app_paths.py`)

- **`BUNDLE_DIR` (Read-Only):** `sys._MEIPASS` (`_internal/`) khi đóng gói hoặc thư mục gốc repo khi chạy Dev Mode (`src/contents/`, `data/media/audio/`).
- **`USER_DATA_DIR` (Read-Write):** Mặc định `%APPDATA%\ModCLI` (ghi đè qua `MOD_DATA_DIR` khi test/CI), lưu `setup-config.json`, `monitor-config.json`, `.env`, `.mod_history`, `open_aliases.json`, `gdrive_configs.json` và bản sao `note.txt` khi chỉnh sửa.

---

## 4. Dev Mode vs Packaged Mode (`src/configs/build_profile.py`)

Ở Packaged Mode (`sys.frozen` hoặc `MOD_PACKAGED_MODE=1`):
- Ẩn và chặn các lệnh bảo trì riêng của repo: `package`, `publish`, `production`, `compress` (không action), `git commit`/`remote`/`stash`/`drop`.
- Giữ nguyên đầy đủ tính năng người dùng cuối: `compress folder`/`init-ignore`, `git dl-folder`/`dl-file`, `update`, `monitor`, `prompt`, `skill`, `mcp`, `file`, `folder`, `notify`, `gist`, `gdrive`, `lock-keyboard`...

---

## 5. Bảo Mật, An Toàn & Độ Tin Cậy

- **CLI Monitor (`src/features/monitor/`):** Lưu SQLite WAL cục bộ (`mod_monitor.db`) gồm `type`, `action`, và tên `flag` **chỉ thuộc allowlist** (theo `(cmd_type, action)` + nhận diện flag có giá trị, fail-closed ở cả lúc chuẩn hóa lẫn lúc worker giải mã `from_dict`). Hỗ trợ `setup`, `start [-y]`, `stop [-y]`, `file-path`, `report [--format txt|md|html]`, `reset`.
- **REPL History (`.mod_history`):** Chỉ lưu/nạp các câu lệnh trong allowlist an toàn fail-closed (chặn inline `--flag=val`, credential, tham số tự do nhạy cảm); tự lọc và ghi đè nguyên tử tệp lịch sử cũ khi nạp (không tạo backup plaintext).
- **Thao tác file hàng loạt (`delete`, `keep`, `rename`):** Hỗ trợ `--dry-run` (không sửa filesystem kể cả khi kèm `-y`/`--yes`), kiểm tra chặt extension/prefix (không `glob`, chặn traversal/symlink/reparse point/tên thiết bị Windows), hỗ trợ `--` cho đối số bắt đầu bằng `-`, hiển thị kế hoạch thao tác và hỏi xác nhận `[y/N]`. `rename` dùng tên tạm ngẫu nhiên không va chạm, revalidate trước khi chạy và tự rollback kể cả khi gặp `KeyboardInterrupt` (mã thoát `130`).
- **Auto-Update (`src/features/update_cli.py`):** So sánh phiên bản theo chuẩn **SemVer 2.0.0** (numeric prerelease, alphanumeric precedence, bỏ qua build metadata). Đối chiếu `SHA256SUMS.txt` trước khi giải nén/chạy. Cập nhật Portable kiểm tra reparse point/layout disjoint/không cho phép `MOD_DATA_DIR` nằm trong thư mục ứng dụng, dùng exclusive lock, ghi `recovery-state.json` nguyên tử trước & sau từng bước swap, parse chính xác phiên bản từ `mod.exe --version` kèm timeout hữu hạn, hỗ trợ reconciliation (`reconcile_interrupted_update`) và tự động rollback nếu thất bại (xem giới hạn Authenticode tại [`docs/SECURITY.md`](./docs/SECURITY.md)).
- **Subprocess hardening:** Toàn bộ `shell=True` trong `src/` đã được thay bằng `shell=False` với argument list tường minh qua `src/utils/process_exec.py`.

---

## 6. Kiểm Thử, CI & Đóng Gói

- **Tests (`tests/`):** 14 tệp `unittest` bao phủ config, in-process/profile, lock-keyboard, packaging, release pipeline, git download, git remote, init-folder-tree, prompt, monitor, skill add, update CLI, hardening P0–P1 (`tests/test_hardening_p0_p1.py`) và command catalog/SSOT (`tests/test_command_catalog.py`).
- **Windows CI (`.github/workflows/ci-windows.yml`):** `windows-latest`, Python 3.12, `compileall`, `scripts/sync_command_docs.py --check`, `unittest` với `MOD_DATA_DIR` cô lập, `doctor` ở Dev & Packaged Mode, build `packaging/build_onedir.ps1` và smoke test `dist\ModCLI\mod.exe`.
- **Release Pipeline (`src/features/release/`):** `mod package`, `mod publish`, `mod production` (PyInstaller `--onedir` + Inno Setup 6 + Portable `.zip` + `SHA256SUMS.txt` + frozen smoke test).

---

## 7. Tài Liệu Liên Quan

- [`README.md`](./README.md) — Hướng dẫn cài đặt và sử dụng tổng quan.
- [`docs/SECURITY.md`](./docs/SECURITY.md) — Chi tiết bảo mật, giới hạn `.env` plaintext và Authenticode.
- [`PROJECT_CONTEXT.md`](./PROJECT_CONTEXT.md) — Bối cảnh kiến trúc cho AI Coding Agent.

<!-- BEGIN GENERATED ARCH METRICS -->
- **Version:** `v3.0.1`
- **Entry point (`src/main.py`):** `228` dòng
- **Command Catalog (`src/configs/commands.py`):** `35` canonical types · `35` handlers · `61` static lazy loaders
- **Test Suite (`tests/`):** `14` test files · `175` test methods
<!-- END GENERATED ARCH METRICS -->
