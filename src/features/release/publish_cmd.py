"""
publish_cmd.py - Commit/Push Git, gắn tag SemVer & tạo GitHub Release [Dev Mode]:
  mod publish [--bump patch|minor|major|none | --version X.Y.Z] [-m "..."] [--no-assets] [--notes-file <path>] [-y]
"""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
if hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

_SRC_ROOT = Path(__file__).resolve().parents[2]
if str(_SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(_SRC_ROOT))

from features.release.release_common import (  # noqa: E402
    CYAN_BOLD,
    GRAY,
    GREEN,
    GREEN_BOLD,
    RED_BOLD,
    RESET,
    WHITE,
    YELLOW,
    bump_semver,
    check_git_and_gh,
    ensure_dev_mode,
    generate_release_notes,
    get_ahead_count,
    get_git_status_porcelain,
    get_latest_git_tag,
    get_repo_root,
    get_unsynced_version_files,
    normalize_semver,
    prompt_commit_message,
    prompt_confirm,
    prompt_semver_choice,
    read_current_version,
    sync_version_files,
    tag_exists_locally,
    tag_exists_on_remote,
    verify_release_artifacts,
)
from utils.errors import ModCLIError, handle_cli_error  # noqa: E402


def build_publish_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mod publish",
        description="Commit & push lên GitHub, gắn tag SemVer vX.Y.Z và xuất bản GitHub Release qua gh CLI.",
    )
    ver_group = parser.add_mutually_exclusive_group()
    ver_group.add_argument(
        "--bump",
        choices=("patch", "minor", "major", "none"),
        default=None,
        help="Tăng phiên bản SemVer so với src/configs/version.py hiện tại.",
    )
    ver_group.add_argument(
        "--version",
        dest="explicit_version",
        default=None,
        help="Chỉ định trực tiếp phiên bản SemVer mục tiêu (ví dụ: 1.2.0).",
    )
    parser.add_argument(
        "-m",
        "--message",
        dest="commit_message",
        default=None,
        help="Git commit message (mặc định dùng Conventional Commits theo phiên bản phát hành).",
    )
    parser.add_argument(
        "--no-assets",
        action="store_true",
        help="Chỉ gắn tag & tạo GitHub Release từ mã nguồn (không đính kèm bộ cài .exe / .zip).",
    )
    parser.add_argument(
        "--notes-file",
        default=None,
        help="Đường dẫn tệp Markdown release notes tùy chỉnh thay cho nội dung tự động sinh.",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Tự động xác nhận, không hỏi lại [y/N].",
    )
    return parser


def _run_git_or_gh(cmd: list[str], cwd: Path, label: str) -> subprocess.CompletedProcess[str]:
    print(f"\n{CYAN_BOLD}▸ {label}{RESET}")
    print(f"{GRAY}  $ {' '.join(cmd)}{RESET}")
    proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.stdout.strip():
        print(proc.stdout.strip())
    if proc.returncode != 0:
        if proc.stderr.strip():
            print(f"{RED_BOLD}{proc.stderr.strip()}{RESET}")
        raise ModCLIError(
            title=f"Thất bại ở bước: {label}",
            reason=(proc.stderr or proc.stdout).strip() or f"Lệnh thoát với mã lỗi {proc.returncode}.",
            suggestion="Kiểm tra trạng thái Git/GitHub CLI và kết nối mạng rồi thử lại.",
        )
    return proc


