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


def _validate_extension(raw_ext: str) -> str | None:
    clean = (raw_ext or "").strip().lstrip(".").lower()
    if not clean or not VALID_EXT_RE.match(clean):
        return None
    return clean


def _parse_args(args: list[str]) -> tuple[str | None, list[str], bool, bool]:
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
            print('Cách dùng: mod file delete <folder> <ext1,ext2,...> [--dry-run] [-y | --yes]')
            sys.exit(1)
        else:
            positional.append(arg)

    if len(positional) != 2:
        return None, [], dry_run, auto_yes

    folder = positional[0]
    ext_list = positional[1].split(",")
    return folder, ext_list, dry_run, auto_yes


def delete_files_by_ext_list(
    folder: str,
    ext_list: list[str],
    *,
    dry_run: bool = False,
    auto_yes: bool = False,
) -> int:
    """
    Xóa tất cả file có extension trong ext_list thuộc folder (không dùng glob, chống traversal,
    hỗ trợ --dry-run, xác nhận [y/N] và giữ nguyên KeyboardInterrupt cho mã thoát 130).
    """
    if not os.path.isdir(folder):
        print(f"[ERROR] Folder không tồn tại: {folder}")
        sys.exit(1)

    folder_real = os.path.realpath(folder)
    normalized_exts: list[str] = []
    seen_exts: set[str] = set()
    for ext in ext_list:
        clean = _validate_extension(ext)
        if clean is None:
            print(f"[ERROR] Extension không hợp lệ: '{ext}' (chỉ chấp nhận chữ/số/`_`/`+`/`-`).")
            sys.exit(1)
        if clean not in seen_exts:
            seen_exts.add(clean)
            normalized_exts.append(clean)

    if not normalized_exts:
        print("[ERROR] Danh sách extension cần xóa không hợp lệ hoặc đang trống.")
        sys.exit(1)

    entries = sorted(os.listdir(folder_real))
    to_delete: list[str] = []
    seen_paths: set[str] = set()

    for ext in normalized_exts:
        suffix = f".{ext}"
        matches = [
            os.path.join(folder_real, name)
            for name in entries
            if name.lower().endswith(suffix)
        ]
        safe_matches = [
            p for p in matches if os.path.isfile(p) and _is_strictly_inside(folder_real, p)
        ]
        if not safe_matches:
            print(f"[INFO] Không tìm thấy file hợp lệ có extension '{suffix}' trong: {folder}")
            continue
        for file_path in safe_matches:
            norm = os.path.normcase(os.path.normpath(file_path))
            if norm not in seen_paths:
                seen_paths.add(norm)
                to_delete.append(file_path)

    if not to_delete:
        print("[INFO] Không có file nào phù hợp để xóa.")
        return 0

    print(f"\n[PLAN] Sẽ xóa {len(to_delete)} file trong: {folder}")
    for file_path in to_delete:
        print(f"  - {file_path}")

    # --dry-run luôn ưu tiên cao hơn -y/--yes và tuyệt đối không sửa filesystem
    if dry_run:
        print(f"\n[DRY-RUN] Đã mô phỏng xóa {len(to_delete)} file (không có thay đổi nào trên ổ đĩa).")
        return 0

    if not auto_yes:
        try:
            ans = input(f"\nXác nhận xóa vĩnh viễn {len(to_delete)} file trên? [y/N]: ").strip().lower()
        except EOFError:
            print("\n[CANCELLED] Đã hủy (EOF) — không có file nào bị xóa.")
            return 0
        if ans not in ("y", "yes"):
            print("[CANCELLED] Đã hủy — không có file nào bị xóa.")
            return 0

    total_deleted = 0
    total_failed = 0
    for file_path in to_delete:
        try:
            if not _is_strictly_inside(folder_real, file_path) or not os.path.isfile(file_path):
                print(f"[FAILED]  {file_path} — đối tượng thay đổi hoặc nằm ngoài thư mục mục tiêu.")
                total_failed += 1
                continue
            os.remove(file_path)
            print(f"[DELETED] {file_path}")
            total_deleted += 1
        except Exception as e:
            print(f"[FAILED]  {file_path} — {e}")
            total_failed += 1

    print(f"\nHoàn tất: {total_deleted} file đã xóa, {total_failed} file thất bại.")
    return 1 if total_failed > 0 else 0


def main(argv: list[str] | None = None):
    raw_args = sys.argv[1:] if argv is None else list(argv)
    folder, ext_list, dry_run, auto_yes = _parse_args(raw_args)
    if folder is None:
        print('Cách dùng: mod file delete <folder> <ext1,ext2,...> [--dry-run] [-y | --yes]')
        print('Ví dụ:     mod file delete "C:/Downloads" "txt,jpg,png" --dry-run')
        sys.exit(1)

    rc = delete_files_by_ext_list(folder, ext_list, dry_run=dry_run, auto_yes=auto_yes)
    sys.exit(rc)


if __name__ == "__main__":
    main()
