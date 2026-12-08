"""Unit tests cho pipeline đóng gói & phát hành Production (`package`, `publish`, `production`)."""

from __future__ import annotations

import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import main as mod_main  # noqa: E402
from configs import build_profile  # noqa: E402
from features import list_features, seek_features  # noqa: E402
from features.release import production_cmd, publish_cmd, release_common  # noqa: E402
from features.system import _print_feature_description as pfd  # noqa: E402
from utils import inprocess, interactive_cli  # noqa: E402
from utils.errors import InvalidTypeError  # noqa: E402


def _make_sample_repo_tree(root: Path, initial_ver: str = "1.1.0") -> None:
    (root / "src" / "configs").mkdir(parents=True, exist_ok=True)
    (root / "packaging").mkdir(parents=True, exist_ok=True)
    (root / "docs" / "branding" / "logos").mkdir(parents=True, exist_ok=True)

    (root / "src" / "configs" / "version.py").write_text(
        f'__version__ = "{initial_ver}"\n',
        encoding="utf-8",
    )
    (root / "packaging" / "modcli.iss").write_text(
        f"; Build: iscc /DMyAppVersion={initial_ver} packaging\\modcli.iss\n"
        f'#define MyAppVersion "{initial_ver}"\n',
        encoding="utf-8",
    )
    (root / "docs" / "branding" / "logos" / "showcase.html").write_text(
        f'<div class="eyebrow">Mod CLI · Brand Identity System (v{initial_ver})</div>\n',
        encoding="utf-8",
    )
    (root / "README.md").write_text(
        f'<img src="https://img.shields.io/badge/release-v{initial_ver}-0f172a" alt="Release v{initial_ver}">\n'
        f"ModCLI-Setup-v{initial_ver}.exe | ModCLI-Portable-v{initial_ver}-win64.zip\n"
        "`python-dotenv >= 1.0.1`\n"
        f"Mod CLI (mod) v{initial_ver} - tool.\n"
        f"version.py # Single Source (`{initial_ver}`)\n",
        encoding="utf-8",
    )
    (root / "packaging" / "modcli.spec").write_text(
        'a = Analysis(["main.py"], excludes=["pandas", "pytest"])\n',
        encoding="utf-8",
    )
    (root / "requirements.txt").write_text("PyYAML>=6.0.1\n", encoding="utf-8")


class TestSemVerAndSync(unittest.TestCase):
    def test_semver_parse_and_bump(self):
        self.assertEqual(release_common.parse_semver("1.2.3"), (1, 2, 3))
        self.assertEqual(release_common.parse_semver("v1.2.3"), (1, 2, 3))
        self.assertEqual(release_common.bump_semver("1.2.3", "patch"), "1.2.4")
        self.assertEqual(release_common.bump_semver("1.2.3", "minor"), "1.3.0")
        self.assertEqual(release_common.bump_semver("1.2.3", "major"), "2.0.0")
        self.assertEqual(release_common.bump_semver("1.2.3", "none"), "1.2.3")
        with self.assertRaises(ValueError):
            release_common.parse_semver("1.2")
        with self.assertRaises(ValueError):
            release_common.parse_semver("abc")

    def test_sync_version_files_preserves_dependency_versions_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_sample_repo_tree(root, "1.1.0")
            snapshots = release_common.snapshot_version_files(root)

            changed = release_common.sync_version_files(root, "1.2.0")
            self.assertEqual(len(changed), 4)

            self.assertIn('__version__ = "1.2.0"', (root / "src/configs/version.py").read_text(encoding="utf-8"))
            iss_txt = (root / "packaging/modcli.iss").read_text(encoding="utf-8")
            self.assertIn('#define MyAppVersion "1.2.0"', iss_txt)
            self.assertIn("/DMyAppVersion=1.2.0", iss_txt)
            self.assertIn(
                "Brand Identity System (v1.2.0)",
                (root / "docs/branding/logos/showcase.html").read_text(encoding="utf-8"),
            )
            readme_txt = (root / "README.md").read_text(encoding="utf-8")
            self.assertIn("badge/release-v1.2.0-", readme_txt)
            self.assertIn('alt="Release v1.2.0"', readme_txt)
            self.assertIn("ModCLI-Setup-v1.2.0.exe", readme_txt)
            self.assertIn("ModCLI-Portable-v1.2.0-win64.zip", readme_txt)
            self.assertIn("Mod CLI (mod) v1.2.0", readme_txt)
            self.assertIn("(`1.2.0`)", readme_txt)
            # Tuyệt đối không sửa version dependency
            self.assertIn("`python-dotenv >= 1.0.1`", readme_txt)

            # Rollback khôi phục nguyên bản
            release_common.restore_file_snapshots(snapshots)
            for path, original in snapshots.items():
                self.assertEqual(path.read_text(encoding="utf-8"), original)


