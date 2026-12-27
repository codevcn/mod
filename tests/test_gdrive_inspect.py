"""Unit tests cho `mod gdrive ls`, `--sort-size [--asc|--desc]` và `mod gdrive fd-size`."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from features.sync_to_gdrive import inspect_cmd, sync_to_gdrive
from utils.errors import ModCLIError


def _fake_completed(stdout: str = "", stderr: str = "", returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=["rclone"], returncode=returncode, stdout=stdout, stderr=stderr)


SAMPLE_LSJSON_ITEMS = [
    {"Path": "Alpha", "Name": "Alpha", "IsDir": True, "Size": -1},
    {"Path": "Alpha/sub", "Name": "sub", "IsDir": True, "Size": -1},
    {"Path": "Alpha/sub/a1.mp4", "Name": "a1.mp4", "IsDir": False, "Size": 1000},
    {"Path": "Alpha/doc.gdoc", "Name": "doc.gdoc", "IsDir": False, "Size": -1},
    {"Path": "beta", "Name": "beta", "IsDir": True, "Size": -1},
    {"Path": "beta/big.mkv", "Name": "big.mkv", "IsDir": False, "Size": 5000},
    {"Path": "beta/mid.bin", "Name": "mid.bin", "IsDir": False, "Size": 2000},
    {"Path": "EmptyDir", "Name": "EmptyDir", "IsDir": True, "Size": -1},
    {"Path": "Zeta", "Name": "Zeta", "IsDir": True, "Size": -1},
    {"Path": "Zeta/z.txt", "Name": "z.txt", "IsDir": False, "Size": 1000},
    {"Path": "root_file.zip", "Name": "root_file.zip", "IsDir": False, "Size": 500},
    {"Path": "root_doc.gsheet", "Name": "root_doc.gsheet", "IsDir": False, "Size": -1},
]


class TestGDriveListAndLsAlias(unittest.TestCase):
    def test_list_sorts_alphabetically_case_insensitive(self):
        fake_stdout = "Zeta/\nalpha/\nBeta/\na_first/\n"
        buf = io.StringIO()
        with (
            patch.object(sync_to_gdrive.subprocess, "run", return_value=_fake_completed(stdout=fake_stdout)),
            contextlib.redirect_stdout(buf),
        ):
            sync_to_gdrive.list_directories("", "drive_a:")

        lines = [ln.strip() for ln in buf.getvalue().splitlines() if ln.strip().endswith("/")]
        self.assertEqual(lines, ["a_first/", "alpha/", "Beta/", "Zeta/"])

    def test_ls_alias_routes_to_list_and_accepts_remote_flag(self):
        with (
            patch.object(sync_to_gdrive, "load_remote_name", return_value="default:"),
            patch.object(sync_to_gdrive, "resolve_executable", return_value="rclone.exe"),
            patch("features.sync_to_gdrive.inspect_cmd.list_all_remote_names", return_value={"alt:": "drive"}),
            patch.object(sync_to_gdrive, "list_directories") as mock_list,
            patch.object(sys, "argv", ["sync_to_gdrive.py", "ls", "ae-b6", "--remote", "alt"]),
        ):
            sync_to_gdrive.switch_actions()

        mock_list.assert_called_once_with("ae-b6", "alt:", False, False)

    def test_asc_or_desc_without_sort_size_exits_error(self):
        for order_flag in ("--asc", "--desc"):
            with (
                patch.object(sys, "argv", ["sync_to_gdrive.py", "list", order_flag]),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                with self.assertRaises(SystemExit) as cm:
                    sync_to_gdrive.switch_actions()
            self.assertEqual(cm.exception.code, 1)


class TestGDriveInspectAggregationAndFormatting(unittest.TestCase):
    def test_aggregate_entries_handles_empty_dirs_sizeless_and_direct_files(self):
        summary = inspect_cmd.aggregate_entries(SAMPLE_LSJSON_ITEMS)
        self.assertEqual(summary.total_bytes, 9500)  # 1000+5000+2000+1000+500 (excludes -1!)
        self.assertEqual(summary.total_files, 7)
        self.assertEqual(summary.total_dirs, 5)
        self.assertEqual(summary.direct_dirs, 4)
        self.assertEqual(summary.direct_files, 2)
        self.assertEqual(summary.direct_bytes, 500)
        self.assertEqual(summary.direct_sizeless, 1)
        self.assertEqual(summary.sizeless_files, 2)

        by_name = {b.name: b for b in summary.subfolders}
        self.assertEqual(set(by_name.keys()), {"Alpha", "beta", "EmptyDir", "Zeta"})
        self.assertEqual(by_name["EmptyDir"].size_bytes, 0)
        self.assertEqual(by_name["EmptyDir"].file_count, 0)
        self.assertEqual(by_name["Alpha"].sizeless_count, 1)
        self.assertEqual(by_name["beta"].size_bytes, 7000)

    def test_resolve_remote_and_path_modes(self):
        known = {"drive_a:": "drive", "drive_b:": "drive"}
        with patch.object(inspect_cmd, "list_all_remote_names", return_value=known):
            r, p = inspect_cmd.resolve_remote_and_path(
                "rclone.exe",
                "drive_b:Videos/2026/",
                remote_override=None,
                load_default_remote=lambda: "drive_a:",
                setup_fallback=lambda: "drive_a:",
            )
            self.assertEqual((r, p), ("drive_b:", "Videos/2026"))

            r2, p2 = inspect_cmd.resolve_remote_and_path(
                "rclone.exe",
                ".",
                remote_override="drive_b",
                load_default_remote=lambda: "drive_a:",
                setup_fallback=lambda: "drive_a:",
            )
            self.assertEqual((r2, p2), ("drive_b:", ""))

            with self.assertRaises(ModCLIError):
                inspect_cmd.resolve_remote_and_path(
                    "rclone.exe",
                    "drive_a:foo",
                    remote_override="drive_b",
                    load_default_remote=lambda: "drive_a:",
                    setup_fallback=lambda: "drive_a:",
                )

            with self.assertRaises(ModCLIError):
                inspect_cmd.resolve_remote_and_path(
                    "rclone.exe",
                    "missing:foo",
                    remote_override=None,
                    load_default_remote=lambda: "drive_a:",
                    setup_fallback=lambda: "drive_a:",
                )

    def test_sort_size_desc_default_and_asc_tie_breaker(self):
        buf_desc = io.StringIO()
        with (
            patch.object(inspect_cmd, "resolve_rclone_exe", return_value="rclone.exe"),
            patch.object(inspect_cmd, "list_all_remote_names", return_value={"drive_a:": "drive"}),
            patch.object(inspect_cmd, "run_lsjson_recursive", return_value=SAMPLE_LSJSON_ITEMS),
            contextlib.redirect_stdout(buf_desc),
        ):
            rc = inspect_cmd.handle_list_sorted_by_size(
                ["--sort-size"],
                load_default_remote=lambda: "drive_a:",
                setup_fallback=lambda: "drive_a:",
            )
        self.assertEqual(rc, inspect_cmd.EXIT_OK)
        out_desc = buf_desc.getvalue()
        self.assertIn("giảm dần (DESC)", out_desc)
        self.assertLess(out_desc.index("beta"), out_desc.index("Alpha"))
        self.assertLess(out_desc.index("Alpha"), out_desc.index("Zeta"))  # tie-break 1000 B: Alpha < Zeta
        self.assertLess(out_desc.index("Zeta"), out_desc.index("EmptyDir"))
        self.assertIn("native", out_desc)
        self.assertIn("tệp trực tiếp", out_desc)

        buf_asc = io.StringIO()
        with (
            patch.object(inspect_cmd, "resolve_rclone_exe", return_value="rclone.exe"),
            patch.object(inspect_cmd, "list_all_remote_names", return_value={"drive_a:": "drive"}),
            patch.object(inspect_cmd, "run_lsjson_recursive", return_value=SAMPLE_LSJSON_ITEMS),
            contextlib.redirect_stdout(buf_asc),
        ):
            rc_asc = inspect_cmd.handle_list_sorted_by_size(
                ["--sort-size", "--asc"],
                load_default_remote=lambda: "drive_a:",
                setup_fallback=lambda: "drive_a:",
            )
        self.assertEqual(rc_asc, inspect_cmd.EXIT_OK)
        out_asc = buf_asc.getvalue()
        self.assertIn("tăng dần (ASC)", out_asc)
        self.assertLess(out_asc.index("EmptyDir"), out_asc.index("Alpha"))
        self.assertLess(out_asc.index("Alpha"), out_asc.index("Zeta"))
        self.assertLess(out_asc.index("Zeta"), out_asc.index("beta"))

    def test_sort_size_rejects_deep_for_dirs_but_allows_for_files(self):
        with contextlib.redirect_stdout(io.StringIO()):
            rc_dir_deep = inspect_cmd.handle_list_sorted_by_size(
                ["--sort-size", "-d"],
                load_default_remote=lambda: "drive_a:",
                setup_fallback=lambda: "drive_a:",
            )
        self.assertEqual(rc_dir_deep, inspect_cmd.EXIT_ERROR)

        buf_files = io.StringIO()
        with (
            patch.object(inspect_cmd, "resolve_rclone_exe", return_value="rclone.exe"),
            patch.object(inspect_cmd, "list_all_remote_names", return_value={"drive_a:": "drive"}),
            patch.object(inspect_cmd, "run_lsjson_recursive", return_value=SAMPLE_LSJSON_ITEMS),
            contextlib.redirect_stdout(buf_files),
        ):
            rc_files = inspect_cmd.handle_list_sorted_by_size(
                ["--sort-size", "--file", "-d"],
                load_default_remote=lambda: "drive_a:",
                setup_fallback=lambda: "drive_a:",
            )
        self.assertEqual(rc_files, inspect_cmd.EXIT_OK)
        out_f = buf_files.getvalue()
        self.assertLess(out_f.index("beta/big.mkv"), out_f.index("beta/mid.bin"))
        self.assertLess(out_f.index("beta/mid.bin"), out_f.index("Alpha/sub/a1.mp4"))

    def test_fd_size_renders_quota_top_dirs_and_top_files(self):
        items = list(SAMPLE_LSJSON_ITEMS) + [
            {"Path": f"Dir{i}", "Name": f"Dir{i}", "IsDir": True, "Size": -1} for i in range(4)
        ] + [
            {"Path": f"Dir{i}/f{i}.bin", "Name": f"f{i}.bin", "IsDir": False, "Size": 100 + i} for i in range(4)
        ]
        buf = io.StringIO()
        with (
            patch.object(inspect_cmd, "resolve_rclone_exe", return_value="rclone.exe"),
            patch.object(inspect_cmd, "list_all_remote_names", return_value={"ken:": "drive"}),
            patch.object(inspect_cmd, "run_lsjson_recursive", return_value=items) as mock_ls,
            patch.object(inspect_cmd, "get_remote_about", return_value={"total": 100000, "used": 10000, "free": 90000, "trashed": 0}),
            contextlib.redirect_stdout(buf),
        ):
            rc = inspect_cmd.handle_fd_size(
                ["ken:ae-b6", "--fast-list"],
                load_default_remote=lambda: "default:",
                setup_fallback=lambda: "default:",
            )

        self.assertEqual(rc, inspect_cmd.EXIT_OK)
        mock_ls.assert_called_once_with("rclone.exe", "ken:", "ae-b6", fast_list=True)
        out = buf.getvalue()
        self.assertIn("CHI TIẾT DUNG LƯỢNG THƯ MỤC: ken:ae-b6", out)
        self.assertIn("Tỷ trọng quota", out)
        self.assertIn("Top 5 thư mục con lớn nhất", out)
        self.assertIn("Top 5 tệp lớn nhất", out)
        self.assertIn("beta/big.mkv", out)
        self.assertIn("Tệp native/Docs", out)
        self.assertIn("9,906 bytes", out)

    def test_run_lsjson_recursive_translates_common_errors(self):
        class _FakeProc:
            def __init__(self, stdout: str, stderr: str, rc: int) -> None:
                self._out = stdout
                self._err = stderr
                self.returncode = rc

            def communicate(self, timeout=None):
                return self._out, self._err

            def poll(self):
                return self.returncode

        for err_text, expected in (
            ("CRITICAL: empty token found", "mod gdrive setup --reconnect drive_a"),
            ("oauth2: invalid_grant", "hết hạn"),
            ("directory not found", "Không tìm thấy thư mục"),
        ):
            with patch.object(inspect_cmd.subprocess, "Popen", return_value=_FakeProc("", err_text, 1)):
                with self.assertRaises(ModCLIError) as cm:
                    inspect_cmd.run_lsjson_recursive("rclone.exe", "drive_a:", "missing")
                self.assertIn(expected, f"{cm.exception.reason} {cm.exception.suggestion}")

        with patch.object(inspect_cmd.subprocess, "Popen", return_value=_FakeProc(json.dumps(SAMPLE_LSJSON_ITEMS), "", 0)):
            parsed = inspect_cmd.run_lsjson_recursive("rclone.exe", "drive_a:", "")
            self.assertEqual(len(parsed), len(SAMPLE_LSJSON_ITEMS))


if __name__ == "__main__":
    unittest.main()
