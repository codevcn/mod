import ast
from pathlib import Path
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

SRC_ROOT = Path(__file__).resolve().parents[1] / "src"
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from features import delete_files, keep_files_with_ext, rename_files, update_cli
from features.monitor.schema import (
    MonitorEvent,
    build_monitor_event,
    decode_worker_payload,
    encode_worker_payload,
    filter_allowed_flags,
)
from utils import inprocess, interactive_cli, process_exec


CSC_EXE = Path(r"C:\WINDOWS\Microsoft.NET\Framework64\v4.0.30319\csc.exe")


def _compile_stub_exe(output_path: Path, version_text: str, exit_code: int = 0, sleep_ms: int = 0) -> None:
    """Biên dịch executable Windows siêu nhỏ bằng csc.exe để test updater giao dịch thật."""
    cs_file = output_path.with_suffix(".cs")
    escaped = version_text.replace("\\", "\\\\").replace('"', '\\"')
    sleep_stmt = f"System.Threading.Thread.Sleep({int(sleep_ms)}); " if sleep_ms > 0 else ""
    cs_file.write_text(
        f'using System;\n'
        f'class Program {{\n'
        f'    static int Main(string[] args) {{\n'
        f'        if (args.Length > 0 && args[0] == "--version") {{\n'
        f'            {sleep_stmt}Console.WriteLine("{escaped}");\n'
        f'            return {int(exit_code)};\n'
        f'        }}\n'
        f'        return 0;\n'
        f'    }}\n'
        f'}}\n',
        encoding="utf-8",
    )
    proc = subprocess.run(
        [str(CSC_EXE), "/nologo", "/target:exe", f"/out:{output_path}", str(cs_file)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    cs_file.unlink(missing_ok=True)
    if proc.returncode != 0 or not output_path.is_file():
        raise AssertionError(f"csc.exe failed: {proc.stdout}\n{proc.stderr}")


def _make_portable_dir(root: Path, version_text: str, exit_code: int = 0, sleep_ms: int = 0) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "_internal").mkdir(parents=True, exist_ok=True)
    (root / "_internal" / "marker.txt").write_text(version_text, encoding="utf-8")
    _compile_stub_exe(root / "mod.exe", version_text, exit_code=exit_code, sleep_ms=sleep_ms)
    return root


def _run_updater_script(script_text: str, work_dir: Path) -> subprocess.CompletedProcess:
    script_path = work_dir / "apply_portable_update.ps1"
    script_path.write_text(script_text, encoding="utf-8", newline="\n")
    ps_exe = shutil.which("powershell") or "powershell"
    return subprocess.run(
        [ps_exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_path)],
        cwd=str(work_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )


def _read_recovery_state(work_dir: Path) -> dict:
    return json.loads((work_dir / "recovery-state.json").read_text(encoding="utf-8-sig"))


@unittest.skipUnless(sys.platform.startswith("win") and CSC_EXE.is_file(), "Requires Windows + csc.exe")
class TestPortableUpdaterTransactional(unittest.TestCase):
    """A01 (C1-C4): Kiểm thử giao dịch updater PowerShell thật với fault-injection."""

    def test_success_swaps_verifies_and_preserves_user_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            target = _make_portable_dir(base / "ModCLI", "Mod CLI v1.0.0")
            staged = _make_portable_dir(base / "staged" / "ModCLI", "Mod CLI v2.0.0")
            work_dir = base / ".modcli-update-v2.0.0-test"
            work_dir.mkdir()
            user_data = base / "user-data"
            user_data.mkdir()
            user_env = user_data / ".env"
            user_env.write_text("KEEP_ME=1\n", encoding="utf-8")

            script = update_cli.build_portable_updater_script(
                staged_app_dir=staged,
                target_app_dir=target,
                work_dir=work_dir,
                expected_version="2.0.0",
                target_pid=0,
            )
            env = os.environ.copy()
            env["MOD_DATA_DIR"] = str(user_data)
            script_path = work_dir / "apply_portable_update.ps1"
            script_path.write_text(script, encoding="utf-8", newline="\n")
            ps_exe = shutil.which("powershell") or "powershell"
            proc = subprocess.run(
                [ps_exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_path)],
                cwd=str(work_dir),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )

            self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")
            state = _read_recovery_state(work_dir)
            self.assertEqual(state["phase"], "completed")
            self.assertEqual((target / "_internal" / "marker.txt").read_text(encoding="utf-8"), "Mod CLI v2.0.0")
            self.assertFalse((work_dir / "backup").exists())
            self.assertEqual(user_env.read_text(encoding="utf-8"), "KEEP_ME=1\n")

    def test_invalid_staging_aborts_before_mutating_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            target = _make_portable_dir(base / "ModCLI", "Mod CLI v1.0.0")
            staged = base / "staged_bad"
            staged.mkdir()
            work_dir = base / ".modcli-update-bad"
            work_dir.mkdir()

            script = update_cli.build_portable_updater_script(
                staged_app_dir=staged,
                target_app_dir=target,
                work_dir=work_dir,
                expected_version="2.0.0",
                target_pid=0,
            )
            proc = _run_updater_script(script, work_dir)
            self.assertEqual(proc.returncode, 3)
            self.assertEqual(_read_recovery_state(work_dir)["phase"], "aborted_invalid_staging")
            self.assertEqual((target / "_internal" / "marker.txt").read_text(encoding="utf-8"), "Mod CLI v1.0.0")

    def test_smoke_test_failure_rolls_back_to_previous_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            target = _make_portable_dir(base / "ModCLI", "Mod CLI v1.0.0")
            staged = _make_portable_dir(base / "staged" / "ModCLI", "Mod CLI v2.0.0", exit_code=1)
            work_dir = base / ".modcli-update-rb"
            work_dir.mkdir()

            script = update_cli.build_portable_updater_script(
                staged_app_dir=staged,
                target_app_dir=target,
                work_dir=work_dir,
                expected_version="2.0.0",
                target_pid=0,
            )
            proc = _run_updater_script(script, work_dir)
            self.assertNotEqual(proc.returncode, 0)
            state = _read_recovery_state(work_dir)
            self.assertEqual(state["phase"], "rolled_back")
            self.assertEqual((target / "_internal" / "marker.txt").read_text(encoding="utf-8"), "Mod CLI v1.0.0")
            self.assertTrue((work_dir / "failed" / "mod.exe").is_file())

    def test_wrong_version_output_rolls_back_to_previous_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            target = _make_portable_dir(base / "ModCLI", "Mod CLI v1.0.0")
            staged = _make_portable_dir(base / "staged" / "ModCLI", "Mod CLI v9.9.9", exit_code=0)
            work_dir = base / ".modcli-update-wrongver"
            work_dir.mkdir()

            script = update_cli.build_portable_updater_script(
                staged_app_dir=staged,
                target_app_dir=target,
                work_dir=work_dir,
                expected_version="2.0.0",
                target_pid=0,
            )
            proc = _run_updater_script(script, work_dir)
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(_read_recovery_state(work_dir)["phase"], "rolled_back")
            self.assertEqual((target / "_internal" / "marker.txt").read_text(encoding="utf-8"), "Mod CLI v1.0.0")

    def test_rollback_failure_preserves_backup_and_reports_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            target = _make_portable_dir(base / "ModCLI", "Mod CLI v1.0.0")
            staged = _make_portable_dir(base / "staged" / "ModCLI", "Mod CLI v2.0.0", exit_code=1)
            work_dir = base / ".modcli-update-rbfail"
            work_dir.mkdir()

            script = update_cli.build_portable_updater_script(
                staged_app_dir=staged,
                target_app_dir=target,
                work_dir=work_dir,
                expected_version="2.0.0",
                target_pid=0,
            )
            # Fault injection: làm lỗi bước move FailedDir -> buộc rollback thất bại và phải giữ backup
            injected = script.replace(
                "Move-DirTransactional -From $DstDir -To $FailedDir",
                "throw 'Injected rollback lock failure'",
            )
            self.assertNotEqual(injected, script)
            proc = _run_updater_script(injected, work_dir)
            self.assertNotEqual(proc.returncode, 0)
            state = _read_recovery_state(work_dir)
            self.assertEqual(state["phase"], "rollback_failed")
            self.assertIn("Preserve backup", state["detail"])
            self.assertEqual(
                (work_dir / "backup" / "_internal" / "marker.txt").read_text(encoding="utf-8"),
                "Mod CLI v1.0.0",
            )

    def test_prerelease_prefix_mismatch_rolls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            target = _make_portable_dir(base / "ModCLI", "Mod CLI v1.0.0")
            staged = _make_portable_dir(base / "staged" / "ModCLI", "Mod CLI v2.0.0-rc.1")
            work_dir = base / ".modcli-update-prefix"
            work_dir.mkdir()

            script = update_cli.build_portable_updater_script(
                staged_app_dir=staged,
                target_app_dir=target,
                work_dir=work_dir,
                expected_version="2.0.0",
                target_pid=0,
            )
            proc = _run_updater_script(script, work_dir)
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(_read_recovery_state(work_dir)["phase"], "rolled_back")
            self.assertEqual((target / "_internal" / "marker.txt").read_text(encoding="utf-8"), "Mod CLI v1.0.0")

    def test_smoke_timeout_rolls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            target = _make_portable_dir(base / "ModCLI", "Mod CLI v1.0.0")
            staged = _make_portable_dir(base / "staged" / "ModCLI", "Mod CLI v2.0.0", sleep_ms=5000)
            work_dir = base / ".modcli-update-timeout"
            work_dir.mkdir()

            script = update_cli.build_portable_updater_script(
                staged_app_dir=staged,
                target_app_dir=target,
                work_dir=work_dir,
                expected_version="2.0.0",
                target_pid=0,
                smoke_timeout_sec=1,
            )
            proc = _run_updater_script(script, work_dir)
            self.assertNotEqual(proc.returncode, 0)
            state = _read_recovery_state(work_dir)
            self.assertEqual(state["phase"], "rolled_back")
            self.assertIn("timed out", state["detail"].lower())
            self.assertEqual((target / "_internal" / "marker.txt").read_text(encoding="utf-8"), "Mod CLI v1.0.0")

    def test_user_data_inside_target_aborts_safely(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            target = _make_portable_dir(base / "ModCLI", "Mod CLI v1.0.0")
            nested_data = target / "data"
            nested_data.mkdir()
            (nested_data / ".env").write_text("KEEP=1\n", encoding="utf-8")
            staged = _make_portable_dir(base / "staged" / "ModCLI", "Mod CLI v2.0.0")
            work_dir = base / ".modcli-update-nested"
            work_dir.mkdir()

            script = update_cli.build_portable_updater_script(
                staged_app_dir=staged,
                target_app_dir=target,
                work_dir=work_dir,
                expected_version="2.0.0",
                target_pid=0,
                user_data_dir=nested_data,
            )
            proc = _run_updater_script(script, work_dir)
            self.assertEqual(proc.returncode, 7)
            self.assertEqual(_read_recovery_state(work_dir)["phase"], "aborted_user_data_inside_target")
            self.assertTrue((nested_data / ".env").is_file())

    def test_existing_recovery_backup_is_not_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            target = _make_portable_dir(base / "ModCLI", "Mod CLI v1.0.0")
            staged = _make_portable_dir(base / "staged" / "ModCLI", "Mod CLI v2.0.0")
            work_dir = base / ".modcli-update-existing"
            (work_dir / "backup").mkdir(parents=True)
            sentinel = work_dir / "backup" / "keep.txt"
            sentinel.write_text("old-recovery", encoding="utf-8")

            script = update_cli.build_portable_updater_script(
                staged_app_dir=staged,
                target_app_dir=target,
                work_dir=work_dir,
                expected_version="2.0.0",
                target_pid=0,
            )
            proc = _run_updater_script(script, work_dir)
            self.assertEqual(proc.returncode, 8)
            self.assertEqual(_read_recovery_state(work_dir)["phase"], "aborted_existing_recovery")
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "old-recovery")

    def test_concurrent_lock_blocks_second_updater(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            target = _make_portable_dir(base / "ModCLI", "Mod CLI v1.0.0")
            staged = _make_portable_dir(base / "staged" / "ModCLI", "Mod CLI v2.0.0")
            work_dir = base / ".modcli-update-lock"
            work_dir.mkdir()
            lock_file = base / ".modcli-update.lock"
            lock_file.write_text("busy", encoding="utf-8")

            script = update_cli.build_portable_updater_script(
                staged_app_dir=staged,
                target_app_dir=target,
                work_dir=work_dir,
                expected_version="2.0.0",
                target_pid=0,
            )
            proc = _run_updater_script(script, work_dir)
            self.assertEqual(proc.returncode, 5)
            self.assertEqual(_read_recovery_state(work_dir)["phase"], "aborted_concurrent_lock")
            self.assertTrue(lock_file.exists())

    def test_swap_step2_fault_injection_rolls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            target = _make_portable_dir(base / "ModCLI", "Mod CLI v1.0.0")
            staged = _make_portable_dir(base / "staged" / "ModCLI", "Mod CLI v2.0.0")
            work_dir = base / ".modcli-update-swap2"
            work_dir.mkdir()

            script = update_cli.build_portable_updater_script(
                staged_app_dir=staged,
                target_app_dir=target,
                work_dir=work_dir,
                expected_version="2.0.0",
                target_pid=0,
            )
            injected = script.replace(
                "Move-DirTransactional -From $SrcDir -To $DstDir",
                "throw 'Injected swap step 2 failure'",
            )
            self.assertNotEqual(injected, script)
            proc = _run_updater_script(injected, work_dir)
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(_read_recovery_state(work_dir)["phase"], "rolled_back")
            self.assertEqual((target / "_internal" / "marker.txt").read_text(encoding="utf-8"), "Mod CLI v1.0.0")

    def test_reconcile_interrupted_update_restores_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            work_dir = base / ".modcli-update-interrupted"
            work_dir.mkdir()
            target = base / "ModCLI"
            backup = _make_portable_dir(work_dir / "backup", "Mod CLI v1.0.0")
            (work_dir / "recovery-state.json").write_text(
                json.dumps(
                    {
                        "phase": "backup_moved",
                        "target_dir": str(target),
                        "backup_dir": str(backup),
                        "failed_dir": str(work_dir / "failed"),
                    }
                ),
                encoding="utf-8",
            )
            res = update_cli.reconcile_interrupted_update(work_dir)
            self.assertEqual(res["action"], "restored_backup")
            self.assertEqual((target / "_internal" / "marker.txt").read_text(encoding="utf-8"), "Mod CLI v1.0.0")
            self.assertEqual(_read_recovery_state(work_dir)["phase"], "rolled_back")


class TestNoShellTrueAndProcessExec(unittest.TestCase):
    """A02 (C5-C6): Xác minh không còn shell=True trong src/ và chạy an toàn metacharacters/Unicode."""

    def test_zero_shell_true_calls_in_src(self):
        offenders: list[str] = []
        for py_file in sorted(SRC_ROOT.rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    for kw in node.keywords:
                        if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                            offenders.append(f"{py_file.relative_to(REPO_ROOT)}:{node.lineno}")
        self.assertEqual(offenders, [], f"Found forbidden shell=True calls: {offenders}")

    @unittest.skipUnless(sys.platform.startswith("win"), "Windows cmd adapter test")
    def test_run_cmd_script_handles_spaces_unicode_and_metacharacters(self):
        with tempfile.TemporaryDirectory() as tmp:
            special_dir = Path(tmp) / "thư mục (kiểm thử) & tiếng Việt"
            special_dir.mkdir(parents=True, exist_ok=True)
            script_file = special_dir / "echo args.cmd"
            out_file = special_dir / "args-out.txt"
            canary_file = Path(tmp) / "INJECTED_CANARY.txt"
            script_file.write_text(
                '@echo off\r\n'
                f'> "{out_file}" echo "%~1"\r\n',
                encoding="utf-8",
            )

            evil_arg = f"safe & echo pwned > {canary_file} (test) | whoami"
            proc = process_exec.run_cmd_script(script_file, [evil_arg], cwd=special_dir)
            self.assertEqual(proc.returncode, 0)
            self.assertFalse(canary_file.exists(), "Shell metacharacter triggered command injection!")
            self.assertIn("safe & echo pwned", out_file.read_text(encoding="utf-8", errors="replace"))

            # Dấu ngoặc kép bên trong tham số phải bị chặn để tránh thoát khỏi ngoặc của cmd.exe
            with self.assertRaises(ValueError):
                process_exec.run_cmd_script(
                    script_file,
                    [f'safe" & echo pwned > "{canary_file}"'],
                    cwd=special_dir,
                )
            self.assertFalse(canary_file.exists())

    def test_run_cmd_script_rejects_control_characters(self):
        with tempfile.TemporaryDirectory() as tmp:
            script_file = Path(tmp) / "noop.cmd"
            script_file.write_text("@echo off\r\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                process_exec.run_cmd_script(script_file, ["hello\necho pwn"])
            with self.assertRaises(ValueError):
                process_exec.run_cmd_script(script_file, ["hello\x00world"])
            with self.assertRaises(ValueError):
                process_exec.run_cmd_script(script_file, ["%TEMP%"])
            with self.assertRaises(ValueError):
                process_exec.run_cmd_script(script_file, ["!VAR!"])
            with self.assertRaises(ValueError):
                process_exec.run_cmd_script(script_file, ['a"b'])

    @unittest.skipUnless(sys.platform.startswith("win"), "Windows trust boundary test")
    def test_trusted_cmd_and_system_exe_resolution(self):
        with patch.dict(os.environ, {"COMSPEC": r"C:\nonexistent\evil_cmd.exe"}):
            trusted = process_exec._get_trusted_cmd_exe()
            self.assertTrue(trusted.lower().endswith(r"\system32\cmd.exe"))
        sysinfo = process_exec.resolve_executable("systeminfo")
        self.assertIsNotNone(sysinfo)
        self.assertIn("\\system32\\", sysinfo.lower())


class TestSafeFileOperations(unittest.TestCase):
    """A03 (C7-C9): Dry-run, xác nhận, va chạm __tmp_0__ và rollback cho delete/keep/rename."""

    def test_delete_dry_run_precedes_yes_and_cancel_leaves_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            f1 = Path(tmp) / "a.tmp"
            f2 = Path(tmp) / "b.keep"
            f1.write_text("x", encoding="utf-8")
            f2.write_text("y", encoding="utf-8")

            rc = delete_files.delete_files_by_ext_list(tmp, ["tmp"], dry_run=True, auto_yes=True)
            self.assertEqual(rc, 0)
            self.assertTrue(f1.exists())

            with patch("builtins.input", return_value="n"):
                rc = delete_files.delete_files_by_ext_list(tmp, ["tmp"], dry_run=False, auto_yes=False)
            self.assertEqual(rc, 0)
            self.assertTrue(f1.exists())

            rc = delete_files.delete_files_by_ext_list(tmp, ["tmp"], dry_run=False, auto_yes=True)
            self.assertEqual(rc, 0)
            self.assertFalse(f1.exists())
            self.assertTrue(f2.exists())

    def test_keep_dry_run_precedes_yes_and_cancel_leaves_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            k1 = Path(tmp) / "keep.png"
            d1 = Path(tmp) / "drop.txt"
            k1.write_text("png", encoding="utf-8")
            d1.write_text("txt", encoding="utf-8")

            rc = keep_files_with_ext.keep_files_with_ext(tmp, "png", dry_run=True, auto_yes=True)
            self.assertEqual(rc, 0)
            self.assertTrue(d1.exists())

            with patch("builtins.input", return_value="no"):
                rc = keep_files_with_ext.keep_files_with_ext(tmp, "png", dry_run=False, auto_yes=False)
            self.assertEqual(rc, 0)
            self.assertTrue(d1.exists())

            rc = keep_files_with_ext.keep_files_with_ext(tmp, "png", dry_run=False, auto_yes=True)
            self.assertEqual(rc, 0)
            self.assertTrue(k1.exists())
            self.assertFalse(d1.exists())

    def test_rename_dry_run_yes_and_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "one.txt"
            b = Path(tmp) / "two.txt"
            a.write_text("1", encoding="utf-8")
            b.write_text("2", encoding="utf-8")

            rc = rename_files.rename_files_in_folder(tmp, "item", dry_run=True, auto_yes=True)
            self.assertEqual(rc, 0)
            self.assertTrue(a.exists() and b.exists())

            with patch("builtins.input", return_value=""):
                rc = rename_files.rename_files_in_folder(tmp, "item", dry_run=False, auto_yes=False)
            self.assertEqual(rc, 0)
            self.assertTrue(a.exists() and b.exists())

            rc = rename_files.rename_files_in_folder(tmp, "item", dry_run=False, auto_yes=True)
            self.assertEqual(rc, 0)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["item-1.txt", "item-2.txt"])

    def test_rename_survives_preexisting_tmp_0_collision(self):
        with tempfile.TemporaryDirectory() as tmp:
            collision = Path(tmp) / "__tmp_0__"
            f1 = Path(tmp) / "a.txt"
            f2 = Path(tmp) / "b.txt"
            collision.write_text("sentinel", encoding="utf-8")
            f1.write_text("1", encoding="utf-8")
            f2.write_text("2", encoding="utf-8")

            rc = rename_files.rename_files_in_folder(tmp, "doc", dry_run=False, auto_yes=True)
            self.assertEqual(rc, 0)
            # __tmp_0__ phải còn nguyên dữ liệu, không bị ghi đè hay mất
            contents = {p.name: p.read_text(encoding="utf-8") for p in Path(tmp).iterdir()}
            self.assertIn("sentinel", contents.values())
            self.assertIn("1", contents.values())
            self.assertIn("2", contents.values())

    def test_rename_blocks_collision_with_existing_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "doc-1.txt").mkdir()
            (Path(tmp) / "a.txt").write_text("1", encoding="utf-8")

            rc = rename_files.rename_files_in_folder(tmp, "doc", dry_run=False, auto_yes=True)
            self.assertEqual(rc, 1)
            self.assertTrue((Path(tmp) / "doc-1.txt").is_dir())
            self.assertTrue((Path(tmp) / "a.txt").is_file())

    def test_rename_rolls_back_on_midway_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            f1 = Path(tmp) / "a.txt"
            f2 = Path(tmp) / "b.txt"
            f1.write_text("alpha", encoding="utf-8")
            f2.write_text("beta", encoding="utf-8")

            real_rename = os.rename
            calls = {"n": 0}

            def flaky_rename(src, dst):
                calls["n"] += 1
                if calls["n"] == 3:
                    raise OSError("Simulated mid-way failure")
                return real_rename(src, dst)

            with patch("features.rename_files.os.rename", side_effect=flaky_rename):
                rc = rename_files.rename_files_in_folder(tmp, "item", dry_run=False, auto_yes=True)
            self.assertEqual(rc, 1)
            self.assertEqual(
                {p.name: p.read_text(encoding="utf-8") for p in Path(tmp).iterdir()},
                {"a.txt": "alpha", "b.txt": "beta"},
            )

    def test_rename_reports_recovery_mapping_when_rollback_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            f1 = Path(tmp) / "a.txt"
            f1.write_text("alpha", encoding="utf-8")
            real_rename = os.rename
            state = {"n": 0}

            def double_fail(src, dst):
                state["n"] += 1
                if state["n"] == 1:
                    return real_rename(src, dst)
                raise OSError("Simulated rollback failure")

            buf = io.StringIO()
            with patch("features.rename_files.os.rename", side_effect=double_fail), patch("sys.stdout", buf):
                rc = rename_files.rename_files_in_folder(tmp, "item", dry_run=False, auto_yes=True)
            self.assertEqual(rc, 1)
            out = buf.getvalue()
            self.assertIn("KHÔNG THỂ rollback hoàn toàn", out)
            self.assertIn("a.txt", out)

    def test_delete_and_keep_reject_traversal_and_glob_extensions(self):
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside.txt"
            outside.write_text("secret", encoding="utf-8")
            target = Path(tmp) / "sub"
            target.mkdir()
            (target / "a.txt").write_text("ok", encoding="utf-8")

            for bad_ext in ("../*.txt", "*.txt", "txt/../log", "a?b", ""):
                with self.assertRaises(SystemExit):
                    delete_files.delete_files_by_ext_list(str(target), [bad_ext], dry_run=False, auto_yes=True)
            for bad_ext in ("../txt", "txt*", "a/b"):
                with self.assertRaises(SystemExit):
                    keep_files_with_ext.keep_files_with_ext(str(target), bad_ext, dry_run=False, auto_yes=True)
            self.assertTrue(outside.exists())
            self.assertTrue((target / "a.txt").exists())

    def test_rename_rejects_traversal_and_reserved_names_but_allows_dash_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a.txt").write_text("1", encoding="utf-8")
            for bad_prefix in ("../escape", "sub/name", "CON", "NUL", "bad.", "bad "):
                rc = rename_files.rename_files_in_folder(tmp, bad_prefix, dry_run=False, auto_yes=True)
                self.assertEqual(rc, 1, f"Should reject prefix: {bad_prefix!r}")
            # Prefix bắt đầu bằng '-' vẫn hợp lệ qua parser (C19)
            folder, prefix, dry, yes = rename_files._parse_args([tmp, "-draft", "--dry-run"])
            self.assertEqual((folder, prefix, dry, yes), (tmp, "-draft", True, False))
            folder2, prefix2, _, _ = rename_files._parse_args([tmp, "--", "-draft"])
            self.assertEqual((folder2, prefix2), (tmp, "-draft"))

    def test_rename_rolls_back_and_reraises_keyboard_interrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            f1 = Path(tmp) / "a.txt"
            f2 = Path(tmp) / "b.txt"
            f1.write_text("alpha", encoding="utf-8")
            f2.write_text("beta", encoding="utf-8")
            real_rename = os.rename
            calls = {"n": 0}

            def interrupt_on_third(src, dst):
                calls["n"] += 1
                if calls["n"] == 3:
                    raise KeyboardInterrupt()
                return real_rename(src, dst)

            with patch("features.rename_files.os.rename", side_effect=interrupt_on_third):
                with self.assertRaises(KeyboardInterrupt):
                    rename_files.rename_files_in_folder(tmp, "item", dry_run=False, auto_yes=True)
            self.assertEqual(
                {p.name: p.read_text(encoding="utf-8") for p in Path(tmp).iterdir()},
                {"a.txt": "alpha", "b.txt": "beta"},
            )

    def test_confirmation_ctrl_c_propagates_while_eof_cancels(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a.tmp").write_text("x", encoding="utf-8")
            with patch("builtins.input", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    delete_files.delete_files_by_ext_list(tmp, ["tmp"], dry_run=False, auto_yes=False)
            with patch("builtins.input", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    keep_files_with_ext.keep_files_with_ext(tmp, "png", dry_run=False, auto_yes=False)
            with patch("builtins.input", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    rename_files.rename_files_in_folder(tmp, "item", dry_run=False, auto_yes=False)
            with patch("builtins.input", side_effect=EOFError):
                self.assertEqual(delete_files.delete_files_by_ext_list(tmp, ["tmp"], dry_run=False, auto_yes=False), 0)
            self.assertTrue((Path(tmp) / "a.tmp").exists())


class TestReplHistoryPrivacy(unittest.TestCase):
    """A04 (C10-C11): Persist-by-allowlist và lọc secrets từ .mod_history cũ."""

    def test_allowlist_accepts_safe_and_rejects_secrets_or_unknown(self):
        safe_cases = [
            "doctor",
            "git remote --open",
            "monitor report",
            "prompt ls",
            "skill list",
            "open ws",
            "update --check",
            "gdrive sync --help",
        ]
        for cmd in safe_cases:
            self.assertTrue(interactive_cli.is_safe_history_command(cmd), f"Expected safe: {cmd}")

        unsafe_cases = [
            "setup-config set GITHUB_GIST_TOKEN ghp_1234567890abcdef123456",
            "proxy test http://user:pass123@1.2.3.4:8080",
            "proxy test 1.2.3.4:8080:myuser:mypass",
            "prompt add -m my_secret_prompt",
            "notify send --topic private --message hello",
            "open C:\\Users\\private\\secret.txt",
            "some-unknown-command --token abc",
            "toast secret message here",
            "git commit -m 'fix: secret'",
            "doctor --verbose=fixture-private-value",
            "git remote --open=fixture-private-value",
            "proxy fixture-private-value --info",
            "proxy test --help",
        ]
        # proxy test --help IS safe (known action), check the bypasses above strictly:
        unsafe_cases.remove("proxy test --help")
        self.assertTrue(interactive_cli.is_safe_history_command("proxy test --help"))
        for cmd in unsafe_cases:
            self.assertFalse(interactive_cli.is_safe_history_command(cmd), f"Expected blocked: {cmd}")

    def test_load_and_append_history_filter_old_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            hist_path = Path(tmp) / ".mod_history"
            hist_path.write_text(
                "\n".join(
                    [
                        "doctor",
                        "setup-config set TOKEN ghp_abcdefghijklmnopqrstuvwxyz",
                        "proxy test http://alice:secret@proxy.local:8080",
                        "git remote --open",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            with patch.object(interactive_cli, "MOD_HISTORY_FILE_PATH", hist_path):
                loaded = interactive_cli.load_history()
                self.assertEqual(loaded, ["doctor", "git remote --open"])
                # File cũ đã được ghi đè nguyên tử loại bỏ dòng secrets, không tạo backup
                rewritten = hist_path.read_text(encoding="utf-8")
                self.assertNotIn("ghp_", rewritten)
                self.assertNotIn("secret", rewritten)
                self.assertEqual(list(Path(tmp).glob("*.bak*")), [])

                interactive_cli.append_history(loaded, "notify send --message 'top secret'")
                interactive_cli.append_history(loaded, "prompt ls")
                saved = hist_path.read_text(encoding="utf-8")
                self.assertNotIn("ghp_", saved)
                self.assertNotIn("secret", saved)
                self.assertIn("prompt ls", saved)


class TestMonitorFlagAllowlist(unittest.TestCase):
    """A05 (C12): Allowlist tên flag fail-closed trong Monitor."""

    def test_blocks_secret_like_flags_and_unknown_commands(self):
        ev1 = build_monitor_event(["git", "remote", "--open", "--ghp_secretToken123456", "--password", "hunter2"])
        self.assertEqual(ev1.cmd_type, "git")
        self.assertEqual(ev1.action, "remote")
        self.assertEqual(ev1.flags, ("--open",))

        ev2 = build_monitor_event(["unknowncmd", "--foo", "--bar", "--help"])
        self.assertEqual(ev2.cmd_type, "<unknown_type>")
        self.assertEqual(ev2.flags, ("--help",))

        # Kiểm tra từ điển đầu vào trực tiếp ở lớp giải mã worker (MonitorEvent.from_dict)
        evil_payload = ev1.to_dict()
        evil_payload["flags"] = ["--open", "--sk-secret999", "--custom-leak", "--password"]
        decoded = MonitorEvent.from_dict(evil_payload)
        self.assertEqual(decoded.flags, ("--open",))

        encoded = encode_worker_payload("dummy.db", decoded)
        _, roundtrip = decode_worker_payload(encoded)
        self.assertEqual(roundtrip.flags, ("--open",))

        # Action placeholder fail-closed (ngoại trừ toast <message> giữ --audio hợp lệ)
        self.assertEqual(filter_allowed_flags("open", "<alias>", ["-c", "--help"]), ("--help",))
        self.assertEqual(filter_allowed_flags("toast", "<message>", ["--audio", "--evil"]), ("--audio",))

        # Per-(cmd_type, action) allowlist và nhận diện flag có nhận giá trị
        ev_cross = build_monitor_event(["git", "remote", "--open", "--message", "secret"])
        self.assertEqual(ev_cross.flags, ("--open",))
        ev_val_shaped = build_monitor_event(["git", "commit", "-m", "--open", "-y"])
        self.assertEqual(ev_val_shaped.flags, ("-m", "-y"))
        # Craft unknown type/action trong from_dict phải fail-closed
        crafted = MonitorEvent.from_dict(
            {
                "cmd_type": "totally_custom_secret",
                "action": "leak_action",
                "flags": ["--open", "--help"],
            }
        )
        self.assertEqual(crafted.cmd_type, "<unknown_type>")
        self.assertIsNone(crafted.action)
        self.assertEqual(crafted.flags, ("--help",))


class TestSecurityDocs(unittest.TestCase):
    """A06 (C13): docs/SECURITY.md mô tả đúng .env, SHA-256 và Authenticode."""

    def test_security_doc_covers_required_disclosures(self):
        sec_path = REPO_ROOT / "docs" / "SECURITY.md"
        self.assertTrue(sec_path.is_file())
        content = sec_path.read_text(encoding="utf-8")
        self.assertIn(".env", content)
        self.assertIn("icacls", content)
        self.assertIn("SHA-256", content)
        self.assertIn("Authenticode", content)
        self.assertIn("chưa được ký chữ ký số", content)


class TestRuntimePathBindingRefresh(unittest.TestCase):
    """A08 (C15): Refresh đúng config binding, không ghi đè biến unrelated trùng tên."""

    def test_refresh_updates_bound_value_without_clobbering_unrelated_constant(self):
        import configs.paths as paths_mod
        import types

        original_val = paths_mod.MOD_HISTORY_FILE_PATH
        consumer_mod = types.ModuleType("features._test_bound_consumer")
        consumer_mod.MOD_HISTORY_FILE_PATH = original_val
        unrelated_diff_mod = types.ModuleType("features._test_unrelated_diff")
        unrelated_diff_mod.MOD_HISTORY_FILE_PATH = "UNRELATED_SENTINEL"
        # Quan trọng: module unrelated trùng tên VÀ trùng đúng giá trị cũ -> vẫn KHÔNG được ghi đè!
        unrelated_same_val_mod = types.ModuleType("features._test_unrelated_same_val")
        unrelated_same_val_mod.MOD_HISTORY_FILE_PATH = original_val

        sys.modules[consumer_mod.__name__] = consumer_mod
        sys.modules[unrelated_diff_mod.__name__] = unrelated_diff_mod
        sys.modules[unrelated_same_val_mod.__name__] = unrelated_same_val_mod
        inprocess.register_runtime_path_binding(consumer_mod.__name__, "MOD_HISTORY_FILE_PATH", "MOD_HISTORY_FILE_PATH")
        old_data_dir = os.environ.get("MOD_DATA_DIR")
        try:
            with tempfile.TemporaryDirectory() as tmp:
                os.environ["MOD_DATA_DIR"] = tmp
                inprocess.refresh_runtime_path_bindings()
                expected = Path(tmp) / ".mod_history"
                self.assertEqual(Path(consumer_mod.MOD_HISTORY_FILE_PATH).resolve(), expected.resolve())
                self.assertEqual(unrelated_diff_mod.MOD_HISTORY_FILE_PATH, "UNRELATED_SENTINEL")
                self.assertEqual(unrelated_same_val_mod.MOD_HISTORY_FILE_PATH, original_val)
        finally:
            inprocess.unregister_runtime_path_binding(consumer_mod.__name__, "MOD_HISTORY_FILE_PATH", "MOD_HISTORY_FILE_PATH")
            if old_data_dir is None:
                os.environ.pop("MOD_DATA_DIR", None)
            else:
                os.environ["MOD_DATA_DIR"] = old_data_dir
            inprocess.refresh_runtime_path_bindings()
            sys.modules.pop(consumer_mod.__name__, None)
            sys.modules.pop(unrelated_diff_mod.__name__, None)
            sys.modules.pop(unrelated_same_val_mod.__name__, None)


class TestKeyboardInterruptContract(unittest.TestCase):
    """A09 (C16): CLI trả exit code 130, monitor ghi 130/cancelled, REPL không thoát."""

    def test_cli_keyboard_interrupt_exits_130_and_logs_cancelled_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            mon_dir = data_dir / "monitor"
            mon_dir.mkdir(parents=True, exist_ok=True)
            db_path = mon_dir / "mod_monitor.db"
            (data_dir / "monitor-config.json").write_text(
                json.dumps({"enabled": True, "db_path": str(db_path)}),
                encoding="utf-8",
            )
            helper = Path(tmp) / "run_interrupt.py"
            helper.write_text(
                "import runpy, sys\n"
                f"sys.path.insert(0, {str(SRC_ROOT)!r})\n"
                "from pathlib import Path\n"
                "import features.monitor.writer as _w\n"
                "from features.monitor.store import init_monitor_db, record_event\n"
                f"_DB = Path({str(db_path)!r})\n"
                "init_monitor_db(_DB)\n"
                "def _sync_enqueue(ev):\n"
                "    return record_event(_DB, ev)\n"
                "_w.enqueue_event_nonblocking = _sync_enqueue\n"
                "import utils.interactive_cli as _ic\n"
                "import features.doctor\n"
                "def _boom(*a, **kw):\n"
                "    raise KeyboardInterrupt()\n"
                "features.doctor.main = _boom\n"
                f"sys.argv = [{str(SRC_ROOT / 'main.py')!r}, 'doctor']\n"
                f"runpy.run_path({str(SRC_ROOT / 'main.py')!r}, run_name='__main__')\n",
                encoding="utf-8",
            )
            env = os.environ.copy()
            env["MOD_DATA_DIR"] = str(data_dir)
            proc = subprocess.run(
                [sys.executable, str(helper)],
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(proc.returncode, 130, f"stdout={proc.stdout}\nstderr={proc.stderr}")
            self.assertTrue(db_path.is_file(), "Monitor DB should have been created")
            conn = sqlite3.connect(db_path)
            try:
                row = conn.execute(
                    "SELECT cmd_type, exit_code, status FROM command_events ORDER BY id DESC LIMIT 1"
                ).fetchone()
            finally:
                conn.close()
            self.assertEqual(row, ("doctor", 130, "cancelled"))

    def test_repl_survives_keyboard_interrupt_and_records_cancelled(self):
        recorded = []
        inputs = iter(["doctor", "q"])

        def fake_read(_prompt, _hist):
            return next(inputs)

        def fake_dispatch(_args, _info):
            raise KeyboardInterrupt()

        def fake_monitor(args, info_flag, dur_ms, exit_code, status):
            recorded.append((args, exit_code, status))

        with patch.object(interactive_cli, "autocomplete_input", side_effect=fake_read), patch.object(
            interactive_cli, "print_types_overview"
        ), patch.object(interactive_cli, "load_history", return_value=[]):
            interactive_cli.run_interactive_session(
                fake_dispatch,
                lambda: None,
                lambda: None,
                monitor_callback=fake_monitor,
            )

        self.assertEqual(len(recorded), 1)
        self.assertEqual(recorded[0][1:], (130, "cancelled"))


class TestWindowsCIWorkflow(unittest.TestCase):
    """A10 (C17): Kiểm tra cú pháp và nội dung bắt buộc của ci-windows.yml."""

    def test_ci_workflow_yaml_and_steps(self):
        wf_path = REPO_ROOT / ".github" / "workflows" / "ci-windows.yml"
        self.assertTrue(wf_path.is_file())
        data = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
        self.assertEqual(data.get("permissions"), {"contents": "read"})
        job = data["jobs"]["verify-windows"]
        self.assertEqual(job["runs-on"], "windows-latest")
        joined_runs = "\n".join(str(step.get("run", "")) for step in job["steps"])
        for needle in (
            "compileall",
            "unittest discover -s tests -v",
            "MOD_DATA_DIR",
            "MOD_PACKAGED_MODE",
            "doctor",
            "build_onedir.ps1",
            "mod.exe",
        ):
            self.assertIn(needle, joined_runs)


if __name__ == "__main__":
    unittest.main()