class TestSpecAuditAndReleaseNotes(unittest.TestCase):
    def test_real_repo_audit_has_no_conflicts_or_syntax_errors(self):
        audit = release_common.audit_spec_and_dependencies(REPO_ROOT)
        self.assertEqual(audit["syntax_errors"], [])
        self.assertEqual(audit["excluded_conflicts"], [])

    def test_audit_detects_excluded_third_party_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_sample_repo_tree(root)
            (root / "src" / "bad_mod.py").write_text("import pandas\n", encoding="utf-8")
            audit = release_common.audit_spec_and_dependencies(root)
            self.assertIn("pandas", audit["excluded_conflicts"])

    def test_generate_release_notes_groups_conventional_commits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sums = root / "SHA256SUMS.txt"
            sums.write_text("deadbeef  ModCLI-Setup-v1.2.0.exe\n", encoding="utf-8")

            def fake_run(cmd, cwd, timeout=30):
                if cmd[:2] == ["git", "log"]:
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        stdout="feat(release): add mod package\nfix(cli): fix utf8 output\nrefactor(core): cleanup\ndocs(readme): update guide\nchore: bump deps\n",
                        stderr="",
                    )
                if cmd[:3] == ["git", "remote", "get-url"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout="https://github.com/codevcn/mod.git\n", stderr="")
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            with patch.object(release_common, "_run_cmd_capture", side_effect=fake_run):
                md = release_common.generate_release_notes(
                    root, "1.2.0", prev_tag="v1.1.0", checksums_path=sums
                )

            self.assertIn("### ✨ Tính năng mới (Features)", md)
            self.assertIn("**release:** add mod package", md)
            self.assertIn("### 🐛 Sửa lỗi (Fixes)", md)
            self.assertIn("### ⚡ Cải tiến & Tối ưu", md)
            self.assertIn("### 📚 Tài liệu (Documentation)", md)
            self.assertIn("deadbeef  ModCLI-Setup-v1.2.0.exe", md)
            self.assertIn("https://github.com/codevcn/mod/compare/v1.1.0...v1.2.0", md)


