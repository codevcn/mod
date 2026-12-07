"""Helper điều phối In-Process cho Mod CLI (thay thế subprocess python/py)."""

from __future__ import annotations

import importlib
import sys
from typing import Callable


def refresh_runtime_path_bindings() -> None:
    """Nạp lại `configs.paths` và cập nhật các tham chiếu trong modules đã import."""
    import configs.paths as paths_mod

    importlib.reload(paths_mod)

    # Cập nhật lại các biến UPPERCASE được `from configs.paths import ...` ở các module đã nạp
    exported = {
        k: v for k, v in paths_mod.__dict__.items() if k.isupper()
    }
    for mod_name, mod in list(sys.modules.items()):
        if not mod or not hasattr(mod, "__dict__"):
            continue
        if not (
            mod_name == "__main__"
            or mod_name == "main"
            or mod_name.startswith(("features.", "utils.", "configs."))
        ):
            continue
        for k, v in exported.items():
            if k in mod.__dict__:
                mod.__dict__[k] = v


def run_inprocess(
    runner: Callable[[], object],
    prog_name: str,
    args: list[str] | None = None,
    *,
    refresh_paths_after: bool = False,
) -> int:
    """
    Thực thi hàm entrypoint của feature ngay trong tiến trình hiện tại:
    - Tạm thời gán `sys.argv = [prog_name, *args]` để `sys.argv` / `argparse` hoạt động chuẩn.
    - Bắt `SystemExit` trả về mã thoát nguyên thay vì chấm dứt phiên REPL.
    """
    old_argv = sys.argv[:]
    sys.argv = [prog_name, *(args or [])]
    try:
        result = runner()
        if isinstance(result, int):
            return result
        return 0
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        if isinstance(code, int):
            return code
        if str(code).strip():
            print(code, file=sys.stderr)
        return 1
    finally:
        sys.argv = old_argv
        if refresh_paths_after:
            try:
                refresh_runtime_path_bindings()
            except Exception:
                pass
