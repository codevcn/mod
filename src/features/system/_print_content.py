import os
import sys
from pathlib import Path

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from configs.paths import CONTENTS_FOLDER
from utils.errors import ModCLIError, handle_cli_error

def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if len(args) < 1 or not args[0].strip():
        handle_cli_error(
            ModCLIError(
                title="Thiếu tên tệp nội dung",
                reason="Không có tên tệp nội dung nào được truyền vào `_print_content.py`.",
                suggestion="Truyền tên tệp hợp lệ trong `src/contents/` (ví dụ: `help.txt`).",
            )
        )

    content_filename = args[0].strip()
    help_file = f"{CONTENTS_FOLDER}/{content_filename}"

    try:
        with open(help_file, "r", encoding="utf-8") as f:
            print(f.read())
    except Exception as e:
        handle_cli_error(
            ModCLIError(
                title="Không thể đọc tệp nội dung",
                reason=f"Đọc tệp `{help_file}` thất bại.",
                suggestion="Kiểm tra lại sự tồn tại và quyền truy cập của tệp trong `src/contents/`.",
                details=str(e),
            )
        )


if __name__ == "__main__":
    main()
