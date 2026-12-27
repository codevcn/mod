"""Unit tests cho `mod gdrive backup-data` và sửa lỗi substring trong `check_remote_exists`."""

from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from features.sync_to_gdrive import backup_data, sync_to_gdrive


def _fake_completed(stdout: str = "", stderr: str = "", returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=["rclone"], returncode=returncode, stdout=stdout, stderr=stderr)


class _FakePopen:
    def __init__(self, lines: list[str], returncode: int = 0, *, raise_on_iter: BaseException | None = None) -> None:
        self._lines = lines
        self._returncode = returncode
        self._raise_on_iter = raise_on_iter
        self.terminated = False
        self.killed = False
        self.stderr = self._iter_lines()
        self._polled = False

    def _iter_lines(self):
        class _Stream:
            def __init__(_self, outer: _FakePopen) -> None:
                _self._outer = outer
                _self.closed = False

            def __iter__(_self):
                for line in _self._outer._lines:
                    yield line
                if _self._outer._raise_on_iter is not None:
                    raise _self._outer._raise_on_iter

            def close(_self):
                _self.closed = True

        return _Stream(self)

    def poll(self):
        if self.terminated or self.killed:
            return self._returncode
        return None if not self._polled else self._returncode

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        self._polled = True
        return self._returncode


class TestGDriveCheckRemoteExists(unittest.TestCase):
    def test_exact_match_prevents_substring_false_positive(self):
        fake_stdout = "my_drive:\nbackup_drive:\n"
        with (
            patch.object(sync_to_gdrive, "resolve_executable", return_value="rclone.exe"),
            patch.object(sync_to_gdrive.subprocess, "run", return_value=_fake_completed(stdout=fake_stdout)),
        ):
            self.assertFalse(sync_to_gdrive.check_remote_exists("drive:"))
            self.assertFalse(sync_to_gdrive.check_remote_exists("drive"))
            self.assertTrue(sync_to_gdrive.check_remote_exists("my_drive:"))
            self.assertTrue(sync_to_gdrive.check_remote_exists("my_drive"))
            self.assertTrue(sync_to_gdrive.check_remote_exists("backup_drive:"))

    def test_empty_remote_name_returns_false(self):
        self.assertFalse(sync_to_gdrive.check_remote_exists(""))

    def test_invalid_and_missing_action_raise_standard_cli_errors(self):
        from utils.errors import InvalidActionError, MissingActionError

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            with self.assertRaises(InvalidActionError) as cm:
                sync_to_gdrive.main(["move-data"])
        self.assertEqual(buf.getvalue(), "")
        self.assertIn("Sai action 'move-data' trong nhóm 'gdrive'", cm.exception.title)
        self.assertIn("backup-data", cm.exception.suggestion)
        self.assertNotIn("move-data", cm.exception.suggestion)

        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            with self.assertRaises(MissingActionError) as cm2:
                sync_to_gdrive.main([])
        self.assertEqual(buf2.getvalue(), "")
        self.assertIn("Thiếu action cho nhóm lệnh 'gdrive'", cm2.exception.title)


