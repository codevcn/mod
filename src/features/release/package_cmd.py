"""
package_cmd.py - Quy trình đóng gói Production tự động cho Mod CLI [Dev Mode]:
  mod package [--skip-tests] [--portable-only] [-y|--yes]
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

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

from features.release.release_common import (  # noqa: E402
    CYAN_BOLD,
    GRAY,
    GREEN,
    GREEN_BOLD,
    RED,
    RED_BOLD,
    RESET,
    WHITE,
    YELLOW,
    audit_spec_and_dependencies,
    check_pyinstaller,
    compute_sha256,
    ensure_dev_mode,
    get_repo_root,
    locate_iscc,
    prompt_confirm,
    read_current_version,
    verify_release_artifacts,
)
from utils.errors import ModCLIError, handle_cli_error  # noqa: E402


def build_package_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mod package",
        description="Đóng gói Mod CLI cho Production (Quality Gates + PyInstaller --onedir + Inno Setup + Smoke Test).",
    )
    parser.add_argument(
        "--skip-tests",
        action="store_true",
        help="Bỏ qua bước kiểm tra compileall, unittest và doctor trước khi đóng gói.",
    )
    parser.add_argument(
        "--portable-only",
        action="store_true",
        help="Chỉ build PyInstaller --onedir và nén ModCLI-Portable-v<ver>-win64.zip (không biên dịch Inno Setup).",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Tự động xác nhận, không hỏi lại [y/N].",
    )
    return parser


def _run_stream(cmd: list[str], cwd: Path, label: str, env: dict[str, str] | None = None) -> int:
    print(f"\n{CYAN_BOLD}▸ {label}{RESET}")
    print(f"{GRAY}  $ {' '.join(cmd)}{RESET}")
    proc = subprocess.run(cmd, cwd=str(cwd), env=env)
    if proc.returncode != 0:
        print(f"{RED_BOLD}❌ Thất bại ở bước: {label} (exit code {proc.returncode}).{RESET}")
    else:
        print(f"{GREEN}✔ Hoàn tất: {label}{RESET}")
    return proc.returncode


def _build_portable_zip_and_checksums(repo_root: Path, version: str) -> None:
    app_dist = repo_root / "dist" / "ModCLI"
    installer_dir = repo_root / "dist" / "installer"
    installer_dir.mkdir(parents=True, exist_ok=True)
    zip_path = installer_dir / f"ModCLI-Portable-v{version}-win64.zip"
    if zip_path.exists():
        zip_path.unlink()

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for file_path in sorted(app_dist.rglob("*")):
            if file_path.is_file():
                arcname = Path("ModCLI") / file_path.relative_to(app_dist)
                zf.write(file_path, arcname.as_posix())

    sha = compute_sha256(zip_path)
    checksum_file = installer_dir / "SHA256SUMS.txt"
    checksum_file.write_text(f"{sha}  {zip_path.name}\n", encoding="utf-8", newline="\n")


def run_frozen_smoke_test(repo_root: Path, expected_version: str) -> bool:
    """Kiểm thử thực tế trên `dist/ModCLI/mod.exe` trong thư mục MOD_DATA_DIR cô lập tạm thời."""
    exe_path = repo_root / "dist" / "ModCLI" / "mod.exe"
    if not exe_path.is_file():
        print(f"{RED_BOLD}❌ Smoke test thất bại: Không tìm thấy `{exe_path}`.{RESET}")
        return False

    print(f"\n{CYAN_BOLD}▸ Smoke Test trên bản frozen (`dist\\ModCLI\\mod.exe`){RESET}")
    with tempfile.TemporaryDirectory(prefix="modcli_smoke_") as tmp_data:
        clean_env = {k: v for k, v in os.environ.items() if k != "MOD_PACKAGED_MODE"}
        clean_env["MOD_DATA_DIR"] = tmp_data
        clean_env["PYTHONIOENCODING"] = "utf-8"

        checks: list[tuple[list[str], bool, str | None]] = [
            (["--version"], True, f"v{expected_version}"),
            (["doctor"], True, None),
            (["package"], False, None),
            (["git", "stash"], False, None),
        ]

        for args, expect_zero, expected_substr in checks:
            proc = subprocess.run(
                [str(exe_path), *args],
                cwd=tmp_data,
                env=clean_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=45,
            )
            passed = (proc.returncode == 0) if expect_zero else (proc.returncode != 0)
            if passed and expected_substr:
                passed = expected_substr in proc.stdout

            cmd_label = f"mod.exe {' '.join(args)}"
            if passed:
                note = f"exit={proc.returncode}"
                print(f"  {GREEN}[OK]{RESET}   {cmd_label:<28} {GRAY}({note}){RESET}")
            else:
                print(
                    f"  {RED_BOLD}[FAIL]{RESET} {cmd_label:<28} "
                    f"(exit={proc.returncode}, expect_zero={expect_zero})"
                )
                if proc.stdout.strip():
                    print(f"{GRAY}{proc.stdout.strip()}{RESET}")
                if proc.stderr.strip():
                    print(f"{RED}{proc.stderr.strip()}{RESET}")
                return False

    print(f"{GREEN}✔ Smoke test bản frozen đạt 4/4 kiểm tra.{RESET}")
    return True


def run_package(
    *,
    skip_tests: bool = False,
    portable_only: bool = False,
    confirm: bool = True,
    auto_yes: bool = False,
    repo_root: Path | None = None,
) -> int:
    """Chạy toàn bộ quy trình đóng gói Production cho Mod CLI."""
    ensure_dev_mode("package")
    root = get_repo_root(repo_root)
    version = read_current_version(root)

    # 1. Preflight checks
    pyinstaller_ok, pyinstaller_info = check_pyinstaller(sys.executable)
    if not pyinstaller_ok:
        print(
            f"{RED_BOLD}❌ Thiếu PyInstaller trong môi trường Python hiện tại ({sys.executable}).{RESET}\n"
            f"   Chi tiết: {pyinstaller_info}\n"
            f"{YELLOW}💡 Cài đặt bằng: pip install pyinstaller{RESET}"
        )
        return 1

    iscc_path: Path | None = None
    if not portable_only:
        iscc_path = locate_iscc()
        if iscc_path is None:
            print(
                f"{RED_BOLD}❌ Không tìm thấy Inno Setup 6 (`ISCC.exe`).{RESET}\n"
                f"{YELLOW}💡 Hãy cài Inno Setup 6 hoặc dùng cờ `--portable-only` nếu chỉ cần đóng gói `.zip`.{RESET}"
            )
            return 1

    audit = audit_spec_and_dependencies(root)
    if audit["syntax_errors"]:
        print(f"{RED_BOLD}❌ Phát hiện lỗi cú pháp trong mã nguồn:{RESET}")
        for err in audit["syntax_errors"]:
            print(f"  - {err}")
        return 1
    if audit["excluded_conflicts"]:
        conflicts = ", ".join(audit["excluded_conflicts"])
        print(
            f"{RED_BOLD}❌ Xung đột PyInstaller spec (`packaging/modcli.spec`):{RESET}\n"
            f"   Các module sau được import trong `src/` nhưng lại nằm trong `excludes`: {conflicts}\n"
            f"{YELLOW}💡 Hãy gỡ các module trên khỏi `excludes` trong `packaging/modcli.spec` rồi thử lại.{RESET}"
        )
        return 1
    if audit["missing_requirements"]:
        print(
            f"{YELLOW}⚠️  Cảnh báo: Các module bên thứ ba sau được import bắt buộc nhưng chưa có trong `requirements.txt`: "
            f"{', '.join(audit['missing_requirements'])}{RESET}"
        )

    # 2. Xác nhận 1 lần (khi gọi trực tiếp `mod package`)
    if confirm:
        mode_label = "Portable Only (--onedir + .zip)" if portable_only else "Full Production (Installer .exe + Portable .zip + SHA256SUMS)"
        tests_label = "Bỏ qua (--skip-tests)" if skip_tests else "Bật (compileall + unittest + doctor)"
        summary_lines = [
            f"Phiên bản mục tiêu : {WHITE}v{version}{RESET}",
            f"Chế độ đóng gói    : {WHITE}{mode_label}{RESET}",
            f"Quality Gates      : {WHITE}{tests_label}{RESET}",
            f"PyInstaller        : {WHITE}{pyinstaller_info}{RESET}",
            f"Inno Setup (ISCC)  : {WHITE}{iscc_path if iscc_path else 'Bỏ qua (--portable-only)'}{RESET}",
            f"Đầu ra dự kiến     : {WHITE}dist\\ModCLI & dist\\installer{RESET}",
        ]
        if not prompt_confirm("📦 KẾ HOẠCH ĐÓNG GÓI PRODUCTION (MOD PACKAGE)", summary_lines, auto_yes=auto_yes):
            print(f"{YELLOW}Đã hủy quy trình đóng gói.{RESET}")
            return 0

    # 3. Quality Gates
    if not skip_tests:
        if _run_stream([sys.executable, "-m", "compileall", "-q", "src", "tests"], root, "Quality Gate 1/3: Kiểm tra biên dịch bytecode (compileall)") != 0:
            return 1
        if _run_stream([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], root, "Quality Gate 2/3: Chạy toàn bộ unit tests") != 0:
            return 1
        if _run_stream([sys.executable, "src/main.py", "doctor"], root, "Quality Gate 3/3: Kiểm tra sức khỏe hệ thống (mod doctor)") != 0:
            return 1

    # 4. Đảm bảo biểu tượng modcli.ico tồn tại
    ico_path = root / "packaging" / "assets" / "modcli.ico"
    if not ico_path.is_file():
        if _run_stream([sys.executable, "packaging/generate_icon.py"], root, "Sinh biểu tượng packaging/assets/modcli.ico") != 0:
            return 1

    # 5. Build PyInstaller + Installer/Portable
    ps_exe = shutil.which("powershell") or "powershell"
    if portable_only:
        rc = _run_stream(
            [
                ps_exe,
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(root / "packaging" / "build_onedir.ps1"),
                "-PythonExe",
                sys.executable,
            ],
            root,
            "Build PyInstaller --onedir (dist\\ModCLI)",
        )
        if rc != 0:
            return rc
        print(f"\n{CYAN_BOLD}▸ Đóng gói bản Portable .zip & SHA256SUMS.txt{RESET}")
        _build_portable_zip_and_checksums(root, version)
        print(f"{GREEN}✔ Đã tạo bản Portable tại `dist/installer/ModCLI-Portable-v{version}-win64.zip`.{RESET}")
    else:
        assert iscc_path is not None
        rc = _run_stream(
            [
                ps_exe,
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(root / "packaging" / "build_installer.ps1"),
                "-PythonExe",
                sys.executable,
                "-IsccExe",
                str(iscc_path),
            ],
            root,
            f"Build trọn gói Inno Setup + Portable + Checksums (v{version})",
        )
        if rc != 0:
            return rc

    # 6. Isolated Frozen Smoke Test
    if not run_frozen_smoke_test(root, version):
        return 1

    # 7. Tổng kết sản phẩm
    installer_dir = root / "dist" / "installer"
    portable_zip = installer_dir / f"ModCLI-Portable-v{version}-win64.zip"
    if not portable_only:
        verify = verify_release_artifacts(root, version)
        if not verify["ok"]:
            print(f"{RED_BOLD}❌ Kiểm tra sản phẩm sau build phát hiện vấn đề:{RESET}")
            for m in verify["missing"]:
                print(f"  - Thiếu: {m}")
            for mm in verify["mismatched"]:
                print(f"  - Lỗi checksum: {mm}")
            return 1

    print(f"\n{GREEN_BOLD}✅ ĐÓNG GÓI PRODUCTION HOÀN TẤT (v{version})!{RESET}")
    if not portable_only:
        setup_exe = installer_dir / f"ModCLI-Setup-v{version}.exe"
        setup_mb = setup_exe.stat().st_size / (1024 * 1024)
        print(f"  {GREEN_BOLD}• Installer :{RESET} {setup_exe} ({setup_mb:.2f} MB)")
    zip_mb = portable_zip.stat().st_size / (1024 * 1024)
    print(f"  {GREEN_BOLD}• Portable  :{RESET} {portable_zip} ({zip_mb:.2f} MB)")
    print(f"  {GREEN_BOLD}• Checksums :{RESET} {installer_dir / 'SHA256SUMS.txt'}")
    print(f"  {GREEN_BOLD}• App --onedir:{RESET} {root / 'dist' / 'ModCLI'}")
    print()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_package_parser()
    args = parser.parse_args(argv)
    try:
        return run_package(
            skip_tests=args.skip_tests,
            portable_only=args.portable_only,
            confirm=True,
            auto_yes=args.yes,
        )
    except ModCLIError as exc:
        handle_cli_error(exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