def run_publish(
    *,
    bump: str | None = None,
    explicit_version: str | None = None,
    commit_message: str | None = None,
    no_assets: bool = False,
    notes_file: str | None = None,
    confirm: bool = True,
    auto_yes: bool = False,
    allow_bump_sync: bool = True,
    repo_root: Path | None = None,
) -> int:
    """Thực thi xuất bản Git commit/push, tag SemVer và GitHub Release."""
    ensure_dev_mode("publish")
    root = get_repo_root(repo_root)

    # 1. Preflight Git & GitHub CLI
    env_check = check_git_and_gh(root)
    if not env_check["ok"]:
        print(f"{RED_BOLD}❌ Điều kiện Git / GitHub CLI chưa sẵn sàng:{RESET}")
        for err in env_check["errors"]:
            print(f"  - {err}")
        return 1

    branch = env_check["branch"]
    if branch != "main":
        print(f"{YELLOW}⚠️  Lưu ý: Bạn đang ở nhánh `{branch}` (không phải `main`).{RESET}")

    if notes_file and not Path(notes_file).is_file():
        print(f"{RED_BOLD}❌ Không tìm thấy file release notes: `{notes_file}`.{RESET}")
        return 1

    current_version = read_current_version(root)

    # 2. Xác định phiên bản SemVer mục tiêu
    try:
        if explicit_version is not None:
            target_version = normalize_semver(explicit_version)
        elif bump is not None:
            target_version = bump_semver(current_version, bump)
        elif confirm and not auto_yes:
            target_version, _ = prompt_semver_choice(current_version)
        else:
            target_version = current_version
    except ValueError as exc:
        print(f"{RED_BOLD}❌ {exc}{RESET}")
        return 1

    tag = f"v{target_version}"

    # 3. Kiểm tra trùng tag local/remote
    if tag_exists_locally(root, tag) or tag_exists_on_remote(root, tag):
        print(
            f"{RED_BOLD}❌ Tag `{tag}` đã tồn tại trên Git (local hoặc remote origin).{RESET}\n"
            f"{YELLOW}💡 Hãy nâng phiên bản bằng `--bump patch|minor|major` hoặc `--version X.Y.Z`.{RESET}"
        )
        return 1

    # 4. Kiểm tra artifact khớp đúng `v<target_version>` (trừ khi --no-assets)
    artifact_check = None
    if not no_assets:
        artifact_check = verify_release_artifacts(root, target_version)
        if not artifact_check["ok"]:
            print(
                f"{RED_BOLD}❌ Chưa có đủ bộ sản phẩm đóng gói khớp với phiên bản `{tag}` trong `dist\\installer\\`.{RESET}"
            )
            for item in artifact_check["missing"]:
                print(f"  {RED_BOLD}• Thiếu:{RESET} {item}")
            for item in artifact_check["mismatched"]:
                print(f"  {RED_BOLD}• Sai lệch:{RESET} {item}")
            print(
                f"\n{YELLOW}💡 Không được phép phát hành bản build lệch phiên bản hoặc thiếu kiểm chứng SHA-256.\n"
                f"   Hãy chạy `mod production` (ví dụ: `mod production --bump patch`) để build lại đồng bộ rồi xuất bản,\n"
                f"   hoặc dùng thêm cờ `--no-assets` nếu chỉ muốn phát hành mã nguồn (tag-only).{RESET}"
            )
            return 1

    dirty_before = get_git_status_porcelain(root)
    unsynced_files = get_unsynced_version_files(root, target_version) if allow_bump_sync else []
    needs_bump_sync = bool(unsynced_files)
    will_have_changes = bool(dirty_before) or needs_bump_sync

    resolved_commit_msg = (commit_message or "").strip()
    if will_have_changes and not resolved_commit_msg:
        default_msg = f"chore(release): release {tag}"
        if confirm and not auto_yes:
            resolved_commit_msg = prompt_commit_message(default_msg)
        else:
            resolved_commit_msg = default_msg

    # 5. Xác nhận 1 lần (khi gọi trực tiếp `mod publish`)
    if confirm:
        git_plan = (
            f"Commit {len(dirty_before) + len(unsynced_files)} mục thay đổi & push `{branch}`"
            if will_have_changes
            else f"Working tree sạch — bỏ qua commit (push lên `{branch}` nếu có commit mới)"
        )
        assets_plan = (
            "Không đính kèm file build (--no-assets, chỉ source archive)"
            if no_assets
            else f"3 tệp (`ModCLI-Setup-{tag}.exe`, `ModCLI-Portable-{tag}-win64.zip`, `SHA256SUMS.txt`)"
        )
        summary_lines = [
            f"Nhánh Git hiện tại : {WHITE}{branch}{RESET} ({env_check['remote_url']})",
            f"Tài khoản GitHub   : {WHITE}{env_check['gh_user']}{RESET}",
            f"Phiên bản phát hành: {WHITE}v{current_version} -> {tag}{RESET}",
            f"Hành động Git      : {WHITE}{git_plan}{RESET}",
            f"GitHub Release     : {WHITE}Tag {tag} (latest) | {assets_plan}{RESET}",
        ]
        if resolved_commit_msg:
            summary_lines.append(f"Commit message     : {WHITE}{resolved_commit_msg}{RESET}")
        if not prompt_confirm("🚀 KẾ HOẠCH XUẤT BẢN GITHUB RELEASE (MOD PUBLISH)", summary_lines, auto_yes=auto_yes):
            print(f"{YELLOW}Đã hủy quy trình xuất bản.{RESET}")
            return 0

    # 6. Đồng bộ phiên bản nếu `mod publish` bump trực tiếp (--no-assets)
    if needs_bump_sync:
        changed = sync_version_files(root, target_version)
        print(f"{GREEN}✔ Đã đồng bộ phiên bản {tag} vào {len(changed)} tệp.{RESET}")

    # 7. Git Commit & Push (xử lý trơn tru cả khi working tree sạch)
    dirty_now = get_git_status_porcelain(root)
    if dirty_now:
        _run_git_or_gh(["git", "add", "-A"], root, "Git Add toàn bộ thay đổi")
        _run_git_or_gh(["git", "commit", "-m", resolved_commit_msg], root, "Git Commit")
        _run_git_or_gh(["git", "push", "-u", "origin", branch], root, f"Git Push lên origin/{branch}")
    else:
        print(f"\n{YELLOW}ℹ️  Working tree đang sạch — bỏ qua bước `git commit`.{RESET}")
        ahead = get_ahead_count(root)
        if ahead > 0:
            _run_git_or_gh(["git", "push", "-u", "origin", branch], root, f"Git Push {ahead} commit lên origin/{branch}")

    # 8. Annotated Tag & Push Tag
    prev_tag = get_latest_git_tag(root)
    _run_git_or_gh(["git", "tag", "-a", tag, "-m", f"Release {tag}"], root, f"Tạo Git Tag {tag}")
    _run_git_or_gh(["git", "push", "origin", tag], root, f"Push Git Tag {tag} lên origin")

    # 9. Tạo GitHub Release với Notes & Assets
    checksums_path = artifact_check["checksums_txt"] if artifact_check else None
    asset_args = [str(p) for p in artifact_check["assets"]] if artifact_check else []

    with tempfile.TemporaryDirectory(prefix="mod_rel_notes_") as tmp_dir:
        if notes_file:
            notes_path = Path(notes_file).resolve()
        else:
            notes_path = Path(tmp_dir) / f"release_notes_{tag}.md"
            notes_md = generate_release_notes(
                root,
                target_version,
                prev_tag=prev_tag,
                checksums_path=checksums_path,
            )
            notes_path.write_text(notes_md, encoding="utf-8", newline="\n")

        gh_cmd = [
            "gh",
            "release",
            "create",
            tag,
            *asset_args,
            "--title",
            f"Mod CLI {tag}",
            "--notes-file",
            str(notes_path),
            "--latest",
        ]
        _run_git_or_gh(gh_cmd, root, f"Phát hành GitHub Release {tag}")

    print(f"\n{GREEN_BOLD}✅ XUẤT BẢN GITHUB RELEASE {tag} THÀNH CÔNG!{RESET}\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_publish_parser()
    args = parser.parse_args(argv)
    try:
        return run_publish(
            bump=args.bump,
            explicit_version=args.explicit_version,
            commit_message=args.commit_message,
            no_assets=args.no_assets,
            notes_file=args.notes_file,
            confirm=True,
            auto_yes=args.yes,
        )
    except ModCLIError as exc:
        handle_cli_error(exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