class TestGDriveRemoteInfoUI(unittest.TestCase):
    def test_show_remote_info_formats_storage_and_hides_secrets(self):
        about_json = json.dumps({"total": 16106127360, "used": 1073741824, "free": 15032385536, "trashed": 1024})
        cfg_show = (
            "[kenkunkanki]\n"
            "type = drive\n"
            "client_id = VERY_LONG_CLIENT_ID_XYZ\n"
            "client_secret = SUPER_SECRET_ABC\n"
            "scope = drive\n"
            'token = {"access_token":"TOK_123"}\n'
        )

        def _fake_run(cmd, **_kw):
            if "about" in cmd:
                return _fake_completed(stdout=about_json)
            return _fake_completed(stdout=cfg_show)

        buf = io.StringIO()
        with (
            patch.object(sync_to_gdrive, "resolve_executable", return_value="rclone.exe"),
            patch.object(sync_to_gdrive, "load_remote_name", return_value="kenkunkanki:"),
            patch.object(sync_to_gdrive.subprocess, "run", side_effect=_fake_run),
            contextlib.redirect_stdout(buf),
        ):
            sync_to_gdrive.show_remote_info("kenkunkanki:")

        out = buf.getvalue()
        self.assertIn("THÔNG TIN REMOTE GOOGLE DRIVE: kenkunkanki:", out)
        self.assertIn("15.00 GiB", out)
        self.assertIn("1.00 GiB", out)
        self.assertIn("14.00 GiB", out)
        self.assertIn("Đã cấu hình riêng", out)
        self.assertIn("Đã có token", out)
        self.assertNotIn("VERY_LONG_CLIENT_ID_XYZ", out)
        self.assertNotIn("SUPER_SECRET_ABC", out)
        self.assertNotIn("TOK_123", out)

    def test_show_remote_info_reports_empty_token_cleanly(self):
        cfg_show = "[codevcn]\ntype = drive\nclient_id = CID\nscope = drive.readonly\nclient_secret = SEC\n"

        def _fake_run(cmd, **_kw):
            if "about" in cmd:
                return _fake_completed(
                    returncode=1,
                    stderr='2026/12/27 CRITICAL: empty token found - please run "rclone config reconnect codevcn:"',
                )
            return _fake_completed(stdout=cfg_show)

        buf = io.StringIO()
        with (
            patch.object(sync_to_gdrive, "resolve_executable", return_value="rclone.exe"),
            patch.object(sync_to_gdrive, "load_remote_name", return_value="codevcn:"),
            patch.object(sync_to_gdrive.subprocess, "run", side_effect=_fake_run),
            contextlib.redirect_stdout(buf),
        ):
            sync_to_gdrive.show_remote_info("codevcn:")

        out = buf.getvalue()
        self.assertIn("chưa được đăng nhập/xác thực OAuth", out)
        self.assertIn("mod gdrive setup --reconnect codevcn", out)
        self.assertIn("Chưa có token", out)
        self.assertNotIn("CRITICAL:", out)
        self.assertNotIn("không hỗ trợ tính năng này", out)
        self.assertNotIn("SEC", out)


class TestGDriveGuideCommand(unittest.TestCase):
    def test_guide_without_flags_prints_colorful_output_without_opening_notepad(self):
        buf = io.StringIO()
        with (
            patch.object(sync_to_gdrive.subprocess, "Popen") as mock_popen,
            contextlib.redirect_stdout(buf),
        ):
            with self.assertRaises(SystemExit) as cm:
                sync_to_gdrive.display_auth_guide([])

        self.assertEqual(cm.exception.code, 0)
        mock_popen.assert_not_called()
        out = buf.getvalue()
        self.assertIn("HƯỚNG DẪN LẤY CLIENT_ID", out)
        self.assertIn("mod gdrive backup-data", out)
        self.assertIn("--notepad", out)

    def test_guide_with_notepad_flag_opens_notepad(self):
        for flag in ("--notepad", "-n"):
            buf = io.StringIO()
            with (
                patch.object(sync_to_gdrive, "resolve_executable", return_value=r"C:\Windows\System32\notepad.exe"),
                patch.object(sync_to_gdrive.subprocess, "Popen") as mock_popen,
                contextlib.redirect_stdout(buf),
            ):
                with self.assertRaises(SystemExit) as cm:
                    sync_to_gdrive.display_auth_guide([flag])

            self.assertEqual(cm.exception.code, 0)
            mock_popen.assert_called_once()
            call_args, call_kwargs = mock_popen.call_args
            self.assertEqual(call_args[0][0], r"C:\Windows\System32\notepad.exe")
            self.assertTrue(call_args[0][1].endswith("AUTH_GUIDE.txt"))
            self.assertFalse(call_kwargs.get("shell"))

    def test_guide_rejects_unknown_flag(self):
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                sync_to_gdrive.display_auth_guide(["--unknown-flag"])
        self.assertEqual(cm.exception.code, 1)


