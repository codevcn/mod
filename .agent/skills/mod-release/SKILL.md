---
name: mod-release
description: >-
  Quy trình tự động hóa trọn gói (end-to-end) giúp AI Agent rà soát repo,
  xác định phiên bản SemVer thông minh, soạn commit Conventional Commits, chạy
  `mod production` (build `.exe`/`.zip`/`SHA256SUMS.txt` + smoke test + GitHub Release)
  và hậu kiểm kết quả phát hành trên GitHub.
---

# Mod Release Workflow Standard (`mod-release`)

Skill này biến một yêu cầu ngắn gọn của người dùng (ví dụ: *"dùng skill `mod-release` để xuất bản 1 release mới"*) thành quy trình tự động hoàn chỉnh từ khâu kiểm tra codebase đến phát hành GitHub Release.

---

## 1. Nguyên Tắc Bắt Buộc

1. **Thực thi tự chủ (Autonomous Mode):** Agent tự khảo sát repo, tự quyết định phiên bản SemVer hợp lệ, tự soạn commit message chuẩn Conventional Commits và chạy thẳng bằng cờ `-y` — **không dừng hỏi xác nhận lại trong chat**, trừ khi gặp điều kiện chặn an toàn (xem Bước 1 & Bước 4).
2. **Mặc định Full Production Release:** Luôn dùng **`python src/main.py production ... -y`** để chạy đủ chuỗi kiểm thử + build Inno Setup `.exe` + Portable `.zip` + `SHA256SUMS.txt` + Frozen Smoke Test trước khi tạo GitHub Release. Chỉ chuyển sang `python src/main.py publish --no-assets ... -y` khi người dùng **yêu cầu rõ** phát hành chỉ mã nguồn / không đính kèm bộ cài.
3. **Không chạy `mod git commit` riêng trước đó:** `mod production` đã gộp đồng bộ phiên bản + `git add -A` + `commit` + `push` + `tag` + `gh release create` thành một luồng nguyên tử và tự rollback các tệp phiên bản nếu pha đóng gói gặp lỗi. Không tách thành 2 lần commit.
4. **Cấm vượt rào kiểm thử:** Tuyệt đối **không** truyền `--skip-tests` để bỏ qua `compileall` / `unittest` / `mod doctor` bị lỗi (trừ khi người dùng chỉ định rõ).
5. **Shell Windows PowerShell 5.1:** Không dùng toán tử `&&` hay `||`; ngăn cách lệnh bằng `;` và kiểm tra `$LASTEXITCODE`.
6. **Không truyền thiếu cờ khi gọi từ Agent:** Luôn truyền đủ `--bump ...` (hoặc `--version ...`), `-m "..."` (nếu có thay đổi), và `-y` để lệnh không bị treo chờ `input()`.

---

## 2. Quy Trình Tác Nghiệp 5 Bước (SOP)

### Bước 1: Khảo sát Repo, Kiểm tra An toàn & Môi trường (Preflight)

Chạy kiểm tra nhanh tình trạng hiện tại (read-only):

```powershell
git status --porcelain; git describe --tags --abbrev=0 2>$null; python src/main.py --version
```

Xem chi tiết thay đổi chưa commit và lịch sử commit kể từ tag gần nhất:

```powershell
$lastTag = git describe --tags --abbrev=0 2>$null
git diff --stat
if ($lastTag) { git log "$lastTag..HEAD" --oneline } else { git log -n 20 --oneline }
```

