#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
open_file.py - Mở tệp cục bộ bằng File Explorer (focus vào file) hoặc trình duyệt:
  mod open file <local_file_path> [--browser | -b]
"""

import os
import subprocess
import sys
import webbrowser
from pathlib import Path
from colorama import init, Fore, Style

# Cấu hình UTF-8 cho Windows Console
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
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

init(autoreset=True)


def parse_args(argv: list[str]) -> tuple[str | None, bool]:
    """Phân tích đường dẫn tệp cục bộ và cờ --browser / -b từ tham số."""
    open_in_browser = False
    positional: list[str] = []

    for arg in argv:
        if arg in ("-b", "--browser"):
            open_in_browser = True
        elif arg.startswith("-"):
            print(f"{Fore.RED}❌ Lỗi: Cờ không hợp lệ '{arg}'.{Style.RESET_ALL}")
            print("💡 Cú pháp: mod open file <local_file_path> [--browser | -b]")
            sys.exit(1)
        else:
            positional.append(arg)

    if not positional:
        return None, open_in_browser

    if len(positional) == 1:
        return positional[0], open_in_browser

    joined = " ".join(positional)
    if Path(joined).expanduser().exists():
        return joined, open_in_browser

    print(f"{Fore.RED}❌ Lỗi: Quá nhiều tham số vị trí không hợp lệ: {positional}{Style.RESET_ALL}")
    print("💡 Nếu đường dẫn có khoảng trắng, hãy bọc trong dấu ngoặc kép.")
    sys.exit(1)


def open_in_explorer_select(file_path: Path) -> None:
    """Mở Windows File Explorer và focus (chọn sẵn) vào tệp chỉ định."""
    win_path = os.path.normpath(str(file_path))
    print(f"{Fore.GREEN}>>> Đang mở trong File Explorer (focus vào tệp):{Style.RESET_ALL} {Fore.CYAN}{win_path}{Style.RESET_ALL}")
    try:
        # Truyền chuỗi nguyên khối để explorer.exe nhận đúng cú pháp /select,"<path>" có khoảng trắng
        subprocess.Popen(f'explorer.exe /select,"{win_path}"')
    except Exception as exc:
        print(f"{Fore.RED}❌ Lỗi khi mở File Explorer:{Style.RESET_ALL} {exc}")
        sys.exit(1)


def open_in_default_browser(file_path: Path) -> None:
    """Mở tệp cục bộ trong trình duyệt web mặc định."""
    file_uri = file_path.as_uri()
    print(f"{Fore.GREEN}>>> Đang mở tệp trong trình duyệt:{Style.RESET_ALL} {Fore.CYAN}{file_uri}{Style.RESET_ALL}")
    try:
        opened = webbrowser.open_new_tab(file_uri)
        if not opened:
            os.startfile(file_uri)
    except Exception as exc:
        print(f"{Fore.RED}❌ Lỗi khi mở tệp trong trình duyệt:{Style.RESET_ALL} {exc}")
        sys.exit(1)


def main() -> None:
    raw_path, open_in_browser = parse_args(sys.argv[1:])

    if not raw_path or not raw_path.strip():
        print(f"{Fore.RED}❌ Lỗi: Thiếu đường dẫn tệp cần mở.{Style.RESET_ALL}")
        print("💡 Cú pháp: mod open file <local_file_path> [--browser | -b]")
        print('   Ví dụ : mod open file "./docs/diagrams/system-architecture.html" --browser')
        print('           mod open file "D:/logs/report.txt"')
        sys.exit(1)

    resolved = Path(raw_path.strip()).expanduser().resolve()

    if not resolved.exists():
        print(f"{Fore.RED}❌ Lỗi: Không tìm thấy tệp tại đường dẫn:{Style.RESET_ALL} {resolved}")
        sys.exit(1)

    if not resolved.is_file():
        print(f"{Fore.RED}❌ Lỗi: Đường dẫn chỉ định là thư mục, không phải tệp:{Style.RESET_ALL} {resolved}")
        print(f'💡 Để mở thư mục trong File Explorer, dùng: mod open "{resolved}"')
        sys.exit(1)

    if open_in_browser:
        open_in_default_browser(resolved)
    else:
        open_in_explorer_select(resolved)

    sys.exit(0)


if __name__ == "__main__":
    main()