class TestGDriveBackupDataHelpers(unittest.TestCase):
    def test_parse_remote_path_valid_and_invalid(self):
        self.assertEqual(backup_data.parse_remote_path("drive_a:Videos"), ("drive_a:", "Videos"))
        self.assertEqual(backup_data.parse_remote_path("drive_a:/Videos/2026/"), ("drive_a:", "Videos/2026"))
        self.assertEqual(backup_data.parse_remote_path("drive_a:"), ("drive_a:", ""))
        self.assertEqual(backup_data.parse_remote_path("drive_a:\\a\\b\\"), ("drive_a:", "a/b"))

        for bad in ("", "Videos", "C:\\Users\\a", "D:/data", "-bad:Videos", "drive a:Videos", "a\nb:Videos", ":Videos"):
            with self.assertRaises(ValueError, msg=f"Should reject {bad!r}"):
                backup_data.parse_remote_path(bad)

    def test_resolve_effective_dest_path(self):
        self.assertEqual(backup_data.resolve_effective_dest_path("Videos", "Backup", "keep-dir"), "Backup/Videos")
        self.assertEqual(backup_data.resolve_effective_dest_path("2026/Videos", "", "keep-dir"), "Videos")
        self.assertEqual(backup_data.resolve_effective_dest_path("Videos", "Backup", "into-dest"), "Backup")
        self.assertEqual(backup_data.resolve_effective_dest_path("Videos", "", "into-dest"), "")
        with self.assertRaises(ValueError):
            backup_data.resolve_effective_dest_path("", "Backup", "keep-dir")

    def test_validate_transfer_paths(self):
        errs, warns = backup_data.validate_transfer_paths("drive_a:", "Videos", "drive_b:", "Backup/Videos")
        self.assertEqual(errs, [])
        self.assertEqual(warns, [])

        errs_same, _ = backup_data.validate_transfer_paths("drive_a:", "Videos", "drive_a:", "Videos")
        self.assertTrue(errs_same)

        errs_nested, _ = backup_data.validate_transfer_paths("drive_a:", "Videos", "drive_a:", "Videos/Sub")
        self.assertTrue(errs_nested)

        errs_root_nested, _ = backup_data.validate_transfer_paths("drive_a:", "", "drive_a:", "Backup")
        self.assertTrue(errs_root_nested)

        errs_disjoint, warns_disjoint = backup_data.validate_transfer_paths("drive_a:", "Videos", "drive_a:", "Backup")
        self.assertEqual(errs_disjoint, [])
        self.assertTrue(warns_disjoint)

    def test_build_copy_and_check_commands(self):
        cmd = backup_data.build_copy_command(
            "rclone.exe",
            "drive_a:Videos",
            "drive_b:Backup/Videos",
            dry_run=True,
            copy_shortcut_content=True,
            stop_on_limit=True,
            max_transfer="730G",
            fast_list=True,
        )
        self.assertIn("--server-side-across-configs", cmd)
        self.assertIn("--create-empty-src-dirs", cmd)
        self.assertIn("--drive-stop-on-upload-limit", cmd)
        self.assertIn("--dry-run", cmd)
        self.assertIn("--drive-copy-shortcut-content", cmd)
        self.assertIn("--use-json-log", cmd)
        self.assertIn("--max-transfer", cmd)
        self.assertIn("730G", cmd)
        self.assertIn("--fast-list", cmd)

        cmd_no_limit = backup_data.build_copy_command(
            "rclone.exe",
            "drive_a:Videos",
            "drive_b:Backup",
            stop_on_limit=False,
            skip_shortcuts=True,
        )
        self.assertNotIn("--drive-stop-on-upload-limit", cmd_no_limit)
        self.assertIn("--drive-skip-shortcuts", cmd_no_limit)

        chk = backup_data.build_check_command("rclone.exe", "drive_a:Videos", "drive_b:Backup", skip_shortcuts=True)
        self.assertEqual(chk[:5], ["rclone.exe", "check", "drive_a:Videos", "drive_b:Backup", "--one-way"])
        self.assertIn("--drive-skip-shortcuts", chk)

    def test_inspect_drive_remotes_filters_and_redacts_secrets(self):
        dump_payload = {
            "drive_a": {
                "type": "drive",
                "scope": "drive.readonly",
                "client_id": "custom-id-123",
                "client_secret": "SUPER_SECRET_SHOULD_NOT_APPEAR",
                "token": '{"access_token":"SECRET_TOKEN"}',
            },
            "drive_b": {
                "type": "drive",
                "scope": "drive",
                "client_id": "",
                "token": '{"access_token":"OTHER_SECRET"}',
            },
            "my_s3": {"type": "s3", "access_key_id": "abc"},
        }

        def _fake_run(_exe, args, timeout_sec=30):
            if args == ["listremotes", "--long"]:
                return _fake_completed(stdout="drive_a: drive\ndrive_b: drive\nmy_s3: s3\n")
            if args == ["config", "dump"]:
                return _fake_completed(stdout=json.dumps(dump_payload))
            return _fake_completed(returncode=1)

        with patch.object(backup_data, "_run_rclone_capture", side_effect=_fake_run):
            remotes = backup_data.inspect_drive_remotes("rclone.exe")

        self.assertEqual([r.name for r in remotes], ["drive_a:", "drive_b:"])
        self.assertTrue(remotes[0].has_custom_client_id)
        self.assertEqual(remotes[0].scope, "drive.readonly")
        self.assertFalse(remotes[1].has_custom_client_id)
        self.assertEqual(remotes[1].scope, "drive")
        combined_repr = repr(remotes)
        self.assertNotIn("SUPER_SECRET", combined_repr)
        self.assertNotIn("SECRET_TOKEN", combined_repr)
        self.assertNotIn("custom-id-123", combined_repr)

    def test_backup_defaults_preserve_legacy_remote_name_and_migrate(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"MOD_DATA_DIR": tmp}, clear=False):
                cfg_file = Path(tmp) / "gdrive_configs.json"
                cfg_file.write_text(
                    json.dumps(
                        {
                            "remote_name": "legacy_drive:",
                            "move_defaults": {"src_remote": "old_a:", "dst_remote": "old_b:"},
                        }
                    ),
                    encoding="utf-8",
                )
                self.assertEqual(
                    backup_data.load_backup_defaults(),
                    {"src_remote": "old_a:", "dst_remote": "old_b:"},
                )

                backup_data.save_backup_defaults("drive_a", "drive_b:")
                loaded_raw = json.loads(cfg_file.read_text(encoding="utf-8"))
                self.assertEqual(loaded_raw["remote_name"], "legacy_drive:")
                self.assertNotIn("move_defaults", loaded_raw)
                self.assertEqual(
                    backup_data.load_backup_defaults(),
                    {"src_remote": "drive_a:", "dst_remote": "drive_b:"},
                )


