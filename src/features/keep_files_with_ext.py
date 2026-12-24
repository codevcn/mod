import os
import re
import sys

VALID_EXT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_+-]*$")


def _is_reparse_or_symlink(path: str) -> bool:
    if os.path.islink(path):
        return True
    try:
        attrs = getattr(os.lstat(path), "st_file_attributes", 0)
        return bool(attrs & 0x400)
    except OSError:
        return False


def _is_strictly_inside(root_real: str, candidate_path: str) -> bool:
    if _is_reparse_or_symlink(candidate_path):
        return False
    cand_real = os.path.realpath(candidate_path)
    try:
        return os.path.commonpath([root_real, cand_real]) == root_real and cand_real != root_real
    except ValueError:
        return False


def _parse_args(args: list[str]) -> tuple[str | None, str | None, bool, bool]:
    dry_run = False
    auto_yes = False
    positional: list[str] = []
    end_of_opts = False

    for arg in args:
        if end_of_opts:
            positional.append(arg)
        elif arg == "--":
            end_of_opts = True
        elif arg == "--dry-run":
            dry_run = True
        elif arg in ("-y", "--yes"):
            auto_yes = True
        elif arg.startswith("-"):
            print(f"[ERROR] Cờ không hợp lệ: '{arg}'")
            print('Cách dùng: mod file keep <folder> <ext> [--dry-run] [-y | --yes]')
            sys.exit(1)
        else:
            positional.append(arg)

    if len(positional) != 2:
        return None, None, dry_run, auto_yes

    return positional[0], positional[1], dry_run, auto_yes


def keep_files_with_ext(
    folder: str,
    ext: str,
    *,
    dry_run: bool = False,
    auto_yes: bool = False,
) -> int:
    """
    Xóa tất cả file KHÔNG có extension chỉ định trong folder (validate ext chặt,
    chống symlink/reparse point, hỗ trợ --dry-run, xác nhận [y/N] và không nuốt KeyboardInterrupt).
    """
    clean_ext = (ext or "").strip().lstrip(".").lower()
    if not clean_ext or not VALID_EXT_RE.match(clean_ext):
        print(f"[ERROR] Extension cần giữ lại không hợp lệ: '{ext}' (chỉ chấp nhận chữ/số/`_`/`+`/`-`).")
        sys.exit(1)
    ext_suffix = "." + clean_ext

    if not os.path.isdir(folder):
        print(f"[ERROR] Folder không tồn tại: {folder}")
        sys.exit(1)

    folder_real = os.path.realpath(folder)
    all_files = sorted(
        os.path.join(folder_real, f)
        for f in os.listdir(folder_real)
        if os.path.isfile(os.path.join(folder_real, f))
        and _is_strictly_inside(folder_real, os.path.join(folder_real, f))
    )

    if not all_files:
        print(f"[INFO] Folder trống (hoặc không có file hợp lệ): {folder}")
        return 0

    to_delete = [f for f in all_files if not f.lower().endswith(ext_suffix)]
    kept_files = [f for f in all_files if f.lower().endswith(ext_suffix)]

    if not to_delete:
        print(f"[INFO] Tất cả file đều có extension '{ext_suffix}', không cần xóa.")
        return 0

    print(f"\n[PLAN] Giữ lại {len(kept_files)} file ('{ext_suffix}'), sẽ xóa {len(to_delete)} file trong: {folder}")
    for file_path in to_delete:
        print(f"  - {file_path}")

    # --dry-run luôn ưu tiên cao hơn -y/--yes và tuyệt đối không sửa filesystem
    if dry_run:
        print(f"\n[DRY-RUN] Đã mô phỏng xóa {len(to_delete)} file (giữ lại {len(kept_files)} file; không có thay đổi nào trên ổ đĩa).")
        return 0

    if not auto_yes:
        try:
            ans = input(f"\nXác nhận xóa vĩnh viễn {len(to_delete)} file trên (chỉ giữ '{ext_suffix}')? [y/N]: ").strip().lower()
        except EOFError:
            print("\n[CANCELLED] Đã hủy (EOF) — không có file nào bị xóa.")
            return 0
        if ans not in ("y", "yes"):
            print("[CANCELLED] Đã hủy — không có file nào bị xóa.")
            return 0

    deleted = 0
    failed = 0
    for file_path in to_delete:
        try:
            if not _is_strictly_inside(folder_real, file_path) or not os.path.isfile(file_path):
                print(f"[FAILED]  {file_path} — đối tượng thay đổi hoặc nằm ngoài thư mục mục tiêu.")
                failed += 1
                continue
            os.remove(file_path)
            print(f"[DELETED] {file_path}")
            deleted += 1
        except Exception as e:
            print(f"[FAILED]  {file_path} — {e}")
            failed += 1

    kept = len(all_files) - deleted - failed
    print(f"\nHoàn tất: {deleted} file đã xóa, {failed} file thất bại, {kept} file được giữ lại ('{ext_suffix}').")
    return 1 if failed > 0 else 0


def main(argv: list[str] | None = None):
    raw_args = sys.argv[1:] if argv is None else list(argv)
    folder, ext, dry_run, auto_yes = _parse_args(raw_args)
    if folder is None or ext is None:
        print('Cách dùng: mod file keep <folder> <ext> [--dry-run] [-y | --yes]')
        print('Ví dụ:     mod file keep "C:/Downloads" "png" --dry-run')
        sys.exit(1)

    rc = keep_files_with_ext(folder, ext, dry_run=dry_run, auto_yes=auto_yes)
    sys.exit(rc)


if __name__ == "__main__":
    main()
