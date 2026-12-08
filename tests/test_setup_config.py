"""Automated unit tests cho Phase 1: `app_paths`, `setup_config`, `setup_config_cli`."""

import importlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from configs import app_paths, setup_config
from features import setup_config_cli


class TestAppPathsAndSetupConfig(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self._old_env = os.environ.get("MOD_DATA_DIR")
        os.environ["MOD_DATA_DIR"] = str(self.tmp_dir)

    def tearDown(self):
        if self._old_env is None:
            os.environ.pop("MOD_DATA_DIR", None)
        else:
            os.environ["MOD_DATA_DIR"] = self._old_env
        self._tmp.cleanup()

    def test_builtin_defaults_contain_no_personal_hardcoded_paths(self):
        defaults = setup_config.get_builtin_defaults()
        serialized = json.dumps(defaults).lower()
        self.assertNotIn("users/dell", serialized)
        self.assertNotIn("users\\dell", serialized)
        self.assertNotIn("d:/d-documents", serialized)
        self.assertNotIn("d:/d-appdata", serialized)

    def test_load_auto_creates_setup_config_json(self):
        cfg_file = app_paths.get_setup_config_path()
        self.assertFalse(cfg_file.exists())

        payload = setup_config.load_setup_config(auto_create=True)
        self.assertTrue(cfg_file.is_file())
        self.assertEqual(payload["schema_version"], setup_config.SCHEMA_VERSION)
        self.assertIn("skills_dir", payload["paths"])

    def test_resolution_priority_and_derived_paths(self):
        payload = setup_config.load_setup_config(auto_create=True)
        payload["paths"]["testing_dir"] = str(self.tmp_dir / "TestingRoot")
        payload["paths"]["workspaces_dir"] = str(self.tmp_dir / "WSRoot")
        setup_config.save_setup_config(payload)

        with patch.dict(os.environ, {"MOD_DOWNLOADS_DIR": str(self.tmp_dir / "EnvDl")}):
            effective, sources = setup_config.resolve_all_effective_paths()

        self.assertEqual(effective["downloads_dir"], str(self.tmp_dir / "EnvDl"))
        self.assertEqual(sources["downloads_dir"], "env")
        self.assertEqual(effective["testing_js_ts_dir"], str(Path(payload["paths"]["testing_dir"]) / "js-ts"))
        self.assertEqual(sources["testing_js_ts_dir"], "derived")
        self.assertEqual(effective["vscode_main_ws_dir"], str(Path(payload["paths"]["workspaces_dir"]) / "main-ws"))
        self.assertEqual(sources["vscode_main_ws_dir"], "derived")
        self.assertEqual(effective["skills_dir"], "")
        self.assertEqual(sources["skills_dir"], "unset")

    def test_frozen_bundle_root_uses_meipass(self):
        fake_meipass = str(self.tmp_dir / "_internal")
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "_MEIPASS", fake_meipass, create=True):
            self.assertTrue(app_paths.is_frozen())
            self.assertEqual(app_paths.get_bundle_root(), Path(fake_meipass).resolve())

    def test_note_resolution_copies_for_edit_without_mutating_bundle(self):
        bundle_contents = self.tmp_dir / "bundle_contents"
        bundle_contents.mkdir(parents=True)
        bundle_note = bundle_contents / "note.txt"
        bundle_note.write_text("# sample note\n", encoding="utf-8")

        read_path = app_paths.resolve_note_file_path(bundle_contents, for_edit=False)
        self.assertEqual(read_path, bundle_note)

        edit_path = app_paths.resolve_note_file_path(bundle_contents, for_edit=True)
        self.assertEqual(edit_path, self.tmp_dir / "note.txt")
        self.assertTrue(edit_path.is_file())
        self.assertEqual(edit_path.read_text(encoding="utf-8"), "# sample note\n")

    def test_cli_set_unset_reset_and_show(self):
        rc = setup_config_cli.main(["set", "SKILLS_FOLDER_PATH", str(self.tmp_dir / "MySkills")])
        self.assertEqual(rc, 0)
        eff, _ = setup_config.resolve_all_effective_paths()
        self.assertEqual(eff["skills_dir"], os.path.normpath(str(self.tmp_dir / "MySkills")))

        self.assertEqual(setup_config_cli.main(["show", "-k", "skills"]), 0)
        self.assertEqual(setup_config_cli.main(["unset", "skills_dir"]), 0)
        eff_after, _ = setup_config.resolve_all_effective_paths()
        self.assertEqual(eff_after["skills_dir"], "")

        self.assertEqual(setup_config_cli.main(["reset", "--yes"]), 0)
        self.assertEqual(setup_config_cli.main(["path"]), 0)

    def test_paths_module_reload_respects_mod_data_dir(self):
        from configs import paths

        setup_config_cli.main(["set", "skills_dir", str(self.tmp_dir / "ReloadedSkills")])
        reloaded = importlib.reload(paths)
        self.assertEqual(reloaded.SKILLS_FOLDER_PATH, os.path.normpath(str(self.tmp_dir / "ReloadedSkills")))
        self.assertEqual(Path(reloaded.USER_DATA_DIR), self.tmp_dir.resolve())

    def test_cli_set_mkdir_and_create_flags(self):
        nested_dir = self.tmp_dir / "Nested" / "MCP"
        self.assertFalse(nested_dir.exists())

        # --mkdir tạo mới thư mục lồng nhau
        rc1 = setup_config_cli.main(["set", "mcp_dir", str(nested_dir), "--mkdir"])
        self.assertEqual(rc1, 0)
        self.assertTrue(nested_dir.is_dir())

        # --create, -m, -c đều hợp lệ và đặt cờ trước <key> cũng chạy chuẩn
        dir_create = self.tmp_dir / "CreatedSkills"
        rc2 = setup_config_cli.main(["set", "--create", "skills_dir", str(dir_create)])
        self.assertEqual(rc2, 0)
        self.assertTrue(dir_create.is_dir())

        dir_short_m = self.tmp_dir / "ShortM"
        self.assertEqual(setup_config_cli.main(["set", "testing_dir", str(dir_short_m), "-m"]), 0)
        self.assertTrue(dir_short_m.is_dir())

        dir_short_c = self.tmp_dir / "ShortC"
        self.assertEqual(setup_config_cli.main(["set", "source_files_dir", str(dir_short_c), "-c"]), 0)
        self.assertTrue(dir_short_c.is_dir())

        # Khóa tệp (unikey_path) chỉ tạo thư mục cha chứ không tạo thư mục tên UniKeyNT.exe
        fake_unikey = self.tmp_dir / "Tools" / "UniKey" / "UniKeyNT.exe"
        self.assertEqual(setup_config_cli.main(["set", "unikey_path", str(fake_unikey), "--mkdir"]), 0)
        self.assertTrue(fake_unikey.parent.is_dir())
        self.assertFalse(fake_unikey.exists())

        # Cờ lạ và trùng tên tệp phải gọi handle_cli_error -> SystemExit(1)
        with patch("sys.stdout", new_callable=lambda: open(os.devnull, "w", encoding="utf-8")):
            with self.assertRaises(SystemExit) as cm_flag:
                setup_config_cli.main(["set", "mcp_dir", str(nested_dir), "--unknown"])
            self.assertEqual(cm_flag.exception.code, 1)

            existing_file = self.tmp_dir / "not_a_dir.txt"
            existing_file.write_text("x", encoding="utf-8")
            with self.assertRaises(SystemExit) as cm_file:
                setup_config_cli.main(["set", "mcp_dir", str(existing_file), "--mkdir"])
            self.assertEqual(cm_file.exception.code, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