class TestGDriveBackupDataMonitoring(unittest.TestCase):
    def test_server_side_copy_completes_cleanly(self):
        lines = [
            json.dumps({"level": "info", "msg": "Copied (server-side copy)", "size": 100, "object": "v1.mp4"}) + "\n",
            json.dumps({
                "level": "info",
                "msg": "stats",
                "stats": {"transfers": 1, "totalTransfers": 1, "bytes": 100, "totalBytes": 100, "serverSideCopies": 1, "errors": 0, "eta": 0},
            }) + "\n",
        ]
        fake_proc = _FakePopen(lines, returncode=0)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc, state, aborted = backup_data.run_copy_with_monitoring(
                ["rclone", "copy"],
                allow_local_fallback=False,
                popen_factory=lambda *a, **kw: fake_proc,
            )
        self.assertEqual(rc, backup_data.EXIT_OK)
        self.assertFalse(aborted)
        self.assertEqual(state.server_side_files, 1)
        self.assertEqual(state.server_side_bytes, 100)
        self.assertFalse(state.local_fallback_detected)
        self.assertFalse(fake_proc.terminated)

    def test_aborts_immediately_on_local_fallback_by_default(self):
        lines = [
            json.dumps({"level": "info", "msg": "Copied (new)", "size": 2048, "object": "blocked.mp4"}) + "\n",
            json.dumps({"level": "info", "msg": "Copied (server-side copy)", "size": 100, "object": "never_reached.mp4"}) + "\n",
        ]
        fake_proc = _FakePopen(lines, returncode=0)
        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "copy.jsonl"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc, state, aborted = backup_data.run_copy_with_monitoring(
                    ["rclone", "copy"],
                    allow_local_fallback=False,
                    log_file=str(log_file),
                    popen_factory=lambda *a, **kw: fake_proc,
                )
            self.assertTrue(log_file.is_file())
            self.assertIn("blocked.mp4", log_file.read_text(encoding="utf-8"))

        self.assertEqual(rc, backup_data.EXIT_FALLBACK_ABORT)
        self.assertTrue(aborted)
        self.assertTrue(fake_proc.terminated)
        self.assertEqual(state.first_fallback_object, "blocked.mp4")
        self.assertEqual(state.server_side_files, 0)

    def test_stats_mismatch_triggers_fallback_abort(self):
        lines = [
            json.dumps({
                "level": "info",
                "msg": "stats",
                "stats": {"transfers": 2, "totalTransfers": 5, "bytes": 500, "totalBytes": 1000, "serverSideCopies": 1, "errors": 0, "eta": 10},
            }) + "\n",
        ]
        fake_proc = _FakePopen(lines, returncode=0)
        with contextlib.redirect_stdout(io.StringIO()):
            rc, state, aborted = backup_data.run_copy_with_monitoring(
                ["rclone", "copy"],
                allow_local_fallback=False,
                popen_factory=lambda *a, **kw: fake_proc,
            )
        self.assertEqual(rc, backup_data.EXIT_FALLBACK_ABORT)
        self.assertTrue(aborted)
        self.assertTrue(fake_proc.terminated)
        self.assertTrue(state.local_fallback_detected)

    def test_allow_local_fallback_lets_copy_finish(self):
        lines = [
            json.dumps({"level": "info", "msg": "Copied (new)", "size": 500, "object": "local.mp4"}) + "\n",
        ]
        fake_proc = _FakePopen(lines, returncode=0)
        with contextlib.redirect_stdout(io.StringIO()):
            rc, state, aborted = backup_data.run_copy_with_monitoring(
                ["rclone", "copy"],
                allow_local_fallback=True,
                popen_factory=lambda *a, **kw: fake_proc,
            )
        self.assertEqual(rc, backup_data.EXIT_OK)
        self.assertFalse(aborted)
        self.assertEqual(state.local_fallback_files, 1)
        self.assertFalse(fake_proc.terminated)

    def test_dry_run_does_not_trigger_fallback_abort(self):
        lines = [
            json.dumps({"level": "notice", "msg": "Skipped copy as --dry-run is set (size 11)", "skipped": "copy", "size": 11, "object": "hello.txt"}) + "\n",
            json.dumps({
                "level": "notice",
                "msg": "stats",
                "stats": {"transfers": 1, "totalTransfers": 1, "bytes": 11, "totalBytes": 11, "serverSideCopies": 0, "errors": 0, "eta": None},
            }) + "\n",
        ]
        fake_proc = _FakePopen(lines, returncode=0)
        with contextlib.redirect_stdout(io.StringIO()):
            rc, state, aborted = backup_data.run_copy_with_monitoring(
                ["rclone", "copy", "--dry-run"],
                dry_run=True,
                allow_local_fallback=False,
                popen_factory=lambda *a, **kw: fake_proc,
            )
        self.assertEqual(rc, backup_data.EXIT_OK)
        self.assertFalse(aborted)
        self.assertEqual(state.dry_run_skipped_files, 1)
        self.assertFalse(fake_proc.terminated)

    def test_keyboard_interrupt_terminates_and_returns_130(self):
        fake_proc = _FakePopen([], returncode=0, raise_on_iter=KeyboardInterrupt())
        with contextlib.redirect_stdout(io.StringIO()):
            rc, _state, aborted = backup_data.run_copy_with_monitoring(
                ["rclone", "copy"],
                popen_factory=lambda *a, **kw: fake_proc,
            )
        self.assertEqual(rc, backup_data.EXIT_CANCELLED)
        self.assertFalse(aborted)
        self.assertTrue(fake_proc.terminated)

    def test_quota_limit_and_auth_markers(self):
        state = backup_data.CopyMonitorState()
        backup_data.process_rclone_json_line(
            json.dumps({"level": "error", "msg": "User rate limit exceeded (upload limit)", "object": "big.mkv"}),
            state,
        )
        backup_data.process_rclone_json_line(
            json.dumps({"level": "error", "msg": "oauth2: token expired (invalid_grant)"}),
            state,
        )
        backup_data.process_rclone_json_line(
            json.dumps({"level": "notice", "msg": "Duplicate object found in source - ignoring", "object": "dup.jpg"}),
            state,
        )
        backup_data.process_rclone_json_line(
            json.dumps({"level": "error", "msg": "googleapi: Error 403: copyRequiresWriterPermission"}),
            state,
        )
        self.assertTrue(state.quota_limit_hit)
        self.assertTrue(state.auth_expired)
        self.assertEqual(state.duplicate_warnings, 1)
        self.assertEqual(state.copy_blocked_count, 1)