**Cổng chặn an toàn — PHẢI DỪNG và báo cáo cho user nếu vi phạm bất kỳ điều kiện nào sau đây:**
- Phát hiện tệp tạm/scratch (`.gemini/...`, log test rác) hoặc dấu hiệu lộ bí mật (`.env`, credentials chưa ignore trong `.gitignore`) → Dọn tệp tạm do mình tạo ra; nếu là file nhạy cảm hoặc file lạ chưa rõ của user thì **dừng ngay**.
- **Không có thay đổi nào mới:** Working tree sạch (`git status --porcelain` rỗng), `HEAD` trùng với tag mới nhất (0 commit mới), **và** phiên bản trong [`src/configs/version.py`](file:///d:/D-Documents/TOOLs/mod/src/configs/version.py) đã có tag trên Git/GitHub (trừ khi người dùng chỉ định `--version` mới).
- Phát hiện tiến trình `mod.exe` / `modw.exe` đang chạy từ `dist\ModCLI\` (sẽ gây lỗi *Access Denied* khi PyInstaller ghi đè `dist\ModCLI`):
  ```powershell
  Get-Process -Name mod, modw -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*\dist\ModCLI\*" }
  ```
  Nếu có tiến trình khóa `dist\ModCLI\` (ví dụ worker `lock-keyboard`), đóng an toàn (`mod lock-keyboard unlock` hoặc báo user đóng tiến trình đang chạy từ `dist\ModCLI\`) trước khi build.

---

### Bước 2: Xác định SemVer Thông minh & Soạn Commit Message

Đọc `__version__` từ [`src/configs/version.py`](file:///d:/D-Documents/TOOLs/mod/src/configs/version.py) và kiểm tra xem tag `v<cur_ver>` đã tồn tại chưa:

```powershell
$verLine = Select-String -Path "src\configs\version.py" -Pattern '__version__\s*=\s*"([^"]+)"'
$curVer = $verLine.Matches[0].Groups[1].Value
git tag --list "v$curVer"; git ls-remote --tags origin "refs/tags/v$curVer"
```

1. **Nếu người dùng chỉ định rõ phiên bản hoặc mức bump trong prompt** (ví dụ: `"1.2.0"`, `"bump minor"`, `"patch"`):
   - Dùng đúng `--version <X.Y.Z>` hoặc `--bump <patch|minor|major>` theo yêu cầu.
2. **Nếu người dùng không chỉ định cụ thể (mặc định tự quyết định):**
   - **Trường hợp A — `version.py` đã được bump trước và tag `v<curVer>` CHƯA tồn tại** trên cả local lẫn `origin`:
     - Đối chiếu `curVer` với `git diff` + `git log <lastTag>..HEAD`. Nếu `curVer` phản ánh hợp lý thay đổi từ tag trước (ví dụ đã nâng sẵn `1.1.1 -> 1.1.2` theo `mod-cli-developer`) → Chọn **`--bump none`** để xuất bản đúng `v<curVer>`, tránh nhảy cóc phiên bản. *(Tool `mod production` sẽ tự động đồng bộ `README.md`, `showcase.html`, `modcli.iss` nếu còn lệch sang `v<curVer>`.)*
   - **Trường hợp B — Tag `v<curVer>` ĐÃ tồn tại** trên local hoặc `origin`:
     - Phân tích thay đổi từ `<lastTag>..HEAD` và working tree để chọn mức bump:
       - `--bump patch`: sửa lỗi, tối ưu nội bộ, cập nhật tài liệu/test, thêm flag nhỏ tương thích ngược.
       - `--bump minor`: thêm command (`type`/`action`) mới hoặc mở rộng chức năng đáng kể tương thích ngược.
       - `--bump major`: Breaking Change (xóa/đổi cú pháp lệnh công khai, tái cấu trúc lõi).
3. **Soạn Commit Message (khi có thay đổi chưa commit hoặc có file cần đồng bộ version):**
   - Định dạng **Conventional Commits** ngắn gọn, súc tích bằng tiếng Anh:
     `<type>(<scope>): <short imperative summary>`
   - Ví dụ:
     - `feat(git): prompt user for destination folder in dl-folder and dl-file`
     - `chore(release): prepare and publish v1.1.2`

---

### Bước 3: Thực Thi Quy Trình Xuất Bản

- **Mặc định (Full Production Release):**
  ```powershell
  python src/main.py production --bump <patch|minor|major|none> -m "<commit_message>" -y
  ```
  *(Hoặc dùng `--version <X.Y.Z>` thay cho `--bump ...` nếu chỉ định số cụ thể.)*

- **Ngoại lệ (chỉ khi người dùng nêu rõ không đính kèm installer `.exe`/`.zip`):**
  ```powershell
  python src/main.py publish --no-assets --bump <patch|minor|major|none> -m "<commit_message>" -y
  ```

**Cơ chế chờ tiến trình nền:**
- `mod production` chạy chuỗi `audit_spec_and_dependencies` → `compileall` → `unittest` → `mod doctor` → PyInstaller `--onedir` → `ISCC.exe` → Portable `.zip` & `SHA256SUMS.txt` → Smoke Test trên `dist\ModCLI\mod.exe` → `git add/commit/push` → `git tag` → `gh release create`.
- Lệnh thường chạy mất **1–4 phút**. Hãy đặt `WaitMsBeforeAsync: 10000` và `NotificationTimeoutSeconds: 300`, sau đó **dừng gọi tool và chờ hệ thống đánh thức khi lệnh kết thúc** (reactive wakeup) — không poll kiểm tra liên tục trong vòng lặp và không tự ý kill tiến trình đang build.

---

### Bước 4: Xử lý khi Pipeline gặp lỗi

- Nếu `mod production` trả về exit code `!= 0`:
  - Nếu lỗi xảy ra ở pha đóng gói (`compileall`, `unittest`, `doctor`, `PyInstaller`, `ISCC.exe`, Smoke Test), `production_cmd.py` đã **tự động rollback** các tệp phiên bản về nguyên trạng trước khi chạm tới Git/GitHub.
  - Kiểm tra log lỗi đầy đủ, xác định rõ bước bị lỗi (thiếu `gh auth login`, thiếu Inno Setup, lỗi unit test, hay xung đột `modcli.spec`...) và báo cáo nguyên nhân chi tiết cho user (chỉ tự sửa nếu lỗi đơn giản, rõ ràng và không vượt ngoài phạm vi task).

---

### Bước 5: Hậu Kiểm Trên GitHub & Báo Cáo

Sau khi lệnh kết thúc với exit code `0`, chạy lệnh hậu kiểm read-only để lấy chứng cứ thực tế:

```powershell
git status --porcelain; git log -1 --oneline; gh release view "v<X.Y.Z>" --json tagName,url,assets; gh repo view --json latestRelease
```

Xác nhận đủ điều kiện đạt:
- `git status --porcelain` sạch sẽ và `gh repo view --json latestRelease` trỏ đúng vào `v<X.Y.Z>`.
- Đầy đủ 3 asset trên GitHub Release (trừ trường hợp `--no-assets`):
  1. `ModCLI-Setup-v<X.Y.Z>.exe`
  2. `ModCLI-Portable-v<X.Y.Z>-win64.zip`
  3. `SHA256SUMS.txt`

Trả lời ngắn gọn cho người dùng bằng tiếng Việt gồm: **phiên bản & URL GitHub Release**, **commit hash**, **danh sách & dung lượng assets**, và **tóm tắt các thay đổi chính trong bản phát hành**.
