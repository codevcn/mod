import os
from pathlib import Path
import sys

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

_SRC_DIR = str(Path(__file__).resolve().parents[1])
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from utils.process_exec import run_system_command  # noqa: E402

def get_systeminfo_output():
    try:
        return run_system_command(["systeminfo"], encoding="utf-8")
    except Exception as e:
        print(f"\033[91m❌ Lỗi khi chạy systeminfo:\033[0m {e}")
        return ""

def get_cpu_output():
    try:
        return run_system_command(["wmic", "cpu", "get", "name"], encoding="utf-8")
    except Exception as e:
        print(f"\033[91m❌ Lỗi khi chạy wmic cpu get name:\033[0m {e}")
        return ""

def get_ipconfig_output():
    try:
        return run_system_command(["ipconfig"], encoding="utf-8")
    except Exception as e:
        print(f"\033[91m❌ Lỗi khi chạy ipconfig:\033[0m {e}")
        return ""

def main(argv: list[str] | None = None) -> None:
    _ = argv
    print(">>> Please wait... Gathering system information.")
    print("============================")
    print("  OPERATING SYSTEM")
    sysinfo = get_systeminfo_output()
    for line in sysinfo.splitlines():
        if line.startswith("OS Name") or line.startswith("OS Version") or line.startswith("System Manufacturer") or line.startswith("System Model"):
            print(line)
    print("============================")
    print("  BIOS")
    for line in sysinfo.splitlines():
        if "System Type" in line:
            print(line)
    print("============================")
    print("  MEMORY")
    for line in sysinfo.splitlines():
        if line.startswith("Total Physical Memory") or line.startswith("Available Physical Memory") or line.startswith("Virtual Memory: Max Size") or line.startswith("Virtual Memory: Available") or line.startswith("Virtual Memory: In Use"):
            print(line)
    print("============================")
    print("  CPU")
    cpu_output = get_cpu_output()
    for line in cpu_output.splitlines():
        if "Name" not in line and line.strip():
            print(line)
    print("============================")
    print("  NETWORK ADDRESS")
    ipconfig = get_ipconfig_output()
    for line in ipconfig.splitlines():
        if "IPv4" in line or "IPv6" in line:
            print(line)
    print("============================")


if __name__ == "__main__":
    main() 