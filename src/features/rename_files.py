import os
import re
import secrets
import sys
from pathlib import Path

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from utils.errors import ModCLIError, handle_cli_error

_RESERVED_WIN_NAMES = frozenset(
    {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)
_INVALID_PREFIX_CHARS = set('/\\:*?"<>|\x00')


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


def validate_rename_prefix(prefix: str) -> str | None:
    """Validate prefix là đúng 1 thành phần tên file an toàn (không traversal, không tên thiết bị Windows)."""
    if not prefix or prefix in (".", "..") or ".." in prefix:
        return "Prefix không được rỗng hoặc chứa '..'."
    if any(ch in _INVALID_PREFIX_CHARS or ord(ch) < 32 for ch in prefix):
        return "Prefix chứa ký tự đường dẫn hoặc điều khiển không hợp lệ."
    if prefix.endswith((".", " ")):
        return "Prefix không được kết thúc bằng dấu chấm hoặc khoảng trắng."
    if prefix.split(".", 1)[0].upper() in _RESERVED_WIN_NAMES:
        return f"Prefix '{prefix}' trùng tên thiết bị dành riêng của Windows."
    return None


def _parse_args(args: list[str]) -> tuple[str | None, str, bool, bool]:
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
            # Cho phép prefix bắt đầu bằng '-' khi đã có <folder_path> (tương thích ngược C19, vd: mod file rename dir -draft)
            if len(positional) == 1:
                positional.append(arg)
                continue
            handle_cli_error(
                ModCLIError(
                    title=f"Cờ không hợp lệ cho `mod file rename`: '{arg}'",
                    reason=f"Không hỗ trợ cờ `{arg}`.",
                    suggestion='Ví dụ: `mod file rename "D:/folder" "prefix" --dry-run` hoặc dùng `--` trước tên bắt đầu bằng `-`.',
                )
            )
        else:
            positional.append(arg)

    if not positional:
        return None, "", dry_run, auto_yes
    if len(positional) > 2:
        handle_cli_error(
            ModCLIError(
                title="Quá nhiều tham số cho `mod file rename`",
                reason=f"Chỉ nhận `<folder_path>` và tùy chọn `[prefix]`, nhận được: {positional}.",
                suggestion='Bọc đường dẫn hoặc prefix có khoảng trắng trong dấu ngoặc kép.',
            )
        )

    folder_path = positional[0].strip()
    prefix = positional[1].strip() if len(positional) >= 2 else ""
    return folder_path, prefix, dry_run, auto_yes


def detect_prefix(files: list[str]) -> str | None:
    """
    Tự động phát hiện prefix từ danh sách file.
    Tìm các file có dạng <prefix>-<number>.<ext>.
    Chỉ chấp nhận prefix nếu có ít nhất 2 file cùng prefix.
    """
    pattern = re.compile(r"^(.+)-(\d+)\.[^.]+$")
    prefix_counts: dict[str, int] = {}

    for filename in files:
        match = pattern.match(filename)
        if match:
            detected = match.group(1)
            prefix_counts[detected] = prefix_counts.get(detected, 0) + 1

    valid_prefixes = {p: c for p, c in prefix_counts.items() if c >= 2}
    if not valid_prefixes:
        return None

    return max(valid_prefixes, key=lambda p: valid_prefixes[p])


def _make_unique_temp_path(folder_path: str, index: int, reserved: set[str]) -> str:
    """Tạo tên tệp tạm ngẫu nhiên không va chạm với tệp hiện có hay tệp đã đặt trước."""
    while True:
        token = secrets.token_hex(6)
        candidate_name = f".modcli_tmp_{token}_{index}"
        candidate_path = os.path.join(folder_path, candidate_name)
        key = os.path.normcase(candidate_name)
        if key not in reserved and not os.path.lexists(candidate_path):
            reserved.add(key)
            return candidate_path


def _rollback_moves(executed_moves: list[tuple[str, str]]) -> list[tuple[str, str, str]]:
    """
    Hoàn tác các thao tác rename theo thứ tự ngược và kiểm tra kết quả thực tế.
    Không bao giờ bỏ qua destination bị mất — mọi sai lệch đều được ghi vào danh sách lỗi rollback.
    """
    failures: list[tuple[str, str, str]] = []
    for src_path, dst_path in reversed(executed_moves):
        try:
            if not os.path.lexists(dst_path):
                failures.append((dst_path, src_path, "Đường dẫn hiện tại đã biến mất, không thể khôi phục tự động."))
                continue
            if os.path.lexists(src_path):
                failures.append((dst_path, src_path, "Đường dẫn gốc đã tồn tại, không thể ghi đè khi rollback."))
                continue
            os.rename(dst_path, src_path)
            if not os.path.lexists(src_path) or os.path.lexists(dst_path):
                failures.append((dst_path, src_path, "Trạng thái filesystem sau rollback không nhất quán."))
        except Exception as exc:
            failures.append((dst_path, src_path, str(exc)))
    return failures


def execute_rename_plan(
    folder_path: str,
    plan: list[tuple[str, str]],
) -> tuple[bool, list[tuple[str, str, str]], str]:
    """
    Thực thi kế hoạch đổi tên 2 pha với kiểm tra lại (revalidation), tên tạm không va chạm
    và rollback kể cả khi gặp `KeyboardInterrupt` (sẽ ném lại sau khi rollback xong).
    """
    folder_real = os.path.realpath(folder_path)
    source_keys = {os.path.normcase(os.path.basename(old_p)) for old_p, _ in plan}

    # Revalidate toàn bộ điều kiện trước khi mutate
    for old_path, new_path in plan:
        if not os.path.isfile(old_path) or not _is_strictly_inside(folder_real, old_path):
            return False, [], f"Tệp nguồn không hợp lệ hoặc nằm ngoài thư mục: {old_path}"
        if not _is_strictly_inside(folder_real, new_path):
            return False, [], f"Đường dẫn đích nằm ngoài thư mục mục tiêu: {new_path}"
        dest_key = os.path.normcase(os.path.basename(new_path))
        if os.path.lexists(new_path) and dest_key not in source_keys:
            return False, [], f"Đường dẫn đích vừa xuất hiện ngoài kế hoạch: {new_path}"

    reserved = {os.path.normcase(name) for name in os.listdir(folder_real)}
    stage1_pairs: list[tuple[str, str, str]] = []
    for idx, (old_path, new_path) in enumerate(plan):
        tmp_path = _make_unique_temp_path(folder_real, idx, reserved)
        stage1_pairs.append((old_path, tmp_path, new_path))

    executed_moves: list[tuple[str, str]] = []
    try:
        for old_path, tmp_path, _ in stage1_pairs:
            os.rename(old_path, tmp_path)
            executed_moves.append((old_path, tmp_path))

        for _, tmp_path, new_path in stage1_pairs:
            os.rename(tmp_path, new_path)
            executed_moves.append((tmp_path, new_path))
        return True, [], ""
    except KeyboardInterrupt:
        rb_failures = _rollback_moves(executed_moves)
        if not rb_failures:
            print("\n\033[93m↩️  Đã nhận Ctrl+C — rollback toàn bộ thao tác đổi tên về trạng thái ban đầu.\033[0m")
        else:
            print("\n\033[91m⚠️  Đã nhận Ctrl+C nhưng KHÔNG THỂ rollback hoàn toàn! Ánh xạ cần khôi phục:\033[0m")
            for cur_p, orig_p, reason in rb_failures:
                print(f"  {cur_p}  ==>  {orig_p}  ({reason})")
        raise
    except Exception as exc:
        rb_failures = _rollback_moves(executed_moves)
        return False, rb_failures, str(exc)


def rename_files_in_folder(
    folder_path: str,
    prefix: str = "",
    *,
    dry_run: bool = False,
    auto_yes: bool = False,
) -> int:
    if not os.path.isdir(folder_path):
        handle_cli_error(
            ModCLIError(
                title="Thư mục không tồn tại",
                reason=f"Đường dẫn `{folder_path}` không tồn tại hoặc không phải là thư mục.",
                suggestion="Kiểm tra lại tính chính xác của đường dẫn thư mục cần đổi tên.",
            )
        )

    folder_real = os.path.realpath(folder_path)
    files = sorted(
        f for f in os.listdir(folder_real)
        if os.path.isfile(os.path.join(folder_real, f))
        and _is_strictly_inside(folder_real, os.path.join(folder_real, f))
    )
    if not files:
        print(f">>> Không tìm thấy file hợp lệ nào trong: {folder_path}")
        return 0

    if prefix:
        print(f'>>> Dùng prefix được cung cấp: "{prefix}"')
    else:
        detected = detect_prefix(files)
        if not detected:
            prefix = os.path.basename(os.path.abspath(folder_path))
            print(f'>>> Không tìm thấy prefix, sử dụng tên folder làm prefix: "{prefix}"')
        else:
            prefix = detected
            print(f'>>> Tự động phát hiện prefix: "{prefix}"')

    prefix_err = validate_rename_prefix(prefix)
    if prefix_err:
        print(f"\033[91m❌ Prefix không hợp lệ: {prefix_err}\033[0m")
        return 1

    plan: list[tuple[str, str]] = []
    source_keys = {os.path.normcase(name) for name in files}
    existing_entries = {os.path.normcase(name) for name in os.listdir(folder_real)}
    seen_dest_keys: set[str] = set()

    for index, filename in enumerate(files, start=1):
        _, ext = os.path.splitext(filename)
        new_name = f"{prefix}-{index}{ext}"
        new_path = os.path.join(folder_real, new_name)
        if not _is_strictly_inside(folder_real, new_path):
            print(f"\033[91m❌ Đường dẫn đích '{new_name}' vượt khỏi thư mục mục tiêu. Dừng an toàn.\033[0m")
            return 1
        dest_key = os.path.normcase(new_name)
        if dest_key in seen_dest_keys:
            print(f"\033[91m❌ Xung đột tên đích trong kế hoạch đổi tên: '{new_name}'.\033[0m")
            return 1
        if dest_key in existing_entries and dest_key not in source_keys:
            print(f"\033[91m❌ Tên đích '{new_name}' trùng với đối tượng ngoài kế hoạch (ví dụ thư mục). Dừng an toàn.\033[0m")
            return 1
        seen_dest_keys.add(dest_key)
        plan.append((os.path.join(folder_real, filename), new_path))

    print(f"\n[PLAN] Sẽ đổi tên {len(plan)} file trong: {folder_path}")
    for old_path, new_path in plan:
        print(f"  {os.path.basename(old_path)} -> {os.path.basename(new_path)}")

    # --dry-run luôn ưu tiên cao hơn -y/--yes và tuyệt đối không sửa filesystem
    if dry_run:
        print(f"\n[DRY-RUN] Đã mô phỏng đổi tên {len(plan)} file (không có thay đổi nào trên ổ đĩa).")
        return 0

    if not auto_yes:
        try:
            ans = input(f"\nXác nhận đổi tên {len(plan)} file theo kế hoạch trên? [y/N]: ").strip().lower()
        except EOFError:
            print("\n[CANCELLED] Đã hủy (EOF) — không có file nào bị đổi tên.")
            return 0
        if ans not in ("y", "yes"):
            print("[CANCELLED] Đã hủy — không có file nào bị đổi tên.")
            return 0

    ok, rb_failures, err_msg = execute_rename_plan(folder_real, plan)
    if ok:
        print(f">>> Hoàn thành! Đã đổi tên {len(plan)} file.")
        return 0

    print(f"\n\033[91m❌ Lỗi khi đổi tên file: {err_msg}\033[0m")
    if not rb_failures:
        print("\033[93m↩️  Đã rollback toàn bộ các bước đổi tên về trạng thái ban đầu.\033[0m")
    else:
        print("\033[91m⚠️  KHÔNG THỂ rollback hoàn toàn! Vui lòng kiểm tra và khôi phục thủ công theo ánh xạ sau:\033[0m")
        for current_path, original_path, reason in rb_failures:
            print(f"  {current_path}  ==>  {original_path}  ({reason})")
    return 1


def main(argv: list[str] | None = None):
    raw_args = sys.argv[1:] if argv is None else list(argv)
    folder_path, prefix, dry_run, auto_yes = _parse_args(raw_args)
    if folder_path is None:
        handle_cli_error(
            ModCLIError(
                title="Thiếu đường dẫn thư mục cần đổi tên",
                reason="Lệnh `mod file rename` yêu cầu truyền ít nhất tham số `<folder_path>`.",
                suggestion='Ví dụ: `mod file rename "D:/D-Documents/Làm về TikTok" "tiktok" --dry-run`',
            )
        )
    rc = rename_files_in_folder(folder_path, prefix, dry_run=dry_run, auto_yes=auto_yes)
    sys.exit(rc)


if __name__ == "__main__":
    main()
