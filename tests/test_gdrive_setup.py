"""Unit tests cho `mod gdrive setup`."""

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
from unittest.mock import patch

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from features.sync_to_gdrive import backup_data, setup_cmd


def _fake_completed(stdout: str = "", stderr: str = "", returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=["rclone"], returncode=returncode, stdout=stdout, stderr=stderr)


class TestGDriveSetupHelpers(unittest.TestCase):
    def test_validate_remote_name(self):
        self.assertEqual(setup_cmd.validate_remote_name("drive_a"), "drive_a")
        self.assertEqual(setup_cmd.validate_remote_name("drive_b:"), "drive_b")
        self.assertEqual(setup_cmd.validate_remote_name("my-drive.01"), "my-drive.01")
        for bad in ("", "   ", "-bad", "has space", "a/b", "a:b", "x" * 65):
            with self.assertRaises(ValueError, msg=f"Should reject {bad!r}"):
                setup_cmd.validate_remote_name(bad)

    def test_detect_encrypted_rclone_conf(self):
        with tempfile.TemporaryDirectory() as tmp:
            plain = Path(tmp) / "plain.conf"
            plain.write_text("[drive_a]\ntype = drive\n", encoding="utf-8")
            self.assertFalse(setup_cmd.is_rclone_config_encrypted(plain))

            enc = Path(tmp) / "enc.conf"
            enc.write_text("# Encrypted rclone configuration File\n\nRCLONE_ENCRYPT_V0:\nabcdef\n", encoding="utf-8")
            self.assertTrue(setup_cmd.is_rclone_config_encrypted(enc))

            self.assertFalse(setup_cmd.is_rclone_config_encrypted(Path(tmp) / "missing.conf"))

    def test_upsert_client_secret_inserts_and_replaces_without_touching_others(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "rclone.conf"
            cfg.write_text(
                "[other]\n"
                "type = drive\n"
                "client_secret = KEEP_ME\n\n"
                "[drive_a]\n"
                "type = drive\n"
                "client_id = ID_1\n"
                "scope = drive.readonly\n",
                encoding="utf-8",
            )
            setup_cmd.upsert_client_secret_in_rclone_conf(cfg, "drive_a", "SECRET_NEW_1")
            text1 = cfg.read_text(encoding="utf-8")
            self.assertIn("client_secret = KEEP_ME", text1)
            self.assertIn("client_secret = SECRET_NEW_1", text1)

            setup_cmd.upsert_client_secret_in_rclone_conf(cfg, "drive_a", "SECRET_UPDATED")
            text2 = cfg.read_text(encoding="utf-8")
            self.assertIn("client_secret = KEEP_ME", text2)
            self.assertNotIn("SECRET_NEW_1", text2)
            self.assertIn("client_secret = SECRET_UPDATED", text2)

            with self.assertRaises(ValueError):
                setup_cmd.upsert_client_secret_in_rclone_conf(cfg, "drive_a", "bad\nsecret")


    def test_rename_remote_in_rclone_conf_and_update_mod_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "rclone.conf"
            cfg.write_text(
                "[codevcn-dell-pc]\n"
                "type = drive\n"
                "client_secret = KEEP_OLD_SECRET\n\n"
                "[kenkunkanki]\n"
                "type = drive\n"
                "client_secret = KEEP_OTHER\n",
                encoding="utf-8",
            )
            setup_cmd.rename_remote_in_rclone_conf(cfg, "codevcn-dell-pc", "codevcn")
            text = cfg.read_text(encoding="utf-8")
            self.assertIn("[codevcn]", text)
            self.assertNotIn("[codevcn-dell-pc]", text)
            self.assertIn("client_secret = KEEP_OLD_SECRET", text)
            self.assertIn("[kenkunkanki]", text)

            with self.assertRaises(ValueError):
                setup_cmd.rename_remote_in_rclone_conf(cfg, "codevcn", "kenkunkanki")
            with self.assertRaises(ValueError):
                setup_cmd.rename_remote_in_rclone_conf(cfg, "missing", "newname")

            with patch.dict(os.environ, {"MOD_DATA_DIR": tmp}, clear=False):
                mod_cfg = Path(tmp) / "gdrive_configs.json"
                mod_cfg.write_text(
                    json.dumps(
                        {
                            "remote_name": "codevcn-dell-pc:",
                            "backup_defaults": {
                                "src_remote": "codevcn-dell-pc:",
                                "dst_remote": "kenkunkanki:",
                            },
                        }
                    ),
                    encoding="utf-8",
                )
                updated = setup_cmd.update_gdrive_config_after_rename("codevcn-dell-pc", "codevcn")
                self.assertEqual(updated, ["remote_name", "backup_defaults.src_remote"])
                saved = json.loads(mod_cfg.read_text(encoding="utf-8"))
                self.assertEqual(saved["remote_name"], "codevcn:")
                self.assertEqual(saved["backup_defaults"]["src_remote"], "codevcn:")
                self.assertEqual(saved["backup_defaults"]["dst_remote"], "kenkunkanki:")

    def test_rename_encrypted_rclone_conf_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            enc = Path(tmp) / "rclone.conf"
            enc.write_text("RCLONE_ENCRYPT_V0:\nabc\n", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                setup_cmd.rename_remote_in_rclone_conf(enc, "old", "new")


class _RecordingWriter:
    def __init__(self) -> None:
        self.chunks: list[str] = []
        self.closed = False

    def write(self, data: str) -> int:
        self.chunks.append(data)
        return len(data)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True

    def getvalue(self) -> str:
        return "".join(self.chunks)


class _FakeInteractiveProc:
    def __init__(self, lines: list[str], returncode: int = 0) -> None:
        self.stdout = io.StringIO("".join(lines))
        self.stdin = _RecordingWriter()
        self.returncode = returncode
        self.terminated = False

    def poll(self):
        return self.returncode if self.terminated else None

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.terminated = True

    def wait(self, timeout=None):
        return self.returncode


class TestGDriveSetupFlows(unittest.TestCase):
    def test_localized_reconnect_auto_answers_browser_and_translates_team_drive(self):
        lines = [
            "Use web browser to automatically authenticate rclone with remote?\n",
            " * Say Y if the machine running rclone has a web browser you can use\n",
            "y) Yes (default)\n",
            "n) No\n",
            '2026/12/27 22:28:43 NOTICE: Make sure your Redirect URL is set to "http://127.0.0.1:53682/" in your custom config.\n',
            "2026/12/27 22:28:43 NOTICE: If your browser doesn't open automatically go to the following link: http://127.0.0.1:53682/auth?state=XYZ\n",
            "2026/12/27 22:28:43 NOTICE: Log in and authorize rclone for access\n",
            "2026/12/27 22:28:43 NOTICE: Waiting for code...\n",
            "2026/12/27 22:28:57 NOTICE: Got code\n",
            "Configure this as a Shared Drive (Team Drive)?\n",
            "y) Yes\n",
            "n) No (default)\n",
        ]
        fake_proc = _FakeInteractiveProc(lines, returncode=0)
        buf = io.StringIO()
        with (
            patch("builtins.input", return_value=""),
            contextlib.redirect_stdout(buf),
        ):
            rc = setup_cmd.run_localized_reconnect(
                "rclone.exe",
                "kenkunkanki",
                auto_browser_auth=True,
                popen_factory=lambda *a, **kw: fake_proc,
            )

        self.assertEqual(rc, 0)
        self.assertEqual(fake_proc.stdin.getvalue(), "y\nn\n")
        out = buf.getvalue()
        self.assertNotIn("Use web browser to automatically authenticate", out)
        self.assertNotIn("Configure this as a Shared Drive (Team Drive)?", out)
        self.assertIn("tự động chọn xác thực qua trình duyệt web", out)
        self.assertIn("Bộ nhớ dùng chung", out)
        self.assertIn("http://127.0.0.1:53682/auth?state=XYZ", out)
        self.assertIn("Đã nhận mã xác thực từ Google!", out)

    def test_handle_rename_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "rclone.conf"
            cfg.write_text("[codevcn-dell-pc]\ntype = drive\n", encoding="utf-8")
            remotes = [backup_data.RemoteInfo("codevcn-dell-pc:", "drive", scope="drive")]
            with (
                patch.dict(os.environ, {"MOD_DATA_DIR": tmp}, clear=False),
                patch.object(setup_cmd, "get_rclone_config_path", return_value=cfg),
                patch.object(setup_cmd, "inspect_drive_remotes", return_value=remotes),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                rc = setup_cmd.handle_rename("rclone.exe", ["codevcn-dell-pc", "codevcn"])
            self.assertEqual(rc, setup_cmd.EXIT_OK)
            self.assertIn("[codevcn]", cfg.read_text(encoding="utf-8"))

    def test_handle_set_default_direct_interactive_and_unknown(self):
        remotes = [
            backup_data.RemoteInfo("codevcn:", "drive", scope="drive", has_custom_client_id=True),
            backup_data.RemoteInfo("kenkunkanki:", "drive", scope="drive", has_custom_client_id=True),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            mod_cfg = Path(tmp) / "gdrive_configs.json"
            mod_cfg.write_text(
                json.dumps(
                    {
                        "remote_name": "kenkunkanki:",
                        "backup_defaults": {"src_remote": "codevcn:", "dst_remote": "kenkunkanki:"},
                    }
                ),
                encoding="utf-8",
            )
            with (
                patch.dict(os.environ, {"MOD_DATA_DIR": tmp}, clear=False),
                patch.object(setup_cmd, "inspect_drive_remotes", return_value=remotes),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                rc_direct = setup_cmd.handle_set_default("rclone.exe", "codevcn")
                self.assertEqual(rc_direct, setup_cmd.EXIT_OK)
                saved = json.loads(mod_cfg.read_text(encoding="utf-8"))
                self.assertEqual(saved["remote_name"], "codevcn:")
                self.assertEqual(
                    saved["backup_defaults"],
                    {"src_remote": "codevcn:", "dst_remote": "kenkunkanki:"},
                )

                with patch("builtins.input", return_value="2"):
                    rc_prompt = setup_cmd.handle_set_default("rclone.exe", "__PROMPT__")
                self.assertEqual(rc_prompt, setup_cmd.EXIT_OK)
                saved2 = json.loads(mod_cfg.read_text(encoding="utf-8"))
                self.assertEqual(saved2["remote_name"], "kenkunkanki:")

                rc_bad = setup_cmd.handle_set_default("rclone.exe", "does_not_exist")
                self.assertEqual(rc_bad, setup_cmd.EXIT_ERROR)

        self.assertEqual(setup_cmd.parse_setup_args(["--set-default", "codevcn"]).set_default, "codevcn")
        self.assertEqual(setup_cmd.parse_setup_args(["--set-default"]).set_default, "__PROMPT__")

    def test_status_hides_secrets_and_shows_badges(self):
        remotes = [
            backup_data.RemoteInfo("drive_a:", "drive", scope="drive.readonly", has_custom_client_id=True),
            backup_data.RemoteInfo("drive_b:", "drive", scope="drive", has_custom_client_id=False),
        ]
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch.dict(os.environ, {"MOD_DATA_DIR": tmp}, clear=False),
                patch.object(setup_cmd, "inspect_drive_remotes", return_value=remotes),
                contextlib.redirect_stdout(buf),
            ):
                rc = setup_cmd.handle_status("rclone.exe")
        self.assertEqual(rc, setup_cmd.EXIT_OK)
        out = buf.getvalue()
        self.assertIn("drive_a:", out)
        self.assertIn("read-only", out)
        self.assertIn("client_id riêng", out)
        self.assertIn("client_id mặc định", out)

    def test_reconnect_by_name_and_unknown_name(self):
        remotes = [backup_data.RemoteInfo("drive_a:", "drive", scope="drive.readonly")]
        with (
            patch.object(setup_cmd, "inspect_drive_remotes", return_value=remotes),
            patch.object(setup_cmd, "run_localized_reconnect", return_value=0) as mock_rec,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            rc = setup_cmd.handle_reconnect("rclone.exe", "drive_a")
        self.assertEqual(rc, setup_cmd.EXIT_OK)
        mock_rec.assert_called_once_with("rclone.exe", "drive_a", auto_browser_auth=True)

        with (
            patch.object(setup_cmd, "inspect_drive_remotes", return_value=remotes),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            rc_bad = setup_cmd.handle_reconnect("rclone.exe", "nonexistent")
        self.assertEqual(rc_bad, setup_cmd.EXIT_ERROR)

    def test_dual_wizard_never_passes_client_secret_on_argv_and_preserves_legacy_remote(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "rclone.conf"
            cfg_file.write_text("", encoding="utf-8")
            mod_data_cfg = Path(tmp) / "gdrive_configs.json"
            mod_data_cfg.write_text(json.dumps({"remote_name": "legacy:"}), encoding="utf-8")

            captured_create_cmds: list[list[str]] = []
            reconnect_calls: list[str] = []

            def _fake_capture(_exe, args, timeout_sec=30):
                if args[:2] == ["config", "create"]:
                    captured_create_cmds.append(list(args))
                    rname = args[2]
                    scope = next(a.split("=", 1)[1] for a in args if a.startswith("scope="))
                    existing = cfg_file.read_text(encoding="utf-8")
                    cfg_file.write_text(existing + f"\n[{rname}]\ntype = drive\nscope = {scope}\n", encoding="utf-8")
                    return _fake_completed(returncode=0)
                return _fake_completed(returncode=0)

            def _fake_reconnect(_exe, rname, auto_browser_auth=True):
                self.assertTrue(auto_browser_auth)
                reconnect_calls.append(rname)
                return 0

            # mode=2 (dual), client_id, src=drive_a, dst=drive_b, Enter auth A, Enter auth B
            inputs = iter(["2", "MY_CLIENT_ID_123", "", "", "", ""])
            with (
                patch.dict(os.environ, {"MOD_DATA_DIR": tmp}, clear=False),
                patch.object(setup_cmd, "inspect_drive_remotes", return_value=[]),
                patch.object(setup_cmd, "get_rclone_config_path", return_value=cfg_file),
                patch.object(setup_cmd, "_run_rclone_capture", side_effect=_fake_capture),
                patch.object(setup_cmd, "run_localized_reconnect", side_effect=_fake_reconnect),
                patch.object(setup_cmd.getpass, "getpass", return_value="TOP_SECRET_VALUE"),
                patch("builtins.input", side_effect=lambda _p="": next(inputs)),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                rc = setup_cmd.handle_wizard("rclone.exe")

            self.assertEqual(rc, setup_cmd.EXIT_OK)
            self.assertEqual(len(captured_create_cmds), 2)
            for cmd in captured_create_cmds:
                self.assertNotIn("TOP_SECRET_VALUE", " ".join(cmd))
                self.assertNotIn("client_secret", " ".join(cmd))
            self.assertIn("scope=drive.readonly", captured_create_cmds[0])
            self.assertIn("scope=drive", captured_create_cmds[1])
            self.assertEqual(reconnect_calls, ["drive_a", "drive_b"])
            conf_text = cfg_file.read_text(encoding="utf-8")
            self.assertEqual(conf_text.count("client_secret = TOP_SECRET_VALUE"), 2)

            saved_mod = json.loads(mod_data_cfg.read_text(encoding="utf-8"))
            self.assertEqual(saved_mod["remote_name"], "legacy:")
            self.assertEqual(
                saved_mod["backup_defaults"],
                {"src_remote": "drive_a:", "dst_remote": "drive_b:"},
            )

    def test_single_wizard_saves_default_remote_and_preserves_backup_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "rclone.conf"
            cfg_file.write_text("", encoding="utf-8")
            mod_data_cfg = Path(tmp) / "gdrive_configs.json"
            mod_data_cfg.write_text(
                json.dumps({"backup_defaults": {"src_remote": "drive_a:", "dst_remote": "drive_b:"}}),
                encoding="utf-8",
            )

            def _fake_capture(_exe, args, timeout_sec=30):
                if args[:2] == ["config", "create"]:
                    rname = args[2]
                    cfg_file.write_text(f"[{rname}]\ntype = drive\nscope = drive\n", encoding="utf-8")
                return _fake_completed(returncode=0)

            inputs = iter(["1", "CID", "my_drive", ""])
            with (
                patch.dict(os.environ, {"MOD_DATA_DIR": tmp}, clear=False),
                patch.object(setup_cmd, "inspect_drive_remotes", return_value=[]),
                patch.object(setup_cmd, "get_rclone_config_path", return_value=cfg_file),
                patch.object(setup_cmd, "_run_rclone_capture", side_effect=_fake_capture),
                patch.object(setup_cmd, "run_localized_reconnect", return_value=0),
                patch.object(setup_cmd.getpass, "getpass", return_value="SEC"),
                patch("builtins.input", side_effect=lambda _p="": next(inputs)),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                rc = setup_cmd.handle_wizard("rclone.exe")

            self.assertEqual(rc, setup_cmd.EXIT_OK)
            saved_mod = json.loads(mod_data_cfg.read_text(encoding="utf-8"))
            self.assertEqual(saved_mod["remote_name"], "my_drive:")
            self.assertEqual(
                saved_mod["backup_defaults"],
                {"src_remote": "drive_a:", "dst_remote": "drive_b:"},
            )

    def test_encrypted_config_falls_back_to_rclone_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            enc_file = Path(tmp) / "rclone.conf"
            enc_file.write_text("RCLONE_ENCRYPT_V0:\nsecretdata\n", encoding="utf-8")
            inputs = iter(["1"])
            with (
                patch.object(setup_cmd, "inspect_drive_remotes", return_value=[]),
                patch.object(setup_cmd, "get_rclone_config_path", return_value=enc_file),
                patch.object(setup_cmd.subprocess, "run", return_value=_fake_completed(returncode=0)) as mock_run,
                patch("builtins.input", side_effect=lambda _p="": next(inputs)),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                rc = setup_cmd.handle_wizard("rclone.exe")
            self.assertEqual(rc, setup_cmd.EXIT_OK)
            mock_run.assert_called_once_with(["rclone.exe", "config"], shell=False)

    def test_auth_prompt_q_cancels_without_opening_browser(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "rclone.conf"
            original = "[drive_a]\ntype = drive\nscope = drive\ntoken = KEEP_OLD_TOKEN\n"
            cfg_file.write_text(original, encoding="utf-8")
            with (
                patch.object(setup_cmd, "_run_rclone_capture") as mock_create,
                patch.object(setup_cmd, "run_localized_reconnect") as mock_rec,
                patch("builtins.input", return_value="q"),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                with self.assertRaises(KeyboardInterrupt):
                    setup_cmd._create_and_authorize_drive_remote(
                        "rclone.exe",
                        cfg_file,
                        remote_name="drive_a",
                        scope="drive",
                        client_id="CID",
                        client_secret="",
                        account_hint="A",
                    )
            mock_create.assert_not_called()
            mock_rec.assert_not_called()
            self.assertEqual(cfg_file.read_text(encoding="utf-8"), original)

    def test_failed_reconnect_rolls_back_rclone_conf(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "rclone.conf"
            original = "[drive_a]\ntype = drive\nscope = drive\ntoken = KEEP_OLD_TOKEN\n"
            cfg_file.write_text(original, encoding="utf-8")

            def _fake_create(_exe, _args, timeout_sec=30):
                cfg_file.write_text("[drive_a]\ntype = drive\nscope = drive.readonly\n", encoding="utf-8")
                return _fake_completed(returncode=0)

            with (
                patch.object(setup_cmd, "_run_rclone_capture", side_effect=_fake_create),
                patch.object(setup_cmd, "run_localized_reconnect", return_value=1),
                patch("builtins.input", return_value=""),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                ok = setup_cmd._create_and_authorize_drive_remote(
                    "rclone.exe",
                    cfg_file,
                    remote_name="drive_a",
                    scope="drive.readonly",
                    client_id="CID",
                    client_secret="NEW_SEC",
                    account_hint="A",
                )
            self.assertFalse(ok)
            self.assertEqual(cfg_file.read_text(encoding="utf-8"), original)


if __name__ == "__main__":
    unittest.main()
