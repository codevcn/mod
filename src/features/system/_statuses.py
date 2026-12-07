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

statuses_file = rf"{CONTENTS_FOLDER}/statuses.txt"

def main(argv: list[str] | None = None) -> None:
    _ = argv
    try:
        with open(statuses_file, "r", encoding="utf-8") as f:
            print(f.read())
    except Exception as e:
        handle_cli_error(
            ModCLIError(
                title="Không thể đọc tệp trạng thái",
                reason=f"Đọc tệp `{statuses_file}` thất bại.",
                suggestion="Kiểm tra lại tệp `src/contents/statuses.txt`.",
                details=str(e),
            )
        )


if __name__ == "__main__":
    main()
