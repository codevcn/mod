"""CLI Handler cho nhóm lệnh `mod dev`."""

import os
import sys
from pathlib import Path

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SRC_DIR = Path(__file__).resolve().parents[2]
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from features.dev.android_control import run_aroid_control, run_scrcpy_exit
from features.dev.android_power import run_aroid_keep, run_aroid_shut
from utils.errors import InvalidActionError, MissingActionError, ModCLIError, handle_cli_error

VALID_DEV_ACTIONS = ["aroid-control", "aroid-keep", "aroid-shut", "scrcpy-exit"]
DEV_ACTION_ALIASES = {
    "aroid-ctrl": "aroid-control",
    "aroid-scrcpy": "aroid-control",
    "scrcpy-quit": "scrcpy-exit",
}


def main() -> None:
    if len(sys.argv) < 2 or not sys.argv[1].strip():
        handle_cli_error(MissingActionError("dev", VALID_DEV_ACTIONS))

    raw_action = sys.argv[1].strip()
    action = DEV_ACTION_ALIASES.get(raw_action.lower(), raw_action)
    remaining_args = sys.argv[2:]

    try:
        if action == "aroid-keep":
            code = run_aroid_keep(remaining_args)
        elif action == "aroid-shut":
            code = run_aroid_shut(remaining_args)
        elif action == "aroid-control":
            code = run_aroid_control(remaining_args)
        elif action == "scrcpy-exit":
            code = run_scrcpy_exit(remaining_args)
        else:
            raise InvalidActionError("dev", raw_action, VALID_DEV_ACTIONS)
        sys.exit(code)
    except KeyboardInterrupt:
        print("\n\033[93m⚠️  Đã hủy thao tác `mod dev` bởi người dùng.\033[0m")
        sys.exit(1)
    except ModCLIError as exc:
        handle_cli_error(exc)
    except Exception as exc:
        handle_cli_error(exc)


if __name__ == "__main__":
    main()
