from dataclasses import FrozenInstanceError
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src"
SCRIPTS_ROOT = REPO_ROOT / "scripts"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))
if str(SCRIPTS_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_ROOT))

from configs import commands as catalog
from features.monitor import schema as mon_schema
from features.registry import FEATURE_LOADERS
import sync_command_docs
from utils import command_handlers, desktop_ops, errors, interactive_cli, process_exec


class TestDeclarativeCommandCatalog(unittest.TestCase):
    """Kiểm thử 8.1 & 8.2: SSOT catalog, tính bất biến, handler registry và main.py mỏng."""

    def test_main_py_is_thin_and_keeps_compat_exports(self):
        main_lines = (SRC_ROOT / "main.py").read_text(encoding="utf-8").splitlines()
        self.assertLessEqual(len(main_lines), 250, f"src/main.py too large: {len(main_lines)} lines")
        import main as mod_main

        self.assertIs(mod_main.dispatch_command, command_handlers.dispatch_command)
        self.assertEqual(len(FEATURE_LOADERS), 61)

    def test_catalog_validation_passes_against_real_loaders_and_handlers(self):
        errs = catalog.validate_command_catalog(
            known_loaders=FEATURE_LOADERS.keys(),
            registered_handlers=command_handlers.COMMAND_HANDLERS.keys(),
        )
        self.assertEqual(errs, [])
        self.assertEqual(set(command_handlers.COMMAND_HANDLERS.keys()), {s.handler_key for s in catalog.COMMANDS})
        for key, fn in command_handlers.COMMAND_HANDLERS.items():
            self.assertTrue(callable(fn), f"Handler {key!r} must be callable")
        # Đảm bảo loader references khớp thực thi (R1-A02)
        self.assertIn("open_main_ws", catalog.resolve_command_spec("code").loader_keys)
        self.assertIn("system_print_root_folder", catalog.resolve_command_spec("print").loader_keys)

    def test_catalog_specs_reject_mutable_collections_and_are_immutable(self):
        spec = catalog.COMMANDS[0]
        with self.assertRaises(FrozenInstanceError):
            spec.name = "mutated"  # type: ignore[misc]
        if spec.actions:
            with self.assertRaises(FrozenInstanceError):
                spec.actions[0].name = "mutated"  # type: ignore[misc]
        with self.assertRaises(TypeError):
            catalog.COMMANDS_BY_NAME["evil"] = spec  # type: ignore[index]
        with self.assertRaises(TypeError):
            catalog.TYPE_ACTION_MAP["evil"] = ()  # type: ignore[index]
        with self.assertRaises(TypeError):
            catalog.TYPE_DESCRIPTIONS["evil"] = "x"  # type: ignore[index]
        with self.assertRaises(TypeError):
            catalog.HISTORY_SAFE_ACTIONS["evil"] = frozenset()  # type: ignore[index]
        with self.assertRaises(TypeError):
            catalog.MONITOR_ACTION_FLAG_ALLOWLIST[("evil", "x")] = frozenset()  # type: ignore[index]

        # Constructor phải từ chối mutable dict/list/set (R1-A03)
        with self.assertRaises(TypeError):
            catalog.CommandSpec(name="x", description="d", handler_key="x", aliases=["a"])  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            catalog.CommandSpec(name="x", description="d", handler_key="x", extra_known_actions={"a"})  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            catalog.CommandSpec(name="x", description="d", handler_key="x", action_aliases={"a": "b"})  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            catalog.ActionSpec(name="a", monitor_flags={"--x"})  # type: ignore[arg-type]

    def test_consumers_derive_directly_from_ssot(self):
        self.assertEqual(tuple(errors.VALID_TYPES), catalog.VALID_TYPES)
        self.assertEqual(
            {k: tuple(v) for k, v in interactive_cli.TYPE_ACTION_MAP.items()},
            dict(catalog.TYPE_ACTION_MAP),
        )
        self.assertEqual(interactive_cli.TYPE_DESCRIPTIONS, dict(catalog.TYPE_DESCRIPTIONS))
        self.assertIs(mon_schema.NO_ACTION_TYPES, catalog.NO_ACTION_TYPES)
        self.assertIs(mon_schema.EXTRA_KNOWN_ACTIONS, catalog.EXTRA_KNOWN_ACTIONS)
        self.assertIs(mon_schema.TYPE_FLAG_ALLOWLIST, catalog.MONITOR_TYPE_FLAG_ALLOWLIST)
        self.assertIs(mon_schema.ACTION_FLAG_ALLOWLIST, catalog.MONITOR_ACTION_FLAG_ALLOWLIST)
        self.assertIs(mon_schema.VALUE_BEARING_FLAGS_BY_TYPE, catalog.MONITOR_VALUE_BEARING_FLAGS_BY_TYPE)
        self.assertIs(mon_schema.TYPE_ACTION_MAP, catalog.TYPE_ACTION_MAP)
        self.assertIs(interactive_cli._HISTORY_SAFE_GLOBAL_FLAGS, catalog.HISTORY_SAFE_GLOBAL_FLAGS)
        self.assertIs(interactive_cli._HISTORY_SENSITIVE_FLAG_NAMES, catalog.HISTORY_SENSITIVE_FLAG_NAMES)

    def test_monitor_filter_unknown_action_never_falls_back_to_type_flags(self):
        self.assertEqual(mon_schema.filter_allowed_flags("skill", "totally_unknown", ["-k", "--help"]), ("--help",))
        self.assertEqual(mon_schema.filter_allowed_flags("skill", None, ["-k", "--help"]), ("--help",))
        # R2-A06: no-action command with unknown non-None action MUST fail-closed
        self.assertEqual(mon_schema.filter_allowed_flags("doctor", "unclassified", ["--verbose", "--help"]), ("--help",))

    def test_monitor_event_deserialization_and_roundtrip_fail_closed(self):
        # R3-A06 / C17: unknown action supplied to NO_ACTION_TYPE must NOT normalize to None and unlock type flags
        known = mon_schema.MonitorEvent.from_dict(
            {"cmd_type": "git", "action": "remote", "flags": ["--open", "--evil", "--help"]}
        )
        self.assertEqual((known.cmd_type, known.action, known.flags), ("git", "remote", ("--open", "--help")))

        true_no_action = mon_schema.MonitorEvent.from_dict(
            {"cmd_type": "doctor", "action": None, "flags": ["--verbose", "--help", "--evil"]}
        )
        self.assertEqual((true_no_action.cmd_type, true_no_action.action, true_no_action.flags), ("doctor", None, ("--verbose", "--help")))

        unknown_on_no_action = mon_schema.MonitorEvent.from_dict(
            {"cmd_type": "doctor", "action": "unclassified", "flags": ["--verbose", "--help"]}
        )
        self.assertEqual(unknown_on_no_action.cmd_type, "doctor")
        self.assertEqual(unknown_on_no_action.action, "<unknown>")
        self.assertEqual(unknown_on_no_action.flags, ("--help",))

        # Payload round-trip preserves fail-closed unknown marker and never leaks raw action
        encoded = mon_schema.encode_worker_payload("dummy.db", unknown_on_no_action)
        _, decoded = mon_schema.decode_worker_payload(encoded)
        self.assertEqual((decoded.cmd_type, decoded.action, decoded.flags), ("doctor", "<unknown>", ("--help",)))

        # Unknown action on __root__ and on normal action command, plus unknown type
        root_unknown = mon_schema.MonitorEvent.from_dict(
            {"cmd_type": "__root__", "action": "raw_secret", "flags": ["--verbose", "--help"]}
        )
        self.assertEqual((root_unknown.cmd_type, root_unknown.action, root_unknown.flags), ("__root__", "<unknown>", ("--help",)))

        skill_unknown = mon_schema.MonitorEvent.from_dict(
            {"cmd_type": "skill", "action": "raw_secret", "flags": ["-k", "--help"]}
        )
        self.assertEqual((skill_unknown.cmd_type, skill_unknown.action, skill_unknown.flags), ("skill", "<unknown>", ("--help",)))

        unknown_type = mon_schema.MonitorEvent.from_dict(
            {"cmd_type": "secret_type", "action": "raw_secret", "flags": ["--open", "--help"]}
        )
        self.assertEqual((unknown_type.cmd_type, unknown_type.action, unknown_type.flags), ("<unknown_type>", None, ("--help",)))

        # build_monitor_event parity checks
        b_known = mon_schema.build_monitor_event(["git", "remote", "--open", "--evil"])
        self.assertEqual((b_known.cmd_type, b_known.action, b_known.flags), ("git", "remote", ("--open",)))
        b_no_act = mon_schema.build_monitor_event(["doctor", "--verbose"])
        self.assertEqual((b_no_act.cmd_type, b_no_act.action, b_no_act.flags), ("doctor", None, ("--verbose",)))
        # `-k` is value-bearing on `skill`, so place `--help` before `-k <val>` to assert unknown-action filtering
        b_unk_act = mon_schema.build_monitor_event(["skill", "not-real", "--help", "-k", "secretval"])
        self.assertEqual((b_unk_act.cmd_type, b_unk_act.action, b_unk_act.flags), ("skill", "<unknown>", ("--help",)))
        b_unk_type = mon_schema.build_monitor_event(["nope-cmd", "arg", "--help"])
        self.assertEqual((b_unk_type.cmd_type, b_unk_type.action, b_unk_type.flags), ("<unknown_type>", None, ("--help",)))

    def test_all_catalog_action_aliases_route_via_ssot_and_reject_when_removed(self):
        # R3-A01 & R3-A02 / C7: verify ALL action_aliases in catalog map to same handler/loader as canonical action
        expected_calls = {
            "open": {
                "mcps": ("explorer", None),
                "skill": ("explorer", None),
                "src-file": ("explorer", None),
                "source-files": ("explorer", None),
                "source-file": ("explorer", None),
                "ls": ("run_feature", "manage_open_aliases"),
                "aliases": ("run_feature", "manage_open_aliases"),
                "remove": ("run_feature", "manage_open_aliases"),
                "del": ("run_feature", "manage_open_aliases"),
            },
            "edit": {
                "clau-mcp-conf": ("run_feature", "mcp_open_config"),
            },
            "file": {
                "open-source": ("explorer", None),
            },
            "gdrive": {
                "link": ("run_feature", "sync_to_gdrive"),
                "ls": ("run_feature", "sync_to_gdrive"),
            },
            "git": {
                "dld-file": ("run_feature", "git_download"),
                "download-file": ("run_feature", "git_download"),
                "dld-folder": ("run_feature", "git_download"),
                "download-folder": ("run_feature", "git_download"),
                "stashes": ("run_feature", "git_stash"),
                "drop-stash": ("run_feature", "git_stash"),
            },
            "skill": {
                "rm": ("run_feature", "skill_remove"),
                "off-invo": ("run_feature", "skill_invocation"),
                "on-invo": ("run_feature", "skill_invocation"),
                "ls": ("run_feature", "skill_list"),
                "list-prj": ("run_feature", "skill_list"),
                "ls-prj": ("run_feature", "skill_list"),
                "ls-project": ("run_feature", "skill_list"),
                "prj": ("run_feature", "skill_set"),
                "p": ("run_feature", "skill_set"),
                "search": ("run_feature", "skill_list"),
                "commit": ("run_feature", "skill_git_commit"),
            },
        }
        for spec in catalog.COMMANDS:
            if not spec.action_aliases:
                continue
            self.assertIn(spec.name, expected_calls, f"Missing alias test table for {spec.name}")
            self.assertEqual(set(spec.action_aliases.keys()), set(expected_calls[spec.name].keys()))
            for alias, canonical in spec.action_aliases.items():
                mode, target = expected_calls[spec.name][alias]
                if mode == "run_feature":
                    with patch.object(command_handlers, "run_feature", return_value=0) as mock_rf:
                        with self.assertRaises(SystemExit) as cm_a:
                            command_handlers.dispatch_command([spec.name, alias, "arg1"])
                        self.assertEqual(cm_a.exception.code, 0)
                        alias_loader = mock_rf.call_args.args[0]
                    with patch.object(command_handlers, "run_feature", return_value=0) as mock_rf2:
                        with self.assertRaises(SystemExit) as cm_c:
                            command_handlers.dispatch_command([spec.name, canonical, "arg1"])
                        self.assertEqual(cm_c.exception.code, 0)
                        canon_loader = mock_rf2.call_args.args[0]
                    self.assertEqual(alias_loader, target)
                    self.assertEqual(alias_loader, canon_loader)
                else:
                    with patch.object(desktop_ops, "open_in_file_explorer", side_effect=SystemExit(0)) as mock_exp:
                        with self.assertRaises(SystemExit) as cm_a:
                            command_handlers.dispatch_command([spec.name, alias])
                        self.assertEqual(cm_a.exception.code, 0)
                        alias_target = mock_exp.call_args.args[0]
                    with patch.object(desktop_ops, "open_in_file_explorer", side_effect=SystemExit(0)) as mock_exp2:
                        with self.assertRaises(SystemExit) as cm_c:
                            command_handlers.dispatch_command([spec.name, canonical])
                        self.assertEqual(cm_c.exception.code, 0)
                        canon_target = mock_exp2.call_args.args[0]
                    self.assertEqual(alias_target, canon_target)

        # Negative test: removing an alias from CommandSpec.action_aliases stops dispatcher from accepting it as built-in
        from dataclasses import replace

        open_spec = catalog.resolve_command_spec("open")
        open_no_aliases = replace(
            open_spec,
            action_aliases=catalog.MappingProxyType({k: v for k, v in open_spec.action_aliases.items() if k != "aliases"}),
            extra_known_actions=open_spec.extra_known_actions - {"aliases"},
        )
        with patch.object(command_handlers, "run_feature", return_value=0) as mock_rf, patch.object(
            command_handlers.cfg_paths, "OPEN_ALIASES_FILE_PATH", str(Path(tempfile.gettempdir()) / "nonexistent-open-aliases.json")
        ):
            with self.assertRaises(errors.InvalidActionError):
                command_handlers._handle_open(open_no_aliases, "aliases", [], ["open", "aliases"])
            mock_rf.assert_not_called()

        edit_spec = catalog.resolve_command_spec("edit")
        edit_no_alias = replace(edit_spec, action_aliases=catalog.MappingProxyType({}), extra_known_actions=frozenset())
        with self.assertRaises(errors.InvalidActionError):
            command_handlers._handle_edit(edit_no_alias, "clau-mcp-conf", [], ["edit", "clau-mcp-conf"])

        file_spec = catalog.resolve_command_spec("file")
        file_no_alias = replace(file_spec, action_aliases=catalog.MappingProxyType({}), extra_known_actions=frozenset())
        with self.assertRaises(errors.InvalidActionError):
            command_handlers._handle_file(file_no_alias, "open-source", [], ["file", "open-source"])

        # History flag strictness: --strict/--verbose belong ONLY to doctor, not list/ls/paths/keep/aroidkeep
        self.assertTrue(interactive_cli.is_safe_history_command("doctor --verbose"))
        self.assertTrue(interactive_cli.is_safe_history_command("doctor --strict"))
        for cmd in ("paths --verbose", "list --strict", "ls --verbose", "keep --strict", "aroidkeep --verbose"):
            self.assertFalse(interactive_cli.is_safe_history_command(cmd), f"Unexpected history flag allowed: {cmd}")

    def test_packaged_help_filters_dev_only_types_and_actions(self):
        from features.system import _print_content

        raw_help = (REPO_ROOT / "src" / "contents" / "help.txt").read_text(encoding="utf-8")
        filtered = _print_content._filter_help_for_packaged_mode(raw_help)
        # Dev-only types must not appear in generated index or headings
        idx_start = filtered.index(_print_content._HELP_BEGIN)
        idx_text = filtered[idx_start:]
        for dev_type in ("package", "publish", "production"):
            self.assertNotIn(f"\n  {dev_type:<15}", idx_text)
            self.assertNotIn(f"\n## {dev_type}:", filtered)
        git_idx_line = next(l for l in idx_text.splitlines() if l.strip().startswith("git "))
        self.assertIn("dl-file", git_idx_line)
        self.assertIn("dl-folder", git_idx_line)
        for dev_act in ("commit", "drop", "remote", "stash", "drop-stash", "stashes"):
            self.assertNotIn(dev_act, git_idx_line)
        self.assertIn("compress        [required_action] : folder, init-ignore", idx_text)
        self.assertIn("doctor", idx_text)

    def test_history_classifier_ignores_mutation_of_public_compatibility_dict(self):
        # R2-A06: sửa public mutable dict không được mở rộng authoritative history allowlist
        orig = list(interactive_cli.TYPE_ACTION_MAP["proxy"])
        try:
            self.assertFalse(interactive_cli.is_safe_history_command("proxy synthetic_unclassified --info"))
            interactive_cli.TYPE_ACTION_MAP["proxy"].append("synthetic_unclassified")
            self.assertFalse(interactive_cli.is_safe_history_command("proxy synthetic_unclassified --info"))
        finally:
            interactive_cli.TYPE_ACTION_MAP["proxy"] = orig

    def test_defensive_immutable_copy_and_extra_validator_invariants(self):
        # R2-A03: mutating backing dict passed inside MappingProxyType must NOT mutate CommandSpec
        backing_aa = {"a": "run"}
        backing_mf = {"run": frozenset({"--x"})}
        spec = catalog.CommandSpec(
            name="demo",
            description="d",
            handler_key="demo",
            actions=(catalog.ActionSpec(name="run"),),
            action_aliases=catalog.MappingProxyType(backing_aa),
            monitor_extra_action_flags=catalog.MappingProxyType(backing_mf),
        )
        backing_aa["evil"] = "run"
        backing_mf["evil"] = frozenset({"--y"})
        self.assertNotIn("evil", spec.action_aliases)
        self.assertNotIn("evil", spec.monitor_extra_action_flags)

        # Validator catches unknown packaged_excluded_extra_actions, non-canonical extra_known_actions, empty required_action
        bad_spec = (
            catalog.CommandSpec(
                name="bad",
                description="d",
                handler_key="bad",
                invocation_mode="required_action",
                extra_known_actions=frozenset({"Bad Name"}),
                packaged_excluded_extra_actions=frozenset({"ghost"}),
            ),
        )
        errs = catalog.validate_command_catalog(bad_spec)
        self.assertTrue(any("required_action" in e for e in errs))
        self.assertTrue(any("extra_known_actions" in e for e in errs))
        self.assertTrue(any("packaged_excluded_extra_actions" in e for e in errs))
        self.assertTrue(catalog.resolve_command_spec("compress").packaged_requires_action)

    @unittest.skipUnless(sys.platform.startswith("win"), "Windows explorer trust boundary test")
    def test_explorer_ignores_synthetic_executable_in_cwd_and_path(self):
        # R2-A01: explorer.exe phải phân giải từ %SystemRoot%, không bao giờ từ CWD hay PATH giả
        with tempfile.TemporaryDirectory() as tmp:
            fake_explorer = Path(tmp) / "explorer.exe"
            fake_explorer.write_bytes(b"MZ_FAKE")
            old_cwd = os.getcwd()
            try:
                os.chdir(tmp)
                with patch.dict(os.environ, {"PATH": tmp}):
                    resolved = process_exec.resolve_executable("explorer.exe")
                self.assertIsNotNone(resolved)
                self.assertNotEqual(Path(resolved).resolve(), fake_explorer.resolve())
                self.assertTrue(resolved.lower().endswith(r"\windows\explorer.exe"))
            finally:
                os.chdir(old_cwd)

    def test_alias_resolution_and_negative_validation_cases(self):
        self.assertEqual(catalog.resolve_command_spec("path").name, "paths")
        self.assertIsNone(catalog.resolve_command_spec("nonexistent-command"))

        dup = (
            catalog.CommandSpec(name="alpha", description="a", handler_key="alpha"),
            catalog.CommandSpec(name="alpha", description="b", handler_key="alpha"),
        )
        self.assertTrue(any("Duplicate canonical" in e for e in catalog.validate_command_catalog(dup)))

        bad_alias_ws = (
            catalog.CommandSpec(name="alpha", aliases=("", " Bad", "UP"), description="a", handler_key="alpha"),
        )
        ws_errs = catalog.validate_command_catalog(bad_alias_ws)
        self.assertEqual(len([e for e in ws_errs if "Invalid command alias" in e]), 3)

        bad_act_upper = (
            catalog.CommandSpec(
                name="alpha",
                description="a",
                handler_key="alpha",
                actions=(catalog.ActionSpec(name="Run"),),
            ),
        )
        self.assertTrue(any("Invalid action name" in e for e in catalog.validate_command_catalog(bad_act_upper)))

        bad_extra_sec = (
            catalog.CommandSpec(
                name="alpha",
                description="a",
                handler_key="alpha",
                history_safe_extra_actions=frozenset({"ghost"}),
                monitor_extra_action_flags=catalog.MappingProxyType({"ghost2": frozenset({"--x"})}),
            ),
        )
        sec_errs = catalog.validate_command_catalog(bad_extra_sec)
        self.assertTrue(any("history_safe_extra_actions" in e for e in sec_errs))
        self.assertTrue(any("monitor_extra_action_flags" in e for e in sec_errs))

        alias_hit_canon = (
            catalog.CommandSpec(name="alpha", description="a", handler_key="alpha"),
            catalog.CommandSpec(name="beta", aliases=("alpha",), description="b", handler_key="beta"),
        )
        self.assertTrue(any("Alias collision" in e for e in catalog.validate_command_catalog(alias_hit_canon)))

        bad_loader = (
            catalog.CommandSpec(name="alpha", description="a", handler_key="alpha", loader_keys=("missing_loader",)),
        )
        self.assertTrue(any("Unknown loader_key" in e for e in catalog.validate_command_catalog(bad_loader, known_loaders=())))

        bad_handlers = (catalog.CommandSpec(name="alpha", description="a", handler_key="alpha"),)
        h_errs = catalog.validate_command_catalog(bad_handlers, registered_handlers=("extra_handler",))
        self.assertTrue(any("Missing handler" in e for e in h_errs))
        self.assertTrue(any("Extra unregistered handler" in e for e in h_errs))

    def test_print_dir_matches_baseline_src_directory_and_dispatcher_table(self):
        # R1-A06 / C14: `mod print dir` phải in thư mục `src/` (baseline main.py dir), không phải PROJECT_ROOT
        buf = io.StringIO()
        with patch("sys.stdout", buf):
            with self.assertRaises(SystemExit) as cm:
                command_handlers.dispatch_command(["print", "dir"])
        self.assertEqual(cm.exception.code, 0)
        self.assertEqual(Path(buf.getvalue().strip()).resolve(), SRC_ROOT.resolve())

        # Table-driven dispatcher parity checks
        cases = [
            (["path"], "print_paths", []),
            (["ls"], "list_features", []),
            (["skill", "rm", "demo"], "skill_remove", ["rm", "demo"]),
            (["doctor", "--verbose"], "doctor", ["--verbose"]),
            (["git", "remote", "--open"], "system_git", ["remote", "--open"]),
        ]
        for argv, expected_loader, expected_args in cases:
            with patch.object(command_handlers, "run_feature", return_value=0) as mock_run:
                with self.assertRaises(SystemExit) as exc:
                    command_handlers.dispatch_command(argv)
                self.assertEqual(exc.exception.code, 0)
                mock_run.assert_called_once()
                self.assertEqual(mock_run.call_args.args[0], expected_loader)
                self.assertEqual(mock_run.call_args.args[1], expected_args)

    def test_desktop_ops_trusted_executable_boundaries(self):
        # Missing trusted rundll32 / notepad must raise ModCLIError instead of unverified fallback
        with patch.object(desktop_ops, "resolve_executable", return_value=None):
            with self.assertRaises(errors.ModCLIError):
                desktop_ops.open_environment_variables_panel()
            with self.assertRaises(errors.ModCLIError):
                desktop_ops.open_note_in_notepad()

        with tempfile.TemporaryDirectory() as tmp:
            unicode_dir = Path(tmp) / "thư mục tiếng Việt"
            unicode_dir.mkdir()
            with patch.object(desktop_ops, "resolve_executable", return_value=r"C:\Windows\explorer.exe"), patch.object(
                desktop_ops.subprocess, "Popen"
            ) as mock_popen:
                with self.assertRaises(SystemExit) as cm:
                    desktop_ops.open_in_file_explorer(unicode_dir)
                self.assertEqual(cm.exception.code, 0)
                mock_popen.assert_called_once_with([r"C:\Windows\explorer.exe", str(unicode_dir.resolve())], shell=False)

    def test_monitor_disabled_fast_path_three_states(self):
        with tempfile.TemporaryDirectory() as tmp:
            # 1. No config file
            code1 = (
                f"import sys; sys.path.insert(0, {str(SRC_ROOT)!r}); "
                "import main; "
                "assert main._is_monitor_enabled_fast() is False; "
                "loaded = [m for m in sys.modules if m.startswith('features.monitor')]; "
                "assert loaded == [], f'Unexpected eager import: {loaded}'"
            )
            env = {**os.environ, "MOD_DATA_DIR": tmp}
            p1 = subprocess.run([sys.executable, "-c", code1], env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(p1.returncode, 0, f"stderr={p1.stderr}")

            # 2. enabled=false
            (Path(tmp) / "monitor-config.json").write_text(
                json.dumps({"enabled": False, "db_path": str(Path(tmp) / "m.db")}),
                encoding="utf-8",
            )
            p2 = subprocess.run([sys.executable, "-c", code1], env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(p2.returncode, 0, f"stderr={p2.stderr}")

            # 3. enabled=true
            (Path(tmp) / "monitor-config.json").write_text(
                json.dumps({"enabled": True, "db_path": str(Path(tmp) / "m.db")}),
                encoding="utf-8",
            )
            code3 = (
                f"import sys; sys.path.insert(0, {str(SRC_ROOT)!r}); "
                "import main; "
                "assert main._is_monitor_enabled_fast() is True"
            )
            p3 = subprocess.run([sys.executable, "-c", code3], env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(p3.returncode, 0, f"stderr={p3.stderr}")


class TestSyncCommandDocs(unittest.TestCase):
    """Kiểm thử script đồng bộ & phát hiện drift (read-only --check / idempotent --write)."""

    def test_real_repo_has_zero_drift(self):
        errs = sync_command_docs.run_sync(write=False, repo_root=REPO_ROOT)
        self.assertEqual(errs, [], f"Docs/metadata drift detected: {errs}")

    def test_write_is_idempotent_and_check_detects_readme_arch_yaml_and_marker_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_root = Path(tmp)
            shutil.copy2(REPO_ROOT / "README.md", fake_root / "README.md")
            shutil.copy2(REPO_ROOT / "ARCHITECTURE.md", fake_root / "ARCHITECTURE.md")
            (fake_root / "src" / "contents").mkdir(parents=True)
            shutil.copy2(REPO_ROOT / "src" / "main.py", fake_root / "src" / "main.py")
            shutil.copy2(REPO_ROOT / "src" / "contents" / "help.txt", fake_root / "src" / "contents" / "help.txt")
            shutil.copy2(REPO_ROOT / "src" / "contents" / "app_features.yml", fake_root / "src" / "contents" / "app_features.yml")
            (fake_root / "tests").mkdir()
            for p in (REPO_ROOT / "tests").glob("test_*.py"):
                shutil.copy2(p, fake_root / "tests" / p.name)

            # --write chạy 2 lần phải cho kết quả giống hệt (idempotent)
            self.assertEqual(sync_command_docs.run_sync(write=True, repo_root=fake_root), [])
            first = (fake_root / "README.md").read_text(encoding="utf-8")
            self.assertEqual(sync_command_docs.run_sync(write=True, repo_root=fake_root), [])
            second = (fake_root / "README.md").read_text(encoding="utf-8")
            self.assertEqual(first, second)

            # README drift inside generated block (check must NOT rewrite)
            drifted = first.replace("| `git` |", "| `git_drifted` |", 1)
            self.assertNotEqual(drifted, first)
            (fake_root / "README.md").write_text(drifted, encoding="utf-8")
            errs = sync_command_docs.run_sync(write=False, repo_root=fake_root)
            self.assertTrue(any("README.md" in e for e in errs))
            self.assertEqual((fake_root / "README.md").read_text(encoding="utf-8"), drifted)

            # Duplicate markers
            (fake_root / "README.md").write_text(first + "\n" + sync_command_docs.README_BEGIN + "\n", encoding="utf-8")
            dup_errs = sync_command_docs.run_sync(write=False, repo_root=fake_root)
            self.assertTrue(any("duplicate managed markers" in e for e in dup_errs))
            (fake_root / "README.md").write_text(first, encoding="utf-8")

            # Reversed markers (R2-A05)
            rev = sync_command_docs.README_END + "\nfoo\n" + sync_command_docs.README_BEGIN
            (fake_root / "README.md").write_text(rev, encoding="utf-8")
            rev_errs = sync_command_docs.run_sync(write=False, repo_root=fake_root)
            self.assertTrue(any("reversed managed markers" in e for e in rev_errs))
            (fake_root / "README.md").write_text(first, encoding="utf-8")

            # YAML extra unknown type + duplicate action id inside known type + empty actions + wrong type prefix (R2-A04)
            import yaml

            yaml_path = fake_root / "src" / "contents" / "app_features.yml"
            orig_yaml = yaml_path.read_text(encoding="utf-8")

            # Case A: unknown type
            y_a = yaml.safe_load(orig_yaml)
            y_a["mod_tool"]["types"].append({"name": "rogue_type", "actions": [{"id": "x", "command": "mod rogue x"}]})
            yaml_path.write_text(sync_command_docs.render_yaml_header_block() + "\n" + yaml.safe_dump(y_a, allow_unicode=True, sort_keys=False), encoding="utf-8")
            self.assertTrue(any("rogue_type" in e for e in sync_command_docs.run_sync(write=False, repo_root=fake_root)))

            # Case B: duplicate action ID inside KNOWN type ('git')
            y_b = yaml.safe_load(orig_yaml)
            git_entry = next(e for e in y_b["mod_tool"]["types"] if e.get("name") == "git")
            git_entry["actions"].append(dict(git_entry["actions"][0]))
            yaml_path.write_text(sync_command_docs.render_yaml_header_block() + "\n" + yaml.safe_dump(y_b, allow_unicode=True, sort_keys=False), encoding="utf-8")
            self.assertTrue(any("duplicate action id" in e for e in sync_command_docs.run_sync(write=False, repo_root=fake_root)))

            # Case C: all actions emptied for commands with actions
            y_c = yaml.safe_load(orig_yaml)
            for e in y_c["mod_tool"]["types"]:
                e["actions"] = []
            yaml_path.write_text(sync_command_docs.render_yaml_header_block() + "\n" + yaml.safe_dump(y_c, allow_unicode=True, sort_keys=False), encoding="utf-8")
            self.assertTrue(any("empty actions list" in e for e in sync_command_docs.run_sync(write=False, repo_root=fake_root)))

            # Case D: all action commands target wrong command type
            y_d = yaml.safe_load(orig_yaml)
            for e in y_d["mod_tool"]["types"]:
                if e.get("name") == "git":
                    e["actions"] = [{"id": "BAD 1", "command": "mod doctor --wrong"}]
            yaml_path.write_text(sync_command_docs.render_yaml_header_block() + "\n" + yaml.safe_dump(y_d, allow_unicode=True, sort_keys=False), encoding="utf-8")
            self.assertTrue(any("targets wrong command type" in e for e in sync_command_docs.run_sync(write=False, repo_root=fake_root)))

            # R3-A05 Case E: keeping only ONE valid canonical action in multi-action command ('git') with SAME fingerprint MUST fail
            y_e = yaml.safe_load(orig_yaml)
            git_e = next(e for e in y_e["mod_tool"]["types"] if e.get("name") == "git")
            git_e["actions"] = [a for a in git_e["actions"] if a.get("id") == "ACTION 15b"]
            yaml_path.write_text(sync_command_docs.render_yaml_header_block() + "\n" + yaml.safe_dump(y_e, allow_unicode=True, sort_keys=False), encoding="utf-8")
            errs_e = sync_command_docs.run_sync(write=False, repo_root=fake_root)
            self.assertTrue(any("missing canonical actions" in e for e in errs_e), f"Expected missing canonical actions error, got: {errs_e}")

            # R3-A05 Case F: adding an unknown action alongside valid actions with SAME fingerprint MUST fail
            y_f = yaml.safe_load(orig_yaml)
            git_f = next(e for e in y_f["mod_tool"]["types"] if e.get("name") == "git")
            git_f["actions"].append({"id": "ACTION 99", "command": "mod git ghost-action"})
            yaml_path.write_text(sync_command_docs.render_yaml_header_block() + "\n" + yaml.safe_dump(y_f, allow_unicode=True, sort_keys=False), encoding="utf-8")
            errs_f = sync_command_docs.run_sync(write=False, repo_root=fake_root)
            self.assertTrue(any("unknown action 'ghost-action'" in e for e in errs_f), f"Expected unknown action error, got: {errs_f}")

            # R3-A05 Case G: valid action name appearing at argument position ('mod git nonexistent-action remote') MUST fail
            y_g = yaml.safe_load(orig_yaml)
            git_g = next(e for e in y_g["mod_tool"]["types"] if e.get("name") == "git")
            git_g["actions"].append({"id": "ACTION 99b", "command": "mod git nonexistent-action remote"})
            yaml_path.write_text(sync_command_docs.render_yaml_header_block() + "\n" + yaml.safe_dump(y_g, allow_unicode=True, sort_keys=False), encoding="utf-8")
            errs_g = sync_command_docs.run_sync(write=False, repo_root=fake_root)
            self.assertTrue(any("unknown action 'nonexistent-action'" in e for e in errs_g), f"Expected position-2 error, got: {errs_g}")

            # R3-A05 Case H: mutating an action command while keeping the generated header fingerprint unchanged MUST fail
            y_h = yaml.safe_load(orig_yaml)
            git_h = next(e for e in y_h["mod_tool"]["types"] if e.get("name") == "git")
            for a in git_h["actions"]:
                if a.get("id") == "ACTION 15b":
                    a["command"] = "mod git remote-renamed [--open]"
            mutated_h = sync_command_docs.render_yaml_header_block() + "\n" + yaml.safe_dump(y_h, allow_unicode=True, sort_keys=False)
            yaml_path.write_text(mutated_h, encoding="utf-8")
            errs_h = sync_command_docs.run_sync(write=False, repo_root=fake_root)
            self.assertTrue(any("remote-renamed" in e or "missing canonical actions" in e for e in errs_h), f"Expected tampered YAML error, got: {errs_h}")
            self.assertEqual(yaml_path.read_text(encoding="utf-8"), mutated_h)

            # R4-A03 Case I: info exception print/ACTION 29 with arbitrary command MUST fail (exit=1) with same fingerprint
            y_i = yaml.safe_load(orig_yaml)
            print_i = next(e for e in y_i["mod_tool"]["types"] if e.get("name") == "print")
            for a in print_i["actions"]:
                if a.get("id") == "ACTION 29":
                    a["command"] = "mod nonexistent command"
            yaml_path.write_text(sync_command_docs.render_yaml_header_block() + "\n" + yaml.safe_dump(y_i, allow_unicode=True, sort_keys=False), encoding="utf-8")
            errs_i = sync_command_docs.run_sync(write=False, repo_root=fake_root)
            self.assertTrue(any("info exception" in e and "ACTION 29" in e for e in errs_i), f"Expected info exception error, got: {errs_i}")

            # R4-A03 Case J: cross-type alias open/ACTION 04d with 'mod skill' (missing required action) MUST fail with same fingerprint
            y_j = yaml.safe_load(orig_yaml)
            open_j = next(e for e in y_j["mod_tool"]["types"] if e.get("name") == "open")
            for a in open_j["actions"]:
                if a.get("id") == "ACTION 04d":
                    a["command"] = "mod open skills | mod open skill | mod skill"
            yaml_path.write_text(sync_command_docs.render_yaml_header_block() + "\n" + yaml.safe_dump(y_j, allow_unicode=True, sort_keys=False), encoding="utf-8")
            errs_j = sync_command_docs.run_sync(write=False, repo_root=fake_root)
            self.assertTrue(any("omits required action token" in e and "ACTION 04d" in e for e in errs_j), f"Expected cross-type missing action error, got: {errs_j}")

            # R4-A03 Case K: raw-doc exception gist/ACTION 50b with tampered command MUST fail with same fingerprint
            y_k = yaml.safe_load(orig_yaml)
            gist_k = next(e for e in y_k["mod_tool"]["types"] if e.get("name") == "gist")
            for a in gist_k["actions"]:
                if a.get("id") == "ACTION 50b":
                    a["command"] = "mod gist evil"
            yaml_path.write_text(sync_command_docs.render_yaml_header_block() + "\n" + yaml.safe_dump(y_k, allow_unicode=True, sort_keys=False), encoding="utf-8")
            errs_k = sync_command_docs.run_sync(write=False, repo_root=fake_root)
            self.assertTrue(any("raw-doc exception" in e and "ACTION 50b" in e for e in errs_k), f"Expected raw-doc exception error, got: {errs_k}")

            # Positive: real exception templates in repo pass with zero errors
            yaml_path.write_text(orig_yaml, encoding="utf-8")
            self.assertEqual(sync_command_docs.run_sync(write=False, repo_root=fake_root), [])

    def test_sync_cli_check_returns_exit_1_for_exception_bypasses(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_root = Path(tmp)
            shutil.copy2(REPO_ROOT / "README.md", fake_root / "README.md")
            shutil.copy2(REPO_ROOT / "ARCHITECTURE.md", fake_root / "ARCHITECTURE.md")
            (fake_root / "src" / "contents").mkdir(parents=True)
            shutil.copy2(REPO_ROOT / "src" / "main.py", fake_root / "src" / "main.py")
            shutil.copy2(REPO_ROOT / "src" / "contents" / "help.txt", fake_root / "src" / "contents" / "help.txt")
            shutil.copy2(REPO_ROOT / "src" / "contents" / "app_features.yml", fake_root / "src" / "contents" / "app_features.yml")
            (fake_root / "tests").mkdir()
            for p in (REPO_ROOT / "tests").glob("test_*.py"):
                shutil.copy2(p, fake_root / "tests" / p.name)
            import yaml

            yaml_path = fake_root / "src" / "contents" / "app_features.yml"
            orig_yaml = yaml_path.read_text(encoding="utf-8")
            for mutate_fn in (
                lambda d: next(a for e in d["mod_tool"]["types"] if e["name"] == "print" for a in e["actions"] if a["id"] == "ACTION 29").__setitem__("command", "mod nonexistent command"),
                lambda d: next(a for e in d["mod_tool"]["types"] if e["name"] == "open" for a in e["actions"] if a["id"] == "ACTION 04d").__setitem__("command", "mod open skills | mod open skill | mod skill"),
            ):
                y_mut = yaml.safe_load(orig_yaml)
                mutate_fn(y_mut)
                yaml_path.write_text(sync_command_docs.render_yaml_header_block() + "\n" + yaml.safe_dump(y_mut, allow_unicode=True, sort_keys=False), encoding="utf-8")
                with patch.object(sync_command_docs, "REPO_ROOT", fake_root):
                    self.assertEqual(sync_command_docs.main(["--check"]), 1)


if __name__ == "__main__":
    unittest.main()