class TestPublishAndProductionFlows(unittest.TestCase):
    def test_publish_blocks_bump_when_matching_artifacts_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_sample_repo_tree(root, "1.1.0")
            (root / "dist" / "installer").mkdir(parents=True, exist_ok=True)
            # Chỉ có artifact cũ 1.1.0
            (root / "dist/installer/ModCLI-Setup-v1.1.0.exe").write_bytes(b"old")

            git_cmds: list[list[str]] = []
            buf = io.StringIO()
            with (
                patch.object(
                    publish_cmd,
                    "check_git_and_gh",
                    return_value={"ok": True, "errors": [], "branch": "main", "remote_url": "origin", "gh_user": "me"},
                ),
                patch.object(publish_cmd, "tag_exists_locally", return_value=False),
                patch.object(publish_cmd, "tag_exists_on_remote", return_value=False),
                patch.object(publish_cmd, "_run_git_or_gh", side_effect=lambda c, r, l: git_cmds.append(c)),
                contextlib.redirect_stdout(buf),
            ):
                rc = publish_cmd.run_publish(
                    bump="patch",
                    no_assets=False,
                    confirm=False,
                    auto_yes=True,
                    repo_root=root,
                )
            self.assertEqual(rc, 1)
            self.assertEqual(git_cmds, [])
            self.assertIn("mod production", buf.getvalue())

    def test_publish_skips_commit_on_clean_tree_with_no_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_sample_repo_tree(root, "1.1.0")
            executed: list[list[str]] = []

            def fake_exec(cmd, cwd, label):
                executed.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, stdout="https://github.com/codevcn/mod/releases/tag/v1.1.0", stderr="")

            buf = io.StringIO()
            with (
                patch.object(
                    publish_cmd,
                    "check_git_and_gh",
                    return_value={"ok": True, "errors": [], "branch": "main", "remote_url": "https://github.com/codevcn/mod.git", "gh_user": "codevcn"},
                ),
                patch.object(publish_cmd, "tag_exists_locally", return_value=False),
                patch.object(publish_cmd, "tag_exists_on_remote", return_value=False),
                patch.object(publish_cmd, "get_git_status_porcelain", return_value=[]),
                patch.object(publish_cmd, "get_ahead_count", return_value=0),
                patch.object(publish_cmd, "get_latest_git_tag", return_value="v1.0.2"),
                patch.object(publish_cmd, "generate_release_notes", return_value="## Notes\n"),
                patch.object(publish_cmd, "_run_git_or_gh", side_effect=fake_exec),
                contextlib.redirect_stdout(buf),
            ):
                rc = publish_cmd.run_publish(
                    bump="none",
                    no_assets=True,
                    confirm=False,
                    auto_yes=True,
                    repo_root=root,
                )

            self.assertEqual(rc, 0)
            self.assertFalse(any(cmd[:2] == ["git", "commit"] for cmd in executed))
            self.assertIn(["git", "tag", "-a", "v1.1.0", "-m", "Release v1.1.0"], executed)
            self.assertIn(["git", "push", "origin", "v1.1.0"], executed)
            self.assertTrue(any(cmd[:3] == ["gh", "release", "create"] for cmd in executed))

    def test_production_prompts_once_and_passes_confirm_false_to_children(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_sample_repo_tree(root, "1.1.0")
            calls: list[tuple[str, dict]] = []

            def fake_pkg(**kwargs):
                calls.append(("package", kwargs))
                return 0

            def fake_pub(**kwargs):
                calls.append(("publish", kwargs))
                return 0

            buf = io.StringIO()
            with (
                patch.object(production_cmd, "check_pyinstaller", return_value=(True, "6.11.1")),
                patch.object(production_cmd, "locate_iscc", return_value=Path("ISCC.exe")),
                patch.object(production_cmd, "audit_spec_and_dependencies", return_value={"syntax_errors": [], "excluded_conflicts": [], "missing_requirements": []}),
                patch.object(production_cmd, "check_git_and_gh", return_value={"ok": True, "errors": [], "branch": "main", "remote_url": "origin", "gh_user": "codevcn"}),
                patch.object(production_cmd, "tag_exists_locally", return_value=False),
                patch.object(production_cmd, "tag_exists_on_remote", return_value=False),
                patch.object(production_cmd, "get_git_status_porcelain", return_value=[" M src/main.py"]),
                patch.object(production_cmd, "prompt_confirm", return_value=True) as mock_confirm,
                patch.object(production_cmd, "run_package", side_effect=fake_pkg),
                patch.object(production_cmd, "run_publish", side_effect=fake_pub),
                contextlib.redirect_stdout(buf),
            ):
                rc = production_cmd.run_production(
                    bump="minor",
                    commit_message="feat(release): release v1.2.0",
                    auto_yes=False,
                    repo_root=root,
                )

            self.assertEqual(rc, 0)
            self.assertEqual(mock_confirm.call_count, 1)
            self.assertEqual([c[0] for c in calls], ["package", "publish"])
            self.assertFalse(calls[0][1]["confirm"])
            self.assertFalse(calls[1][1]["confirm"])
            self.assertFalse(calls[1][1]["allow_bump_sync"])
            self.assertEqual(calls[1][1]["explicit_version"], "1.2.0")

    def test_production_rolls_back_version_files_if_package_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_sample_repo_tree(root, "1.1.0")
            snapshots_before = release_common.snapshot_version_files(root)

            def failing_pkg(**kwargs):
                # Thời điểm này version phải đã bump lên 1.2.0
                self.assertIn('__version__ = "1.2.0"', (root / "src/configs/version.py").read_text(encoding="utf-8"))
                return 1

            buf = io.StringIO()
            with (
                patch.object(production_cmd, "check_pyinstaller", return_value=(True, "6.11.1")),
                patch.object(production_cmd, "locate_iscc", return_value=Path("ISCC.exe")),
                patch.object(production_cmd, "audit_spec_and_dependencies", return_value={"syntax_errors": [], "excluded_conflicts": [], "missing_requirements": []}),
                patch.object(production_cmd, "check_git_and_gh", return_value={"ok": True, "errors": [], "branch": "main", "remote_url": "origin", "gh_user": "codevcn"}),
                patch.object(production_cmd, "tag_exists_locally", return_value=False),
                patch.object(production_cmd, "tag_exists_on_remote", return_value=False),
                patch.object(production_cmd, "get_git_status_porcelain", return_value=[]),
                patch.object(production_cmd, "prompt_confirm", return_value=True),
                patch.object(production_cmd, "run_package", side_effect=failing_pkg),
                patch.object(production_cmd, "run_publish") as mock_pub,
                contextlib.redirect_stdout(buf),
            ):
                rc = production_cmd.run_production(
                    bump="minor",
                    commit_message="feat(release): release v1.2.0",
                    auto_yes=True,
                    repo_root=root,
                )

            self.assertEqual(rc, 1)
            mock_pub.assert_not_called()
            for path, original in snapshots_before.items():
                self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_production_syncs_and_rolls_back_unsynced_docs_even_when_keeping_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_sample_repo_tree(root, "1.1.0")
            # Đặt README.md và showcase.html ở 1.0.2 trong khi version.py & modcli.iss đã là 1.1.0
            (root / "README.md").write_text(
                (root / "README.md").read_text(encoding="utf-8").replace("1.1.0", "1.0.2"),
                encoding="utf-8",
            )
            (root / "docs/branding/logos/showcase.html").write_text(
                (root / "docs/branding/logos/showcase.html").read_text(encoding="utf-8").replace("1.1.0", "1.0.2"),
                encoding="utf-8",
            )
            snapshots_before = release_common.snapshot_version_files(root)

            def verify_synced_then_fail(**kwargs):
                self.assertIn("badge/release-v1.1.0-", (root / "README.md").read_text(encoding="utf-8"))
                self.assertIn(
                    "Brand Identity System (v1.1.0)",
                    (root / "docs/branding/logos/showcase.html").read_text(encoding="utf-8"),
                )
                return 1

            buf = io.StringIO()
            with (
                patch.object(production_cmd, "check_pyinstaller", return_value=(True, "6.11.1")),
                patch.object(production_cmd, "locate_iscc", return_value=Path("ISCC.exe")),
                patch.object(production_cmd, "audit_spec_and_dependencies", return_value={"syntax_errors": [], "excluded_conflicts": [], "missing_requirements": []}),
                patch.object(production_cmd, "check_git_and_gh", return_value={"ok": True, "errors": [], "branch": "main", "remote_url": "origin", "gh_user": "codevcn"}),
                patch.object(production_cmd, "tag_exists_locally", return_value=False),
                patch.object(production_cmd, "tag_exists_on_remote", return_value=False),
                patch.object(production_cmd, "get_git_status_porcelain", return_value=[]),
                patch.object(production_cmd, "prompt_confirm", return_value=True),
                patch.object(production_cmd, "run_package", side_effect=verify_synced_then_fail),
                patch.object(production_cmd, "run_publish") as mock_pub,
                contextlib.redirect_stdout(buf),
            ):
                rc = production_cmd.run_production(
                    bump="none",
                    commit_message="chore(release): release v1.1.0",
                    auto_yes=True,
                    repo_root=root,
                )

            self.assertEqual(rc, 1)
            mock_pub.assert_not_called()
            # Sau rollback phải khôi phục về 1.0.2 nguyên bản
            for path, original in snapshots_before.items():
                self.assertEqual(path.read_text(encoding="utf-8"), original)


class TestPackagedModeIsolationForReleaseCommands(unittest.TestCase):
    def test_release_types_hidden_and_blocked_in_packaged_mode(self):
        with patch.dict(os.environ, {"MOD_PACKAGED_MODE": "1"}):
            for t in ("package", "publish", "production"):
                self.assertFalse(build_profile.is_type_allowed_in_profile(t))
                self.assertFalse(build_profile.is_action_allowed_in_profile(t, None))

            action_map = interactive_cli.get_type_action_map()
            for t in ("package", "publish", "production"):
                self.assertNotIn(t, action_map)

            err_obj = InvalidTypeError("unknown")
            for t in ("package", "publish", "production"):
                self.assertNotIn(f"`{t}`", err_obj.suggestion)

            buf_ls = io.StringIO()
            with contextlib.redirect_stdout(buf_ls):
                rc_ls = inprocess.run_inprocess(lambda: list_features.list_features([]), "ls")
            self.assertEqual(rc_ls, 0)
            ls_out = buf_ls.getvalue()
            self.assertNotIn("• package", ls_out)
            self.assertNotIn("• publish", ls_out)
            self.assertNotIn("• production", ls_out)

            buf_ls_kw = io.StringIO()
            with contextlib.redirect_stdout(buf_ls_kw):
                rc_ls_kw = inprocess.run_inprocess(lambda: list_features.list_features(["-k", "production"]), "ls")
            self.assertEqual(rc_ls_kw, 0)
            self.assertIn("Không tìm thấy", buf_ls_kw.getvalue())

            buf_seek = io.StringIO()
            with contextlib.redirect_stdout(buf_seek):
                rc_seek = inprocess.run_inprocess(lambda: seek_features.seek_features("production"), "seek")
            self.assertEqual(rc_seek, 0)
            self.assertIn("Không tìm thấy", buf_seek.getvalue())

            buf_info = io.StringIO()
            with contextlib.redirect_stdout(buf_info):
                with self.assertRaises(SystemExit) as cm:
                    pfd.print_feature_description("package", None)
                self.assertEqual(cm.exception.code, 1)

            for t in ("package", "publish", "production"):
                with self.assertRaises(InvalidTypeError):
                    mod_main.dispatch_command([t], info_flag=False)

        with patch.dict(os.environ, {"MOD_PACKAGED_MODE": "0"}):
            action_map_dev = interactive_cli.get_type_action_map()
            for t in ("package", "publish", "production"):
                self.assertTrue(build_profile.is_type_allowed_in_profile(t))
                self.assertIn(t, action_map_dev)


if __name__ == "__main__":
    unittest.main()
