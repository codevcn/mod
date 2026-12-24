"""Automated unit tests cho `mod git remote [--open]`."""

import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from features.system import _git  # noqa: E402


class TestGitRemoteParsing(unittest.TestCase):
    def test_normalize_remote_to_browser_url_variants(self):
        cases = [
            ("https://github.com/codevcn/mod.git", "https://github.com/codevcn/mod"),
            ("https://user:secret_tok@github.com/codevcn/mod.git/", "https://github.com/codevcn/mod"),
            ("http://example.com:8080/team/repo.git", "http://example.com:8080/team/repo"),
            ("git@github.com:codevcn/mod.git", "https://github.com/codevcn/mod"),
            ("ssh://git@gitlab.com:22/group/sub/repo.git", "https://gitlab.com/group/sub/repo"),
            ("git://github.com/codevcn/mod.git", "https://github.com/codevcn/mod"),
            ("file:///D:/repos/local.git", None),
            (r"D:\repos\local", None),
            ("/srv/git/repo.git", None),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(_git.normalize_remote_to_browser_url(raw), expected)

    def test_parse_remote_repos_deduplicates_and_handles_split_fetch_push(self):
        # 1. fetch/push trùng URL -> 1 mục; origin & mirror cùng repo -> gộp label
        out_same = "\n".join(
            [
                "origin\thttps://github.com/codevcn/mod.git (fetch)",
                "origin\thttps://github.com/codevcn/mod.git (push)",
                "mirror\tgit@github.com:codevcn/mod.git (fetch)",
                "mirror\tgit@github.com:codevcn/mod.git (push)",
                "local\tD:\\repos\\backup (fetch)",
            ]
        )
        repos, unsupported = _git.parse_remote_repos(out_same)
        self.assertEqual(repos, [("origin, mirror", "https://github.com/codevcn/mod")])
        self.assertEqual(unsupported, [r"local: D:\repos\backup"])

        # 2. Một remote có fetch != push -> tách rõ 2 lựa chọn
        out_split = "\n".join(
            [
                "origin\thttps://github.com/codevcn/mod.git (fetch)",
                "origin\thttps://github.com/other/mod-fork.git (push)",
            ]
        )
        repos_split, unsupported_split = _git.parse_remote_repos(out_split)
        self.assertEqual(
            repos_split,
            [
                ("origin (fetch)", "https://github.com/codevcn/mod"),
                ("origin (push)", "https://github.com/other/mod-fork"),
            ],
        )
        self.assertEqual(unsupported_split, [])


class TestGitRemoteCommand(unittest.TestCase):
    def test_remote_without_open_runs_git_remote_v(self):
        with (
            patch.object(_git, "validate_working_repository", return_value=0),
            patch.object(_git.subprocess, "run", return_value=Mock(returncode=0)) as mock_run,
        ):
            rc = _git.print_git_remote([])
        self.assertEqual(rc, 0)
        mock_run.assert_called_once_with(["git", "remote", "-v"], cwd=_git.mod_ROOT_DIR)

    def test_remote_open_single_repo_opens_immediately(self):
        fake_res = Mock(
            returncode=0,
            stdout="origin\thttps://github.com/codevcn/mod.git (fetch)\norigin\thttps://github.com/codevcn/mod.git (push)\n",
            stderr="",
        )
        buf = io.StringIO()
        with (
            patch.object(_git, "validate_working_repository", return_value=0),
            patch.object(_git.subprocess, "run", return_value=fake_res),
            patch.object(_git.webbrowser, "open_new_tab", return_value=True) as mock_open,
            patch("builtins.input", side_effect=AssertionError("Không được hỏi khi chỉ có 1 repo")),
            contextlib.redirect_stdout(buf),
        ):
            rc = _git.print_git_remote(["--open"])
        self.assertEqual(rc, 0)
        mock_open.assert_called_once_with("https://github.com/codevcn/mod")

    def test_remote_open_multiple_repos_prompts_and_handles_cancel(self):
        fake_res = Mock(
            returncode=0,
            stdout="\n".join(
                [
                    "origin\thttps://github.com/codevcn/mod.git (fetch)",
                    "origin\thttps://github.com/codevcn/mod.git (push)",
                    "upstream\tgit@github.com:org/mod.git (fetch)",
                    "upstream\tgit@github.com:org/mod.git (push)",
                ]
            ),
            stderr="",
        )
        buf = io.StringIO()
        with (
            patch.object(_git, "validate_working_repository", return_value=0),
            patch.object(_git.subprocess, "run", return_value=fake_res),
            patch.object(_git.webbrowser, "open_new_tab", return_value=True) as mock_open,
            patch("builtins.input", side_effect=["abc", "9", "2"]),
            contextlib.redirect_stdout(buf),
        ):
            rc = _git.print_git_remote(["--open"])
        self.assertEqual(rc, 0)
        self.assertIn("Lựa chọn không hợp lệ", buf.getvalue())
        mock_open.assert_called_once_with("https://github.com/org/mod")

        # Cancel bằng 'q' -> không mở trình duyệt
        with (
            patch.object(_git, "validate_working_repository", return_value=0),
            patch.object(_git.subprocess, "run", return_value=fake_res),
            patch.object(_git.webbrowser, "open_new_tab", return_value=True) as mock_open_cancel,
            patch("builtins.input", side_effect=["q"]),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            rc_cancel = _git.print_git_remote(["--open"])
        self.assertEqual(rc_cancel, 0)
        mock_open_cancel.assert_not_called()

    def test_remote_open_zero_or_invalid_flag(self):
        empty_res = Mock(returncode=0, stdout="", stderr="")
        with (
            patch.object(_git, "validate_working_repository", return_value=0),
            patch.object(_git.subprocess, "run", return_value=empty_res),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(_git.print_git_remote(["--open"]), 1)

        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as cm:
            _git.print_git_remote(["--bogus"])
        self.assertEqual(cm.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
