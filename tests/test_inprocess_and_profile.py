"""Automated unit tests cho Phase 2: `build_profile`, `inprocess`, `registry`, `lock_keyboard` frozen worker."""

import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import main as mod_main
from configs import build_profile, paths as cfg_paths
from features import compress_project, list_features, seek_features
from features.lock_keyboard import lock_keyboard as lk
from features.registry import FEATURE_LOADERS
from features.system import _print_feature_description as pfd
from utils import inprocess, interactive_cli
from utils.errors import InvalidActionError, MissingActionError


class TestBuildProfile(unittest.TestCase):
    def test_is_packaged_mode_respects_env_and_frozen(self):
        with patch.dict(os.environ, {"MOD_PACKAGED_MODE": "1"}):
            self.assertTrue(build_profile.is_packaged_mode())

        with patch.dict(os.environ, {"MOD_PACKAGED_MODE": "0"}), patch.object(
            sys, "frozen", True, create=True
        ):
            self.assertFalse(build_profile.is_packaged_mode())

        env_without = {k: v for k, v in os.environ.items() if k != "MOD_PACKAGED_MODE"}
        with patch.dict(os.environ, env_without, clear=True):
            with patch.object(sys, "frozen", True, create=True):
                self.assertTrue(build_profile.is_packaged_mode())
            with patch.object(sys, "frozen", False, create=True):
                self.assertFalse(build_profile.is_packaged_mode())

    def test_filter_and_allow_rules_for_packaged_mode(self):
        git_actions = ["commit", "remote", "stash", "stashes", "drop", "drop-stash", "dl-folder", "dl-file"]
        with patch.dict(os.environ, {"MOD_PACKAGED_MODE": "1"}):
            self.assertEqual(
                build_profile.filter_actions_for_profile("git", git_actions),
                ["dl-folder", "dl-file"],
            )
            self.assertFalse(build_profile.is_action_allowed_in_profile("compress", None))
            self.assertTrue(build_profile.is_action_allowed_in_profile("compress", "folder"))
            self.assertTrue(build_profile.is_action_allowed_in_profile("compress", "init-ignore"))
            self.assertFalse(build_profile.is_action_allowed_in_profile("git", "stash"))
            self.assertFalse(build_profile.is_action_allowed_in_profile("git", "drop"))
            self.assertFalse(build_profile.is_action_allowed_in_profile("git", "commit"))
            self.assertFalse(build_profile.is_action_allowed_in_profile("git", "remote"))
            self.assertTrue(build_profile.is_action_allowed_in_profile("git", "dl-file"))
            self.assertTrue(build_profile.is_action_allowed_in_profile("git", "dl-folder"))

        with patch.dict(os.environ, {"MOD_PACKAGED_MODE": "0"}):
            self.assertEqual(
                build_profile.filter_actions_for_profile("git", git_actions),
                git_actions,
            )
            self.assertTrue(build_profile.is_action_allowed_in_profile("compress", None))
            self.assertTrue(build_profile.is_action_allowed_in_profile("git", "stash"))


class TestInProcessAndRegistry(unittest.TestCase):
    def test_run_inprocess_argv_and_exit_codes(self):
        original_argv = sys.argv[:]

        def ok_runner():
            self.assertEqual(sys.argv, ["dummy_prog", "--flag", "val"])
            return 0

        self.assertEqual(inprocess.run_inprocess(ok_runner, "dummy_prog", ["--flag", "val"]), 0)
        self.assertEqual(sys.argv, original_argv)

        def sys_exit_int():
            raise SystemExit(2)

        self.assertEqual(inprocess.run_inprocess(sys_exit_int, "dummy_prog"), 2)
        self.assertEqual(sys.argv, original_argv)

        def sys_exit_msg():
            raise SystemExit("boom error")

        stderr_buf = io.StringIO()
        with contextlib.redirect_stderr(stderr_buf):
            code = inprocess.run_inprocess(sys_exit_msg, "dummy_prog")
        self.assertEqual(code, 1)
        self.assertIn("boom error", stderr_buf.getvalue())
        self.assertEqual(sys.argv, original_argv)

    def test_refresh_runtime_path_bindings_propagates_to_loaded_modules(self):
        with tempfile.TemporaryDirectory() as tmp:
            custom_dl = str(Path(tmp) / "CustomDL")
            fake_mod_name = "features._test_dummy_paths_consumer"
            fake_mod = types.ModuleType(fake_mod_name)
            fake_mod.DEFAULT_DOWNLOAD_DIR = cfg_paths.DEFAULT_DOWNLOAD_DIR
            sys.modules[fake_mod_name] = fake_mod
            try:
                with patch.dict(os.environ, {"MOD_DOWNLOADS_DIR": custom_dl}):
                    inprocess.refresh_runtime_path_bindings()
                    self.assertEqual(fake_mod.DEFAULT_DOWNLOAD_DIR, custom_dl)
                    self.assertEqual(cfg_paths.DEFAULT_DOWNLOAD_DIR, custom_dl)
            finally:
                sys.modules.pop(fake_mod_name, None)
                inprocess.refresh_runtime_path_bindings()

    def test_all_registry_loaders_import_and_return_callables(self):
        expected_keys = {
            "sync_to_gdrive",
            "setup_config_cli",
            "lock_keyboard",
            "system_print_feature_description",
            "doctor",
        }
        self.assertTrue(expected_keys.issubset(FEATURE_LOADERS.keys()))
        for key, loader in FEATURE_LOADERS.items():
            fn = loader()
            self.assertTrue(callable(fn), msg=f"Loader '{key}' returned non-callable: {fn!r}")


