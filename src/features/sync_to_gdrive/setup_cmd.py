"""
setup_cmd.py - Wizard gọn nhẹ thiết lập & quản lý rclone Google Drive remotes:
  mod gdrive setup [--status] [--reconnect [remote]] [--rename [<old> <new>]] [--set-default [remote]]

Nguyên tắc bảo mật:
- Đọc `client_secret` ẩn qua `getpass.getpass()`, KHÔNG truyền trần qua CLI argv khi tạo remote.
- Nếu `rclone.conf` đang mã hóa (`RCLONE_ENCRYPT_V0:`), KHÔNG ghi tay vào file mà hướng dẫn dùng `rclone config`.
- Không bao giờ in hoặc lưu `token`, `client_id`, `client_secret` vào `gdrive_configs.json` / log.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

SRC_DIR = Path(__file__).resolve().parents[2]
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from configs.app_paths import resolve_gdrive_config_path  # noqa: E402
from features.sync_to_gdrive.backup_data import (  # noqa: E402
    CYAN_BOLD,
    EXIT_CANCELLED,
    EXIT_ERROR,
    EXIT_OK,
    FEATURE_DIR,
    GRAY,
    GREEN,
    GREEN_BOLD,
    RED,
    RED_BOLD,
    RESET,
    WHITE,
    YELLOW,
    RemoteInfo,
    _atomic_write_json,
    _format_remote_badges,
    _run_rclone_capture,
    inspect_drive_remotes,
    load_backup_defaults,
    resolve_rclone_exe,
    save_backup_defaults,
)
from utils.errors import ModCLIError  # noqa: E402

_REMOTE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


def validate_remote_name(raw: str) -> str:
    """Chuẩn hóa và kiểm tra tên remote (không có dấu ':' ở cuối)."""
    cleaned = (raw or "").strip().rstrip(":")
    if not cleaned:
        raise ValueError("Tên remote không được để trống.")
    if not _REMOTE_NAME_RE.match(cleaned):
        raise ValueError(
            f"Tên remote '{raw}' không hợp lệ (chỉ dùng chữ, số, '_', '.', '-', bắt đầu bằng chữ hoặc số)."
        )
    return cleaned


def get_rclone_config_path(rclone_exe: str) -> Path | None:
    """Lấy đường dẫn `rclone.conf` hiện hành từ `rclone config file`."""
    try:
        proc = _run_rclone_capture(rclone_exe, ["config", "file"], timeout_sec=15)
        if proc.returncode != 0:
            return None
        lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
        for i, line in enumerate(lines):
            if "Configuration file" in line and i + 1 < len(lines):
                return Path(lines[i + 1])
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def is_rclone_config_encrypted(cfg_path: Path | None) -> bool:
    """Kiểm tra `rclone.conf` có đang bật mã hóa rclone hay không."""
    if cfg_path is None or not cfg_path.is_file():
        return False
    try:
        head = cfg_path.read_text(encoding="utf-8", errors="replace")[:512]
    except OSError:
        return False
    return "RCLONE_ENCRYPT_V0:" in head or "Encrypted rclone configuration File" in head


def upsert_client_secret_in_rclone_conf(cfg_path: Path, remote_name: str, client_secret: str) -> None:
    """
    Chèn hoặc cập nhật `client_secret` trực tiếp trong section `[remote_name]` của `rclone.conf`
    bằng atomic replace để tránh truyền `client_secret` trần qua CLI argv.
    """
    if not client_secret:
        return
    if any(ch in client_secret for ch in ("\r", "\n", "\x00")):
        raise ValueError("Client Secret chứa ký tự xuống dòng hoặc null không hợp lệ.")
    if is_rclone_config_encrypted(cfg_path):
        raise RuntimeError("File rclone.conf đang được mã hóa; không thể ghi trực tiếp.")
    if not cfg_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy tệp cấu hình rclone: {cfg_path}")

    target_header = f"[{remote_name}]"
    raw_lines = cfg_path.read_text(encoding="utf-8", errors="replace").splitlines()
    out_lines: list[str] = []
    in_target = False
    found_section = False
    updated_secret = False

    for line in raw_lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_target and not updated_secret:
                out_lines.append(f"client_secret = {client_secret}")
                updated_secret = True
            in_target = stripped == target_header
            if in_target:
                found_section = True
            out_lines.append(line)
            continue

        if in_target and re.match(r"^\s*client_secret\s*=", line):
            out_lines.append(f"client_secret = {client_secret}")
            updated_secret = True
            continue

        out_lines.append(line)

    if in_target and not updated_secret:
        out_lines.append(f"client_secret = {client_secret}")
        updated_secret = True

    if not found_section:
        raise ValueError(f"Không tìm thấy section {target_header} trong rclone.conf.")

    tmp_path = cfg_path.with_name(f".{cfg_path.name}.tmp.{os.getpid()}")
    tmp_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    os.replace(tmp_path, cfg_path)


def rename_remote_in_rclone_conf(cfg_path: Path, old_name: str, new_name: str) -> None:
    """
    Đổi tên section `[old_name]` -> `[new_name]` trong `rclone.conf` nguyên tử
    (không bao giờ đụng hay in nội dung `token`/`client_secret` bên trong).
    """
    src = validate_remote_name(old_name)
    dst = validate_remote_name(new_name)
    if src == dst:
        raise ValueError(f"Tên mới trùng với tên cũ ('{src}').")
    if is_rclone_config_encrypted(cfg_path):
        raise RuntimeError("File rclone.conf đang được mã hóa; hãy đổi tên bằng `rclone config` (phím r).")
    if not cfg_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy tệp cấu hình rclone: {cfg_path}")

    raw_lines = cfg_path.read_text(encoding="utf-8", errors="replace").splitlines()
    old_header = f"[{src}]"
    new_header = f"[{dst}]"
    headers = {ln.strip() for ln in raw_lines if ln.strip().startswith("[") and ln.strip().endswith("]")}
    if old_header not in headers:
        raise ValueError(f"Không tìm thấy remote '{src}:' trong rclone.conf.")
    if new_header in headers and new_header.lower() != old_header.lower():
        raise ValueError(f"Remote '{dst}:' đã tồn tại trong rclone.conf.")
    if src.lower() != dst.lower() and any(h.lower() == new_header.lower() for h in headers):
        raise ValueError(f"Remote '{dst}:' đã tồn tại (khác chữ hoa/thường) trong rclone.conf.")

    out_lines = [new_header if ln.strip() == old_header else ln for ln in raw_lines]
    tmp_path = cfg_path.with_name(f".{cfg_path.name}.tmp.{os.getpid()}")
    tmp_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    os.replace(tmp_path, cfg_path)


def update_gdrive_config_after_rename(old_name: str, new_name: str) -> list[str]:
    """Cập nhật các tham chiếu `remote_name` / `backup_defaults` (và legacy `move_defaults`) trong `gdrive_configs.json` sau khi đổi tên."""
    cfg_path = resolve_gdrive_config_path(FEATURE_DIR, for_write=False)
    if not cfg_path.is_file():
        return []
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, dict):
        return []

    old_norm = f"{old_name.strip().rstrip(':').lower()}:"
    new_val = f"{new_name.strip().rstrip(':')}:"
    updated_keys: list[str] = []

    raw_single = data.get("remote_name")
    if isinstance(raw_single, str) and f"{raw_single.strip().rstrip(':').lower()}:" == old_norm:
        data["remote_name"] = new_val
        updated_keys.append("remote_name")

    for defaults_key in ("backup_defaults", "move_defaults"):
        defaults_obj = data.get(defaults_key)
        if isinstance(defaults_obj, dict):
            for k in ("src_remote", "dst_remote"):
                val = defaults_obj.get(k)
                if isinstance(val, str) and f"{val.strip().rstrip(':').lower()}:" == old_norm:
                    defaults_obj[k] = new_val
                    updated_keys.append(f"{defaults_key}.{k}")

    if updated_keys:
        _atomic_write_json(resolve_gdrive_config_path(FEATURE_DIR, for_write=True), data)
    return updated_keys


def _load_default_remote_name() -> str:
    cfg_path = resolve_gdrive_config_path(FEATURE_DIR, for_write=False)
    if not cfg_path.is_file():
        return ""
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
        if isinstance(data, dict) and isinstance(data.get("remote_name"), str):
            val = data["remote_name"].strip()
            return f"{val}:" if val and not val.endswith(":") else val
    except (OSError, json.JSONDecodeError):
        pass
    return ""


def _save_default_remote_name(remote_name: str) -> None:
    """Lưu `remote_name` vào `gdrive_configs.json`, bảo toàn các khóa khác (vd `backup_defaults`)."""
    cfg_path = resolve_gdrive_config_path(FEATURE_DIR, for_write=True)
    data: dict[str, Any] = {}
    if cfg_path.is_file():
        try:
            loaded = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, json.JSONDecodeError):
            data = {}
    norm = remote_name.strip()
    data["remote_name"] = norm if norm.endswith(":") else f"{norm}:"
    _atomic_write_json(cfg_path, data)


def _print_remotes_status(remotes: list[RemoteInfo]) -> None:
    default_single = _load_default_remote_name().lower()
    backup_defs = load_backup_defaults()
    def_src = backup_defs.get("src_remote", "").lower()
    def_dst = backup_defs.get("dst_remote", "").lower()

    print(f"\n{CYAN_BOLD}☁️  TRẠNG THÁI GOOGLE DRIVE REMOTES (RCLONE){RESET}")
    print(f"{GRAY}{'─' * 74}{RESET}")
    if not remotes:
        print(f"  {YELLOW}(Chưa có remote Google Drive nào được cấu hình){RESET}")
        print(f"{GRAY}  💡 Chạy `mod gdrive setup` để tạo nhanh 1 hoặc 2 remote.{RESET}")
    else:
        for idx, info in enumerate(remotes, 1):
            marks: list[str] = []
            low = info.name.lower()
            if low == default_single:
                marks.append("mặc định sync/list/dl")
            if low == def_src:
                marks.append("nguồn backup-data")
            if low == def_dst:
                marks.append("đích backup-data")
            mark_str = f" {CYAN_BOLD}({', '.join(marks)}){RESET}" if marks else ""
            print(f"  [{idx}] {WHITE}{info.name:<22}{RESET} {_format_remote_badges(info)}{mark_str}")
    print(f"{GRAY}{'─' * 74}{RESET}\n")


def _prompt_remote_name(prompt_text: str, default_name: str, existing_names: set[str]) -> str:
    while True:
        raw = input(f"{prompt_text} [{default_name}]: ").strip()
        if raw.lower() in ("q", "quit", "exit"):
            raise KeyboardInterrupt
        candidate = raw or default_name
        try:
            clean = validate_remote_name(candidate)
        except ValueError as exc:
            print(f"{RED}❌ {exc}{RESET}")
            continue
        if f"{clean.lower()}:" in existing_names:
            confirm = input(
                f"{YELLOW}⚠️  Remote '{clean}:' đã tồn tại. Ghi đè cấu hình remote này? [y/N]: {RESET}"
            ).strip().lower()
            if confirm not in ("y", "yes"):
                continue
        return clean


def _terminate_proc_safely(proc: subprocess.Popen, timeout_sec: float = 3.0) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=timeout_sec)
        return
    except Exception:
        pass
    try:
        proc.kill()
        proc.wait(timeout=timeout_sec)
    except Exception:
        pass


def _write_stdin_line(proc: subprocess.Popen, answer: str) -> None:
    if proc.stdin is None:
        return
    proc.stdin.write(f"{answer}\n")
    proc.stdin.flush()


def run_localized_reconnect(
    rclone_exe: str,
    remote_name: str,
    *,
    auto_browser_auth: bool = True,
    popen_factory=subprocess.Popen,
) -> int:
    """
    Chạy `rclone config reconnect <remote>:` và thay các câu hỏi tiếng Anh kỹ thuật
    (`Use web browser...`, `Configure this as a Shared Drive...`) bằng tiếng Việt dễ hiểu.
    Tự động chọn `y` cho xác thực qua trình duyệt khi `auto_browser_auth=True`.
    """
    target = f"{remote_name.strip().rstrip(':')}:"
    proc = popen_factory(
        [rclone_exe, "config", "reconnect", target],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        shell=False,
    )

    pending_prompt: str | None = None
    in_shared_drive_extra = False
    try:
        if proc.stdout is not None:
            for raw_line in proc.stdout:
                line = raw_line.rstrip("\r\n")
                stripped = line.strip()
                if not stripped:
                    continue

                if "Use web browser to automatically authenticate rclone with remote?" in stripped:
                    pending_prompt = "browser_auth"
                    print(
                        f"{CYAN_BOLD}🌐 Đang tự động chọn xác thực qua trình duyệt web (Có)...{RESET}"
                        if auto_browser_auth
                        else f"{CYAN_BOLD}🌐 Bạn có muốn dùng trình duyệt web để tự động xác thực không?{RESET}"
                    )
                    continue

                if "Configure this as a Shared Drive (Team Drive)?" in stripped:
                    pending_prompt = "team_drive"
                    continue

                if pending_prompt == "browser_auth":
                    if stripped.startswith("n) No"):
                        pending_prompt = None
                        if auto_browser_auth:
                            _write_stdin_line(proc, "y")
                        else:
                            ans = input("Chọn [y hoặc n, Enter=y]: ").strip().lower()
                            _write_stdin_line(proc, "n" if ans in ("n", "no") else "y")
                    continue

                if pending_prompt == "team_drive":
                    if stripped.startswith("n) No"):
                        pending_prompt = None
                        print(
                            f"\n{CYAN_BOLD}▸ Đây có phải là Bộ nhớ dùng chung (Shared Drive / Team Drive) "
                            f"của Google Workspace không?{RESET}"
                        )
                        print(
                            f"  • Chọn {GREEN}[n]{RESET} (Không — mặc định): "
                            "Nếu dùng Google Drive cá nhân (My Drive thông thường)."
                        )
                        print(
                            f"  • Chọn {YELLOW}[y]{RESET} (Có): "
                            "Chỉ chọn khi muốn trỏ remote vào Shared Drive của công ty/tổ chức."
                        )
                        ans = input("Chọn [y hoặc n, Enter=n]: ").strip().lower()
                        use_shared = ans in ("y", "yes")
                        if use_shared:
                            in_shared_drive_extra = True
                        _write_stdin_line(proc, "y" if use_shared else "n")
                    continue

                # Dịch các dòng trạng thái OAuth quen thuộc sang tiếng Việt gọn đẹp
                if "Make sure your Redirect URL is set to" in stripped:
                    continue
                if "Log in and authorize rclone for access" in stripped:
                    continue
                if "If your browser doesn't open automatically go to the following link:" in stripped:
                    url_part = stripped.split("link:", 1)[1].strip() if "link:" in stripped else ""
                    print(f"{YELLOW}👉 Nếu trình duyệt không tự mở, hãy mở liên kết sau:{RESET}")
                    if url_part:
                        print(f"   {CYAN_BOLD}{url_part}{RESET}")
                    continue
                if "Waiting for code..." in stripped:
                    print(f"{GRAY}⏳ Đang chờ bạn đăng nhập và cấp quyền trên trình duyệt...{RESET}")
                    continue
                if "Got code" in stripped:
                    print(f"{GREEN}✔ Đã nhận mã xác thực từ Google!{RESET}")
                    continue

                # In lại các thông báo lỗi / câu hỏi ngoài dự kiến (vd khi chọn Shared Drive = y)
                print(line)
                if in_shared_drive_extra and (stripped.endswith(">") or stripped.endswith("?")):
                    extra_ans = input("> ").strip()
                    _write_stdin_line(proc, extra_ans)

        rc = proc.wait(timeout=15)
        return rc
    except KeyboardInterrupt:
        _terminate_proc_safely(proc)
        raise
    finally:
        for stream in (proc.stdin, proc.stdout):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass


def _restore_rclone_conf_snapshot(cfg_path: Path, original_bytes: bytes | None) -> None:
    """Khôi phục nguyên trạng `rclone.conf` nếu tạo/xác thực remote bị hủy hoặc lỗi."""
    try:
        if original_bytes is None:
            if cfg_path.is_file():
                cfg_path.unlink()
            return
        tmp_path = cfg_path.with_name(f".{cfg_path.name}.restore.{os.getpid()}")
        tmp_path.write_bytes(original_bytes)
        os.replace(tmp_path, cfg_path)
    except OSError:
        pass


def _create_and_authorize_drive_remote(
    rclone_exe: str,
    cfg_path: Path,
    *,
    remote_name: str,
    scope: str,
    client_id: str,
    client_secret: str,
    account_hint: str,
) -> bool:
    """
    Hỏi xác nhận mở trình duyệt TRƯỚC khi sửa `rclone.conf`, tạo remote khung bằng
    `rclone config create` (KHÔNG chứa `client_secret` trên argv), chèn `client_secret`
    nguyên tử và chạy `run_localized_reconnect`. Nếu thất bại hoặc hủy giữa chừng,
    tự rollback `rclone.conf` về nguyên trạng để tránh để lại remote `empty token`.
    """
    print(f"\n{YELLOW}🌐 Chuẩn bị tạo remote `{remote_name}:` (scope: {scope}) và mở trình duyệt cho {account_hint}.{RESET}")
    confirm_auth = input("   Nhấn Enter để mở trình duyệt xác thực (hoặc nhấn 'q' để dừng)... ").strip().lower()
    if confirm_auth in ("q", "quit", "exit"):
        raise KeyboardInterrupt

    original_bytes: bytes | None = None
    if cfg_path.is_file():
        try:
            original_bytes = cfg_path.read_bytes()
        except OSError:
            original_bytes = None

    cmd = [
        rclone_exe,
        "config",
        "create",
        remote_name,
        "drive",
        f"scope={scope}",
        "team_drive=",
        "--non-interactive",
    ]
    if client_id:
        cmd.append(f"client_id={client_id}")

    print(f"\n{CYAN_BOLD}▸ Đang tạo remote `{remote_name}:` (scope: {scope})...{RESET}")
    proc = _run_rclone_capture(rclone_exe, cmd[1:], timeout_sec=30)
    if proc.returncode != 0:
        _restore_rclone_conf_snapshot(cfg_path, original_bytes)
        err_txt = (proc.stderr or proc.stdout).strip()
        print(f"{RED_BOLD}❌ Không thể tạo remote `{remote_name}:`{RESET}")
        if err_txt:
            print(f"{RED}   {err_txt}{RESET}")
        return False

    if client_secret:
        try:
            upsert_client_secret_in_rclone_conf(cfg_path, remote_name, client_secret)
        except Exception as exc:
            _restore_rclone_conf_snapshot(cfg_path, original_bytes)
            print(f"{RED_BOLD}❌ Không thể ghi client_secret vào rclone.conf: {exc}{RESET}")
            return False

    try:
        rec_code = run_localized_reconnect(rclone_exe, remote_name, auto_browser_auth=True)
    except KeyboardInterrupt:
        _restore_rclone_conf_snapshot(cfg_path, original_bytes)
        print(f"\n{YELLOW}↩️  Đã khôi phục nguyên trạng `rclone.conf` để tránh remote thiếu token.{RESET}")
        raise

    if rec_code != 0:
        _restore_rclone_conf_snapshot(cfg_path, original_bytes)
        print(
            f"{YELLOW}⚠️  Bước đăng nhập `{remote_name}:` chưa hoàn tất (exit {rec_code}).\n"
            f"   Đã khôi phục nguyên trạng `rclone.conf` (không để lại remote thiếu token).{RESET}"
        )
        return False

    print(f"{GREEN}✔ Đã thiết lập và xác thực `{remote_name}:` thành công!{RESET}")
    return True


def handle_status(rclone_exe: str) -> int:
    remotes = inspect_drive_remotes(rclone_exe)
    _print_remotes_status(remotes)
    return EXIT_OK


def handle_reconnect(rclone_exe: str, target_arg: str) -> int:
    remotes = inspect_drive_remotes(rclone_exe)
    if not remotes:
        print(f"{YELLOW}⚠️  Chưa có remote Google Drive nào để kết nối lại. Chạy `mod gdrive setup` trước.{RESET}")
        return EXIT_ERROR

    selected: RemoteInfo | None = None
    if target_arg and target_arg != "__PROMPT__":
        norm = target_arg.strip().rstrip(":").lower()
        for info in remotes:
            if info.clean_name.lower() == norm:
                selected = info
                break
        if selected is None:
            available = ", ".join(r.name for r in remotes)
            print(f"{RED}❌ Không tìm thấy remote Google Drive '{target_arg}'. Remote hiện có: {available}{RESET}")
            return EXIT_ERROR
    else:
        _print_remotes_status(remotes)
        while selected is None:
            raw = input(f"Chọn remote cần kết nối lại (1-{len(remotes)}, 'q' để hủy): ").strip()
            if raw.lower() in ("q", "quit", "exit"):
                return EXIT_CANCELLED
            if raw.isdigit():
                idx = int(raw)
                if 1 <= idx <= len(remotes):
                    selected = remotes[idx - 1]
                    continue
            for info in remotes:
                if raw.rstrip(":").lower() == info.clean_name.lower():
                    selected = info
                    break
            if selected is None:
                print(f"{RED}Lựa chọn không hợp lệ '{raw}'.{RESET}")

    print(f"\n{CYAN_BOLD}▸ Đang làm mới xác thực OAuth cho `{selected.name}`...{RESET}")
    print(f"{GRAY}  (Dùng khi refresh token hết hạn sau 7 ngày hoặc gặp lỗi `invalid_grant`){RESET}")
    rc = run_localized_reconnect(rclone_exe, selected.clean_name, auto_browser_auth=True)
    if rc == 0:
        print(f"\n{GREEN_BOLD}✅ Đã kết nối lại `{selected.name}` thành công!{RESET}\n")
        return EXIT_OK
    print(f"\n{RED}❌ Kết nối lại `{selected.name}` thất bại (exit {rc}).{RESET}\n")
    return rc


def handle_rename(rclone_exe: str, rename_args: list[str]) -> int:
    if len(rename_args) > 2:
        print(f"{RED}❌ Lỗi: Cú pháp `mod gdrive setup --rename [<tên_cũ> <tên_mới>]` chỉ nhận tối đa 2 tên remote.{RESET}")
        return EXIT_ERROR

    cfg_path = get_rclone_config_path(rclone_exe)
    if cfg_path is None:
        print(f"{RED}❌ Không xác định được đường dẫn `rclone.conf` từ `rclone config file`.{RESET}")
        return EXIT_ERROR
    if is_rclone_config_encrypted(cfg_path):
        print(
            f"{YELLOW}⚠️  File `rclone.conf` đang bật mã hóa ({cfg_path}).\n"
            f"   Hãy chạy `rclone config` rồi chọn phím `r` (Rename remote) để đổi tên an toàn.{RESET}"
        )
        return EXIT_ERROR

    remotes = inspect_drive_remotes(rclone_exe)
    if not remotes:
        print(f"{YELLOW}⚠️  Chưa có remote Google Drive nào để đổi tên.{RESET}")
        return EXIT_ERROR

    if len(rename_args) >= 1:
        old_raw = rename_args[0].strip().rstrip(":")
        old_match = next((r for r in remotes if r.clean_name.lower() == old_raw.lower()), None)
        if old_match is None:
            available = ", ".join(r.name for r in remotes)
            print(f"{RED}❌ Không tìm thấy remote Google Drive '{rename_args[0]}'. Remote hiện có: {available}{RESET}")
            return EXIT_ERROR
        old_name = old_match.clean_name
    else:
        _print_remotes_status(remotes)
        selected = None
        while selected is None:
            raw = input(f"Chọn remote cần đổi tên (1-{len(remotes)}, 'q' để hủy): ").strip()
            if raw.lower() in ("q", "quit", "exit"):
                return EXIT_CANCELLED
            if raw.isdigit() and 1 <= int(raw) <= len(remotes):
                selected = remotes[int(raw) - 1]
                continue
            selected = next((r for r in remotes if r.clean_name.lower() == raw.rstrip(":").lower()), None)
            if selected is None:
                print(f"{RED}Lựa chọn không hợp lệ '{raw}'.{RESET}")
        old_name = selected.clean_name

    if len(rename_args) == 2:
        new_raw = rename_args[1]
    else:
        new_raw = input(f"Nhập tên mới cho `{old_name}:` ('q' để hủy): ").strip()
        if new_raw.lower() in ("q", "quit", "exit"):
            return EXIT_CANCELLED

    try:
        new_name = validate_remote_name(new_raw)
        rename_remote_in_rclone_conf(cfg_path, old_name, new_name)
    except (ValueError, RuntimeError, FileNotFoundError) as exc:
        print(f"{RED}❌ {exc}{RESET}")
        return EXIT_ERROR

    updated_keys = update_gdrive_config_after_rename(old_name, new_name)
    print(f"\n{GREEN_BOLD}✅ Đã đổi tên remote `{old_name}:` → `{new_name}:` thành công!{RESET}")
    if updated_keys:
        print(f"{GRAY}   Đã tự động cập nhật cấu hình Mod CLI: {', '.join(updated_keys)}{RESET}")
    _print_remotes_status(inspect_drive_remotes(rclone_exe))
    return EXIT_OK


def handle_set_default(rclone_exe: str, target_arg: str) -> int:
    remotes = inspect_drive_remotes(rclone_exe)
    if not remotes:
        print(f"{YELLOW}⚠️  Chưa có remote Google Drive nào để đặt làm mặc định. Chạy `mod gdrive setup` trước.{RESET}")
        return EXIT_ERROR

    selected: RemoteInfo | None = None
    if target_arg and target_arg != "__PROMPT__":
        norm = target_arg.strip().rstrip(":").lower()
        selected = next((r for r in remotes if r.clean_name.lower() == norm), None)
        if selected is None:
            available = ", ".join(r.name for r in remotes)
            print(f"{RED}❌ Không tìm thấy remote Google Drive '{target_arg}'. Remote hiện có: {available}{RESET}")
            return EXIT_ERROR
    else:
        _print_remotes_status(remotes)
        while selected is None:
            raw = input(f"Chọn remote đặt làm mặc định cho sync/list/dl (1-{len(remotes)}, 'q' để hủy): ").strip()
            if raw.lower() in ("q", "quit", "exit"):
                return EXIT_CANCELLED
            if raw.isdigit() and 1 <= int(raw) <= len(remotes):
                selected = remotes[int(raw) - 1]
                continue
            selected = next((r for r in remotes if r.clean_name.lower() == raw.rstrip(":").lower()), None)
            if selected is None:
                print(f"{RED}Lựa chọn không hợp lệ '{raw}'.{RESET}")

    _save_default_remote_name(selected.name)
    print(f"\n{GREEN_BOLD}✅ Đã đặt `{selected.name}` làm remote mặc định cho `sync` / `list` / `dl` (và `remote`, `del-fd`, `url`/`link`)!{RESET}")
    _print_remotes_status(remotes)
    return EXIT_OK


def handle_wizard(rclone_exe: str) -> int:
    remotes = inspect_drive_remotes(rclone_exe)
    _print_remotes_status(remotes)
    existing_names = {r.name.lower() for r in remotes}

    print(f"{CYAN_BOLD}▸ Chọn chế độ thiết lập:{RESET}")
    print(f"  [1] Thiết lập {WHITE}1 remote{RESET} để dùng mặc định (dùng cho `sync` / `list` / `dl`) [mặc định]")
    print(f"  [2] Thiết lập {WHITE}2 remote{RESET} để sao lưu dữ liệu (A: {GREEN}read-only{RESET}, B: {YELLOW}full access{RESET})")
    while True:
        mode = input("Chọn [1 hoặc 2, Enter=1, 'q' để hủy]: ").strip().lower()
        if mode in ("q", "quit", "exit"):
            return EXIT_CANCELLED
        if not mode or mode == "1":
            dual_mode = False
            break
        if mode == "2":
            dual_mode = True
            break
        print(f"{RED}Vui lòng nhập 1 hoặc 2.{RESET}")

    cfg_path = get_rclone_config_path(rclone_exe)
    if is_rclone_config_encrypted(cfg_path):
        print(f"\n{YELLOW}{'=' * 74}{RESET}")
        print(f"{YELLOW}⚠️  File cấu hình rclone đang bật mã hóa ({cfg_path}){RESET}")
        print("  Để bảo toàn mã hóa, công cụ sẽ mở trực tiếp `rclone config`.")
        print("  Khi tạo remote loại `drive`, hãy dán cùng Client ID / Client Secret riêng:")
        if dual_mode:
            print(f"    • Remote A (nguồn): scope = {GREEN}2 (drive.readonly){RESET}")
            print(f"    • Remote B (đích) : scope = {YELLOW}1 (drive - full access){RESET}")
        else:
            print(f"    • Remote đơn      : scope = {YELLOW}1 (drive - full access){RESET}")
        print(f"{YELLOW}{'=' * 74}{RESET}\n")
        return subprocess.run([rclone_exe, "config"], shell=False).returncode

    if cfg_path is None:
        print(f"{RED}❌ Không xác định được đường dẫn `rclone.conf` từ `rclone config file`.{RESET}")
        return EXIT_ERROR

    print(f"\n{GRAY}💡 Chưa có Client ID / Client Secret? Xem hướng dẫn nhanh bằng: `mod gdrive guide`{RESET}")
    client_id = input("Nhập Google OAuth Client ID (Enter để bỏ qua): ").strip()
    client_secret = ""
    if client_id:
        client_secret = getpass.getpass("Nhập Google OAuth Client Secret (ẩn khi gõ): ").strip()
        if not client_secret:
            print(f"{YELLOW}⚠️  Bạn đã nhập Client ID nhưng để trống Client Secret.{RESET}")
            cont = input("Tiếp tục? [y/N]: ").strip().lower()
            if cont not in ("y", "yes"):
                return EXIT_CANCELLED
    else:
        print(
            f"{YELLOW}⚠️  Bỏ trống Client ID sẽ dùng OAuth Client mặc định của rclone "
            f"(đang ngừng hỗ trợ trong 2026 & dễ bị giới hạn tốc độ).{RESET}"
        )
        cont = input("Bạn vẫn muốn tiếp tục không có Client ID riêng? [y/N]: ").strip().lower()
        if cont not in ("y", "yes"):
            return EXIT_CANCELLED

    if dual_mode:
        src_name = _prompt_remote_name("Tên remote NGUỒN (tài khoản A - read-only)", "drive_a", existing_names)
        while True:
            dst_name = _prompt_remote_name("Tên remote ĐÍCH (tài khoản B - full access)", "drive_b", existing_names)
            if dst_name.lower() == src_name.lower():
                print(f"{RED}❌ Tên remote đích phải khác remote nguồn ('{src_name}').{RESET}")
                continue
            break

        ok_a = _create_and_authorize_drive_remote(
            rclone_exe,
            cfg_path,
            remote_name=src_name,
            scope="drive.readonly",
            client_id=client_id,
            client_secret=client_secret,
            account_hint="tài khoản Google Drive NGUỒN (A)",
        )
        ok_b = _create_and_authorize_drive_remote(
            rclone_exe,
            cfg_path,
            remote_name=dst_name,
            scope="drive",
            client_id=client_id,
            client_secret=client_secret,
            account_hint="tài khoản Google Drive ĐÍCH (B)",
        )

        if ok_a and ok_b:
            save_backup_defaults(f"{src_name}:", f"{dst_name}:")
            _print_remotes_status(inspect_drive_remotes(rclone_exe))
            print(f"{GREEN_BOLD}✅ Hoàn tất thiết lập 2 remote `{src_name}:` và `{dst_name}:`!{RESET}")
            print(f"{CYAN_BOLD}📋 2 bước tiếp theo:{RESET}")
            print(f"  1. Trên Google Drive tài khoản A: Share folder nguồn cho Gmail B quyền Viewer (không chặn sao chép).")
            print(f"  2. Chạy thử: `mod gdrive backup-data` (hoặc thêm `--dry-run` để mô phỏng trước).\n")
            return EXIT_OK
        return EXIT_ERROR

    single_name = _prompt_remote_name("Tên remote Google Drive", "gdrive", existing_names)
    ok_single = _create_and_authorize_drive_remote(
        rclone_exe,
        cfg_path,
        remote_name=single_name,
        scope="drive",
        client_id=client_id,
        client_secret=client_secret,
        account_hint="tài khoản Google Drive của bạn",
    )
    if ok_single:
        _save_default_remote_name(f"{single_name}:")
        _print_remotes_status(inspect_drive_remotes(rclone_exe))
        print(f"{GREEN_BOLD}✅ Hoàn tất thiết lập remote mặc định `{single_name}:`!{RESET}\n")
        return EXIT_OK
    return EXIT_ERROR


def parse_setup_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="mod gdrive setup",
        description="Wizard gọn nhẹ thiết lập, kiểm tra trạng thái và kết nối lại rclone Google Drive remotes.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--status",
        action="store_true",
        help="Hiển thị trạng thái các remote Google Drive hiện có (ẩn hoàn toàn token/secret).",
    )
    mode.add_argument(
        "--reconnect",
        nargs="?",
        const="__PROMPT__",
        default=None,
        help="Gia hạn OAuth cho 1 remote (hữu ích khi token chế độ Testing hết hạn sau 7 ngày).",
    )
    mode.add_argument(
        "--rename",
        nargs="*",
        default=None,
        metavar="REMOTE",
        help="Đổi tên 1 remote Google Drive đã cấu hình (`--rename [<tên_cũ> <tên_mới>]`).",
    )
    mode.add_argument(
        "--set-default",
        nargs="?",
        const="__PROMPT__",
        default=None,
        dest="set_default",
        metavar="REMOTE",
        help="Đổi remote mặc định dùng cho các lệnh `sync` / `list` / `dl` / `remote` / `del-fd` / `url`.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    raw = sys.argv[1:] if argv is None else list(argv)
    try:
        args = parse_setup_args(raw)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else EXIT_ERROR

    rclone_exe = resolve_rclone_exe()
    try:
        if args.status:
            return handle_status(rclone_exe)
        if args.reconnect is not None:
            return handle_reconnect(rclone_exe, args.reconnect)
        if args.rename is not None:
            return handle_rename(rclone_exe, args.rename)
        if args.set_default is not None:
            return handle_set_default(rclone_exe, args.set_default)
        return handle_wizard(rclone_exe)
    except KeyboardInterrupt:
        print(f"\n{GRAY}>>> Đã hủy thiết lập.{RESET}")
        return EXIT_CANCELLED
    except ModCLIError:
        raise


if __name__ == "__main__":
    sys.exit(main())