class TestGDriveBackupDataFlows(unittest.TestCase):
    def _sample_remotes(self) -> list[backup_data.RemoteInfo]:
        return [
            backup_data.RemoteInfo("drive_a:", "drive", scope="drive.readonly", has_custom_client_id=True, metadata_available=True),
            backup_data.RemoteInfo("drive_b:", "drive", scope="drive", has_custom_client_id=True, metadata_available=True),
        ]

    def test_direct_mode_rejects_insufficient_destination_space(self):
        buf = io.StringIO()
        with (
            patch.object(backup_data, "resolve_rclone_exe", return_value="rclone.exe"),
            patch.object(backup_data, "list_all_remote_names", return_value={"drive_a:": "drive", "drive_b:": "drive"}),
            patch.object(backup_data, "inspect_drive_remotes", return_value=self._sample_remotes()),
            patch.object(backup_data, "get_source_size", return_value={"count": 10, "bytes": 5000, "sizeless": 0}),
            patch.object(backup_data, "get_remote_about", return_value={"total": 10000, "used": 8000, "free": 2000, "trashed": 0}),
            patch.object(backup_data, "run_copy_with_monitoring") as mock_copy,
            contextlib.redirect_stdout(buf),
        ):
            rc = backup_data.run_backup_data(["drive_a:Videos", "drive_b:Backup", "-y"])

        self.assertEqual(rc, backup_data.EXIT_ERROR)
        mock_copy.assert_not_called()
        self.assertIn("Không đủ dung lượng trống", buf.getvalue())

    def test_direct_mode_rejects_readonly_destination(self):
        ro_remotes = [
            backup_data.RemoteInfo("drive_a:", "drive", scope="drive.readonly", has_custom_client_id=True),
            backup_data.RemoteInfo("drive_b:", "drive", scope="drive.readonly", has_custom_client_id=True),
        ]
        buf = io.StringIO()
        with (
            patch.object(backup_data, "resolve_rclone_exe", return_value="rclone.exe"),
            patch.object(backup_data, "list_all_remote_names", return_value={"drive_a:": "drive", "drive_b:": "drive"}),
            patch.object(backup_data, "inspect_drive_remotes", return_value=ro_remotes),
            contextlib.redirect_stdout(buf),
        ):
            rc = backup_data.run_backup_data(["drive_a:Videos", "drive_b:Backup", "-y"])

        self.assertEqual(rc, backup_data.EXIT_ERROR)
        self.assertIn("drive.readonly", buf.getvalue())

    def test_direct_mode_fallback_abort_skips_check(self):
        state = backup_data.CopyMonitorState(first_fallback_object="v1.mp4", local_fallback_detected=True)
        buf = io.StringIO()
        with (
            patch.object(backup_data, "resolve_rclone_exe", return_value="rclone.exe"),
            patch.object(backup_data, "list_all_remote_names", return_value={"drive_a:": "drive", "drive_b:": "drive"}),
            patch.object(backup_data, "inspect_drive_remotes", return_value=self._sample_remotes()),
            patch.object(backup_data, "get_source_size", return_value={"count": 2, "bytes": 200, "sizeless": 0}),
            patch.object(backup_data, "get_remote_about", return_value={"total": 10000, "used": 0, "free": 10000, "trashed": 0}),
            patch.object(backup_data, "run_copy_with_monitoring", return_value=(backup_data.EXIT_FALLBACK_ABORT, state, True)),
            patch.object(backup_data, "run_post_copy_check") as mock_check,
            contextlib.redirect_stdout(buf),
        ):
            rc = backup_data.run_backup_data(["drive_a:Videos", "drive_b:Backup", "--keep-dir", "-y"])

        self.assertEqual(rc, backup_data.EXIT_FALLBACK_ABORT)
        mock_check.assert_not_called()
        self.assertIn("FALLBACK SANG COPY QUA MÁY CỤC BỘ", buf.getvalue())

    def test_direct_mode_success_runs_check_and_notify(self):
        captured_cmds: list[list[str]] = []
        fake_notifier = MagicMock()
        state = backup_data.CopyMonitorState(server_side_files=3, server_side_bytes=300)

        def _fake_copy(cmd, **_kw):
            captured_cmds.append(cmd)
            return backup_data.EXIT_OK, state, False

        buf = io.StringIO()
        with (
            patch.object(backup_data, "resolve_rclone_exe", return_value="rclone.exe"),
            patch.object(backup_data, "list_all_remote_names", return_value={"drive_a:": "drive", "drive_b:": "drive"}),
            patch.object(backup_data, "inspect_drive_remotes", return_value=self._sample_remotes()),
            patch.object(backup_data, "get_source_size", return_value={"count": 3, "bytes": 300, "sizeless": 1}),
            patch.object(backup_data, "get_remote_about", return_value={"total": 10000, "used": 0, "free": 10000, "trashed": 0}),
            patch.object(backup_data, "run_copy_with_monitoring", side_effect=_fake_copy),
            patch.object(backup_data, "run_post_copy_check", return_value=backup_data.CheckResult(returncode=0, matching_files=3, differences_found=0)) as mock_check,
            patch.object(backup_data, "get_notifier", return_value=fake_notifier),
            contextlib.redirect_stdout(buf),
        ):
            rc = backup_data.run_backup_data(["drive_a:Videos", "drive_b:Backup", "--keep-dir", "--noti", "ntfy", "-y"])

        self.assertEqual(rc, backup_data.EXIT_OK)
        self.assertEqual(captured_cmds[0][2], "drive_a:Videos")
        self.assertEqual(captured_cmds[0][3], "drive_b:Backup/Videos")
        mock_check.assert_called_once()
        fake_notifier.send_message.assert_called_once()
        out = buf.getvalue()
        self.assertIn("KẾ HOẠCH SAO LƯU DỮ LIỆU GOOGLE DRIVE (SERVER-SIDE COPY)", out)
        self.assertIn("KHÔNG xóa dữ liệu gốc", out)
        self.assertIn("DỌN THÙNG RÁC", out)

    def test_interactive_mode_prompts_folder_placement(self):
        # src=drive_a, dst=drive_b, src_dir='Videos' -> confirm leaf 'y', dst_dir='Backup' -> confirm leaf 'y', placement='1'(keep-dir), confirm='y'
        inputs = iter(["1", "2", "Videos", "y", "Backup", "y", "1", "y"])
        captured_prompts: list[str] = []
        captured_cmds: list[list[str]] = []
        state = backup_data.CopyMonitorState(server_side_files=1, server_side_bytes=100)

        def _fake_inspect(_exe, remote, sub):
            if remote == "drive_a:":
                return (True, ["Videos"], "") if sub == "" else (True, [], "")
            return (True, ["Backup"], "") if sub == "" else (True, [], "")

        def _fake_copy(cmd, **_kw):
            captured_cmds.append(cmd)
            return backup_data.EXIT_OK, state, False

        def _fake_input(prompt: str = "") -> str:
            captured_prompts.append(prompt)
            return next(inputs)

        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch.dict(os.environ, {"MOD_DATA_DIR": tmp}, clear=False),
                patch.object(backup_data, "resolve_rclone_exe", return_value="rclone.exe"),
                patch.object(backup_data, "inspect_drive_remotes", return_value=self._sample_remotes()),
                patch.object(backup_data, "inspect_remote_dirs", side_effect=_fake_inspect),
                patch.object(backup_data, "get_source_size", return_value={"count": 1, "bytes": 100, "sizeless": 0}),
                patch.object(backup_data, "get_remote_about", return_value={"total": 10000, "used": 0, "free": 10000, "trashed": 0}),
                patch.object(backup_data, "run_copy_with_monitoring", side_effect=_fake_copy),
                patch.object(backup_data, "run_post_copy_check", return_value=backup_data.CheckResult(returncode=0, matching_files=1)),
                patch("builtins.input", side_effect=_fake_input),
                contextlib.redirect_stdout(buf),
            ):
                rc = backup_data.run_backup_data([])

        self.assertEqual(rc, backup_data.EXIT_OK)
        self.assertEqual(captured_cmds[0][2], "drive_a:Videos")
        self.assertEqual(captured_cmds[0][3], "drive_b:Backup/Videos")
        self.assertTrue(any("Xác nhận bắt đầu sao lưu dữ liệu? [y/N]:" in p for p in captured_prompts))
        out = buf.getvalue()
        self.assertIn("KẾ HOẠCH SAO LƯU DỮ LIỆU GOOGLE DRIVE (SERVER-SIDE COPY)", out)
        self.assertIn("khuyến nghị chọn tài khoản có quyền hạn read-only", out)
        self.assertIn("khuyến nghị chọn tài khoản có quyền hạn full access", out)
        self.assertIn("•", out)

    def test_prompt_select_folder_drilldown_rejects_index_and_handles_nav(self):
        tree = {
            "": ["Personal", "Videos"],
            "Personal": ["Docs", "Photos"],
            "Personal/Photos": ["2026"],
            "Personal/Photos/2026": [],
            "Personal/Docs": [],
            "Videos": [],
        }

        def _fake_inspect(_exe, _remote, sub):
            if sub in tree:
                return True, list(tree[sub]), ""
            return False, [], "directory not found"

        # 1) Thử nhập index '1' (bị từ chối), nhập 'personal' (tự khớp 'Personal'),
        #    nhập 'Photos/2026' (đường dẫn nhiều cấp -> leaf), trả lời 'n' (quay về root!),
        #    nhập 'Personal', gõ '..' (về root), nhập 'Personal/Photos', gõ '.' (chốt folder có subfolder!)
        inputs = iter(["1", "personal", "Photos/2026", "n", "Personal", "..", "Personal/Photos", "."])
        buf = io.StringIO()
        with (
            patch.object(backup_data, "inspect_remote_dirs", side_effect=_fake_inspect),
            patch("builtins.input", side_effect=lambda _p="": next(inputs)),
            contextlib.redirect_stdout(buf),
        ):
            chosen = backup_data._prompt_select_folder("rclone.exe", "drive_a:", "NGUỒN", allow_create=False)

        self.assertEqual(chosen, "Personal/Photos")
        out = buf.getvalue()
        self.assertIn("không dùng số thứ tự", out)
        self.assertNotIn("[ 1]", out)
        self.assertNotIn("[1]", out)

    def test_prompt_select_folder_source_missing_vs_dest_create(self):
        tree = {"": ["Backup"], "Backup": []}

        def _fake_inspect(_exe, _remote, sub):
            if sub in tree:
                return True, list(tree[sub]), ""
            return False, [], "directory not found"

        # Nguồn: nhập 'Missing/Sub' không tồn tại -> báo lỗi & ở lại root -> nhập 'Backup' -> 'y'
        src_inputs = iter(["Missing/Sub", "Backup", "y"])
        buf_src = io.StringIO()
        with (
            patch.object(backup_data, "inspect_remote_dirs", side_effect=_fake_inspect),
            patch("builtins.input", side_effect=lambda _p="": next(src_inputs)),
            contextlib.redirect_stdout(buf_src),
        ):
            src_chosen = backup_data._prompt_select_folder("rclone.exe", "drive_a:", "NGUỒN", allow_create=False)
        self.assertEqual(src_chosen, "Backup")
        self.assertIn("không tồn tại", buf_src.getvalue())

        # Đích: nhập 'NewFolder' chưa tồn tại -> 'n' quay về root -> nhập 'Backup/2026' -> 'y' tạo mới
        dst_inputs = iter(["NewFolder", "n", "Backup/2026", "y"])
        buf_dst = io.StringIO()
        with (
            patch.object(backup_data, "inspect_remote_dirs", side_effect=_fake_inspect),
            patch("builtins.input", side_effect=lambda _p="": next(dst_inputs)),
            contextlib.redirect_stdout(buf_dst),
        ):
            dst_chosen = backup_data._prompt_select_folder("rclone.exe", "drive_b:", "ĐÍCH", allow_create=True)
        self.assertEqual(dst_chosen, "Backup/2026")
        self.assertIn("chưa tồn tại", buf_dst.getvalue())

    def test_prompt_select_folder_dot_choses_parent_with_enter(self):
        tree = {"": ["Personal"], "Personal": ["Docs"], "Personal/Docs": []}

        def _fake_inspect(_exe, _remote, sub):
            return True, list(tree[sub]), ""

        inputs = iter(["Personal", ""])
        with (
            patch.object(backup_data, "inspect_remote_dirs", side_effect=_fake_inspect),
            patch("builtins.input", side_effect=lambda _p="": next(inputs)),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            chosen = backup_data._prompt_select_folder("rclone.exe", "drive_a:", "NGUỒN", allow_create=False)
        self.assertEqual(chosen, "Personal")

    def test_prompt_select_folder_slash_returns_to_root(self):
        tree = {"": ["Personal", "Videos"], "Personal": ["Docs"], "Personal/Docs": [], "Videos": []}

        def _fake_inspect(_exe, _remote, sub):
            return True, list(tree[sub]), ""

        inputs = iter(["Personal", "/", "Videos", "y"])
        with (
            patch.object(backup_data, "inspect_remote_dirs", side_effect=_fake_inspect),
            patch("builtins.input", side_effect=lambda _p="": next(inputs)),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            chosen = backup_data._prompt_select_folder("rclone.exe", "drive_a:", "NGUỒN", allow_create=False)
        self.assertEqual(chosen, "Videos")

    def test_requires_both_src_and_dst_when_positional_given(self):
        with contextlib.redirect_stdout(io.StringIO()):
            rc = backup_data.run_backup_data(["drive_a:Videos"])
        self.assertEqual(rc, backup_data.EXIT_ERROR)


if __name__ == "__main__":
    unittest.main()