class TestPackagedVisibilityAndGuards(unittest.TestCase):
    def test_interactive_and_help_filters_hide_packaged_excluded_actions(self):
        with patch.dict(os.environ, {"MOD_PACKAGED_MODE": "1"}):
            action_map = interactive_cli.get_type_action_map()
            self.assertEqual(action_map["git"], ["dl-file", "dl-folder"])

            buf_ls = io.StringIO()
            with contextlib.redirect_stdout(buf_ls):
                rc_ls = inprocess.run_inprocess(lambda: list_features.list_features(["-k", "git"]), "ls")
            self.assertEqual(rc_ls, 0)
            ls_out = buf_ls.getvalue()
            git_lines = [line for line in ls_out.splitlines() if "• git" in line and "│" in line]
            self.assertEqual(len(git_lines), 1)
            self.assertIn("dl-file, dl-folder", git_lines[0])
            self.assertNotIn("stash", ls_out)
            self.assertNotIn("remote", ls_out)
            self.assertIn("git-commit", ls_out)

            buf_seek = io.StringIO()
            with contextlib.redirect_stdout(buf_seek):
                rc_seek = inprocess.run_inprocess(lambda: seek_features.seek_features("stash"), "seek")
            self.assertEqual(rc_seek, 0)
            self.assertIn("Không tìm thấy", buf_seek.getvalue())

            buf_info = io.StringIO()
            with contextlib.redirect_stdout(buf_info):
                rc_info = inprocess.run_inprocess(lambda: pfd.print_feature_description("compress", None), "info")
            self.assertEqual(rc_info, 0)
            info_out = buf_info.getvalue()
            self.assertIn("compress folder", info_out)
            self.assertNotIn("mod compress [output_path]", info_out)

    def test_dispatcher_and_compress_reject_excluded_commands_in_packaged_mode(self):
        with patch.dict(os.environ, {"MOD_PACKAGED_MODE": "1"}):
            with self.assertRaises(MissingActionError):
                mod_main.dispatch_command(["compress"])

            out_buf2 = io.StringIO()
            with contextlib.redirect_stdout(out_buf2), self.assertRaises(SystemExit) as cm_direct:
                with patch.object(sys, "argv", ["compress"]):
                    compress_project.main()
            self.assertEqual(cm_direct.exception.code, 1)
            self.assertIn("folder", out_buf2.getvalue())

            for blocked_git in ("stash", "drop", "commit", "remote"):
                with self.assertRaises(InvalidActionError):
                    mod_main.dispatch_command(["git", blocked_git])

            out_buf3 = io.StringIO()
            with contextlib.redirect_stdout(out_buf3):
                rc_info = inprocess.run_inprocess(
                    lambda: mod_main.dispatch_command(["compress", "folder"], info_flag=True),
                    "mod",
                )
            self.assertEqual(rc_info, 0)
            self.assertIn("compress folder", out_buf3.getvalue())


class TestLockKeyboardFrozenWorkerSpawn(unittest.TestCase):
    def test_spawn_detached_worker_uses_modw_when_present_in_frozen_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp)
            mod_exe = app_dir / "mod.exe"
            modw_exe = app_dir / "modw.exe"
            mod_exe.write_bytes(b"")
            modw_exe.write_bytes(b"")

            with patch.object(sys, "frozen", True, create=True), patch.object(
                sys, "executable", str(mod_exe)
            ), patch("features.lock_keyboard.lock_keyboard.subprocess.Popen") as mock_popen:
                lk._spawn_detached_worker(123)
                mock_popen.assert_called_once()
                cmd = mock_popen.call_args.args[0]
                self.assertEqual(cmd, [str(modw_exe.resolve()), "--internal-lock-worker", "--timeout", "123"])

    def test_spawn_detached_worker_falls_back_to_sys_executable_when_modw_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp)
            mod_exe = app_dir / "mod.exe"
            mod_exe.write_bytes(b"")

            with patch.object(sys, "frozen", True, create=True), patch.object(
                sys, "executable", str(mod_exe)
            ), patch("features.lock_keyboard.lock_keyboard.subprocess.Popen") as mock_popen:
                lk._spawn_detached_worker(456)
                mock_popen.assert_called_once()
                cmd = mock_popen.call_args.args[0]
                self.assertEqual(cmd, [str(mod_exe.resolve()), "--internal-lock-worker", "--timeout", "456"])


if __name__ == "__main__":
    unittest.main()
