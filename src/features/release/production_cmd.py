"""
production_cmd.py - Chạy tuần tự `package` -> `publish` với ĐÚNG 1 LẦN xác nhận [Dev Mode]:
  mod production [--bump patch|minor|major|none | --version X.Y.Z] [-m "..."] [--skip-tests] [--notes-file <path>] [-y]
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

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

from features.release.package_cmd import run_package  # noqa: E402
from features.release.publish_cmd import run_publish  # noqa: E402
from features.release.release_common import (  # noqa: E402
    CYAN_BOLD,
    GREEN,
    RED_BOLD,
    RESET,
    WHITE,
    YELLOW,
    audit_spec_and_dependencies,
    bump_semver,
    check_git_and_gh,
    check_pyinstaller,
    ensure_dev_mode,
    get_git_status_porcelain,
    get_repo_root,
    get_unsynced_version_files,
    locate_iscc,
    normalize_semver,
    prompt_commit_message,
    prompt_confirm,
    prompt_semver_choice,
    read_current_version,
    restore_file_snapshots,
    snapshot_version_files,
    sync_version_files,
    tag_exists_locally,
    tag_exists_on_remote,
)
from utils.errors import ModCLIError, handle_cli_error  # noqa: E402


def build_production_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mod production",
        description="Chạy trọn gói quy trình đóng gói (`package`) và xuất bản GitHub Release (`publish`) tuần tự.",
    )
    ver_group = parser.add_mutually_exclusive_group()
    ver_group.add_argument(
        "--bump",
        choices=("patch", "minor", "major", "none"),
        default=None,
        help="Tăng phiên bản SemVer trước khi đóng gói và xuất bản.",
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
        "--skip-tests",
        action="store_true",
        help="Bỏ qua compileall/unittest/doctor trong pha `package`.",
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
        help="Tự động xác nhận toàn bộ quy trình, không hỏi lại [y/N].",
    )
    return parser


def run_production(
    *,
    bump: str | None = None,
    explicit_version: str | None = None,
    commit_message: str | None = None,
    skip_tests: bool = False,
    notes_file: str | None = None,
    auto_yes: bool = False,
    repo_root: Path | None = None,
) -> int:
    """
    Thực thi quy trình Production end-to-end:
    1. Preflight hợp nhất cho cả `package` & `publish` trước khi sửa file nào.
    2. Hỏi thông số còn thiếu (nếu chạy tương tác) & XÁC NHẬN ĐÚNG 1 LẦN DUY NHẤT.
    3. Đồng bộ phiên bản -> `run_package(..., confirm=False)` -> `run_publish(..., confirm=False)`.
       Nếu `run_package` thất bại, tự động rollback các tệp phiên bản về nguyên trạng.
    """
    ensure_dev_mode("production")
    root = get_repo_root(repo_root)

    # 1. Combined Preflight (Package + Publish) trước khi sửa bất kỳ tệp nào
    pyinstaller_ok, pyinstaller_info = check_pyinstaller(sys.executable)
    iscc_path = locate_iscc()
    audit = audit_spec_and_dependencies(root)
    env_check = check_git_and_gh(root)

    preflight_errors: list[str] = []
    if not pyinstaller_ok:
        preflight_errors.append(f"Thiếu PyInstaller trong `{sys.executable}` ({pyinstaller_info}).")
    if iscc_path is None:
        preflight_errors.append("Không tìm thấy Inno Setup 6 (`ISCC.exe`).")
    if audit["syntax_errors"]:
        preflight_errors.extend(f"Lỗi cú pháp: {e}" for e in audit["syntax_errors"])
    if audit["excluded_conflicts"]:
        preflight_errors.append(
            f"Module import trong `src/` bị nằm trong `excludes` của `modcli.spec`: {', '.join(audit['excluded_conflicts'])}"
        )
    if not env_check["ok"]:
        preflight_errors.extend(env_check["errors"])
    if notes_file and not Path(notes_file).is_file():
        preflight_errors.append(f"Không tìm thấy file release notes: `{notes_file}`.")

    if preflight_errors:
        print(f"{RED_BOLD}❌ Preflight toàn trình `mod production` chưa đạt:{RESET}")
        for err in preflight_errors:
            print(f"  - {err}")
        return 1

    if audit["missing_requirements"]:
        print(
            f"{YELLOW}⚠️  Cảnh báo: Module bên thứ ba chưa thấy trong `requirements.txt`: "
            f"{', '.join(audit['missing_requirements'])}{RESET}"
        )

    current_version = read_current_version(root)

    # 2. Xác định SemVer mục tiêu
    try:
        if explicit_version is not None:
            target_version = normalize_semver(explicit_version)
        elif bump is not None:
            target_version = bump_semver(current_version, bump)
        elif not auto_yes:
            target_version, _ = prompt_semver_choice(current_version)
        else:
            target_version = current_version
    except ValueError as exc:
        print(f"{RED_BOLD}❌ {exc}{RESET}")
        return 1

    tag = f"v{target_version}"
    if tag_exists_locally(root, tag) or tag_exists_on_remote(root, tag):
        print(
            f"{RED_BOLD}❌ Tag `{tag}` đã tồn tại trên Git (local hoặc remote origin).{RESET}\n"
            f"{YELLOW}💡 Hãy chọn phiên bản mới hơn qua `--bump patch|minor|major` hoặc `--version X.Y.Z`.{RESET}"
        )
        return 1

    dirty_before = get_git_status_porcelain(root)
    did_bump = target_version != current_version
    unsynced_files = get_unsynced_version_files(root, target_version)
    needs_sync = bool(unsynced_files)
    resolved_commit_msg = (commit_message or "").strip()
    if (dirty_before or needs_sync) and not resolved_commit_msg:
        default_msg = f"chore(release): release {tag}"
        if not auto_yes:
            resolved_commit_msg = prompt_commit_message(default_msg)
        else:
            resolved_commit_msg = default_msg

    # 3. HỎI XÁC NHẬN DUY NHẤT 1 LẦN CHO TOÀN BỘ QUY TRÌNH
    branch = env_check["branch"]
    tests_label = "Bỏ qua (--skip-tests)" if skip_tests else "compileall + unittest + doctor"
    if did_bump:
        bump_label = f"v{current_version} -> {tag} (đồng bộ {len(unsynced_files)} tệp version)"
    elif unsynced_files:
        rel_names = ", ".join(p.relative_to(root).as_posix() for p in unsynced_files)
        bump_label = f"Giữ nguyên {tag} (đồng bộ thêm {len(unsynced_files)} tệp còn lệch: {rel_names})"
    else:
        bump_label = f"Giữ nguyên {tag}"
    summary_lines = [
        f"Phiên bản mục tiêu : {WHITE}{bump_label}{RESET}",
        f"Nhánh Git / GitHub : {WHITE}{branch}{RESET} ({env_check['gh_user']} @ {env_check['remote_url']})",
        f"Pha 1 (Package)    : {WHITE}{tests_label} -> PyInstaller --onedir ({pyinstaller_info}) -> ISCC -> Smoke Test{RESET}",
        f"Pha 2 (Publish)    : {WHITE}Git commit/push -> Tag {tag} -> GitHub Release (Setup .exe + Portable .zip + SHA256SUMS){RESET}",
    ]
    if resolved_commit_msg:
        summary_lines.append(f"Commit message     : {WHITE}{resolved_commit_msg}{RESET}")

    if not prompt_confirm("🏭 KẾ HOẠCH PRODUCTION TOÀN TRÌNH (PACKAGE + PUBLISH)", summary_lines, auto_yes=auto_yes):
        print(f"{YELLOW}Đã hủy toàn bộ quy trình production.{RESET}")
        return 0

    # 4. Đồng bộ mọi tệp phiên bản còn lệch (kèm snapshot để rollback nếu pha Package thất bại)
    snapshots = snapshot_version_files(root)
    changed_version_files = sync_version_files(root, target_version)
    if changed_version_files:
        print(f"\n{GREEN}✔ Đã đồng bộ phiên bản {tag} vào {len(changed_version_files)} tệp.{RESET}")

    # 5. Pha 1: Đóng gói (`confirm=False` để KHÔNG hỏi lại lần 2)
    print(f"\n{CYAN_BOLD}=== PHA 1/2: ĐÓNG GÓI PRODUCTION (PACKAGE) ==={RESET}")
    try:
        rc_pkg = run_package(
            skip_tests=skip_tests,
            portable_only=False,
            confirm=False,
            auto_yes=True,
            repo_root=root,
        )
    except BaseException as exc:
        if changed_version_files:
            restore_file_snapshots(snapshots)
            print(f"{YELLOW}↩️  Đã rollback các tệp phiên bản về nguyên trạng trước khi chạy do lỗi ở pha Package.{RESET}")
        if isinstance(exc, ModCLIError):
            raise
        raise ModCLIError(
            title="Lỗi không mong muốn ở pha Package",
            reason=str(exc),
        ) from exc

    if rc_pkg != 0:
        if changed_version_files:
            restore_file_snapshots(snapshots)
            print(f"{YELLOW}↩️  Đã rollback các tệp phiên bản về nguyên trạng trước khi chạy vì pha Package thất bại.{RESET}")
        return rc_pkg

    # 6. Pha 2: Xuất bản GitHub Release (`confirm=False` để KHÔNG hỏi lại lần 2)
    print(f"\n{CYAN_BOLD}=== PHA 2/2: XUẤT BẢN GITHUB RELEASE (PUBLISH) ==={RESET}")
    return run_publish(
        bump="none",
        explicit_version=target_version,
        commit_message=resolved_commit_msg or f"chore(release): release {tag}",
        no_assets=False,
        notes_file=notes_file,
        confirm=False,
        auto_yes=True,
        allow_bump_sync=False,
        repo_root=root,
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_production_parser()
    args = parser.parse_args(argv)
    try:
        return run_production(
            bump=args.bump,
            explicit_version=args.explicit_version,
            commit_message=args.commit_message,
            skip_tests=args.skip_tests,
            notes_file=args.notes_file,
            auto_yes=args.yes,
        )
    except ModCLIError as exc:
        handle_cli_error(exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
