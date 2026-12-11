"""Unit tests cho `features.git_download` (`mod git dl-folder` và `mod git dl-file`)."""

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

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from features import git_download  # noqa: E402

SAMPLE_FOLDER_URL = "https://github.com/obra/superpowers/tree/main/skills/systematic-debugging"
SAMPLE_FILE_URL = "https://github.com/obra/superpowers/blob/main/skills/systematic-debugging/SKILL.md"


class _FakeHTTPResponse:
    def __init__(self, payload: bytes):
        self._buf = io.BytesIO(payload)

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self._buf.close()
        return False


class TestGitDownloadArgParsingAndValidation(unittest.TestCase):
    def test_parse_download_args_variants(self):
        url = SAMPLE_FOLDER_URL
        self.assertEqual(git_download._parse_download_args([url], "usage"), (url, None, False))
        self.assertEqual(git_download._parse_download_args([url, "D:/Out"], "usage"), (url, "D:/Out", False))
        self.assertEqual(git_download._parse_download_args([url, "-d", "D:/Out"], "usage"), (url, "D:/Out", False))
        self.assertEqual(git_download._parse_download_args([url, "--dest=D:/Out"], "usage"), (url, "D:/Out", False))
        self.assertEqual(git_download._parse_download_args([url, "-p"], "usage"), (url, None, True))

        with self.assertRaises(ValueError):
            git_download._parse_download_args([], "usage")
        with self.assertRaises(ValueError):
            git_download._parse_download_args([url, "--unknown"], "usage")
        with self.assertRaises(ValueError):
            git_download._parse_download_args([url, "D:/Out", "--dest", "E:/Out"], "usage")
        with self.assertRaises(ValueError):
            git_download._parse_download_args([url, "D:/Out", "--pick"], "usage")

    def test_invalid_url_exits_before_prompting_folder(self):
        buf = io.StringIO()
        with (
            patch.object(git_download, "prompt_destination_folder") as mock_prompt,
            contextlib.redirect_stdout(buf),
        ):
            with self.assertRaises(SystemExit) as cm1:
                git_download.download_github_folder("https://github.com/obra/superpowers", None)
            self.assertEqual(cm1.exception.code, 1)

            with self.assertRaises(SystemExit) as cm2:
                git_download.download_github_file("https://example.com/not-github/file.txt", None)
            self.assertEqual(cm2.exception.code, 1)

        mock_prompt.assert_not_called()


class TestPromptDestinationFolder(unittest.TestCase):
    def test_choose_cwd_or_configured_downloads(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            cwd_dir = tmp_root / "cwd_dir"
            dl_dir = tmp_root / "downloads_dir"
            cwd_dir.mkdir()
            dl_dir.mkdir()

            old_cwd = os.getcwd()
            os.chdir(cwd_dir)
            try:
                buf = io.StringIO()
                # Kiểm tra nhấn Enter (chuỗi rỗng) mặc định tải vào thư mục hiện tại
                with (
                    patch.object(git_download, "_get_configured_paths", return_value=(str(dl_dir), "")),
                    patch("builtins.input", side_effect=[""]),
                    contextlib.redirect_stdout(buf),
                ):
                    picked_enter = git_download.prompt_destination_folder("SKILL.md", item_kind="file")
                self.assertEqual(Path(picked_enter).resolve(), cwd_dir.resolve())

                with (
                    patch.object(git_download, "_get_configured_paths", return_value=(str(dl_dir), "")),
                    patch("builtins.input", side_effect=["1"]),
                    contextlib.redirect_stdout(buf),
                ):
                    picked = git_download.prompt_destination_folder("SKILL.md", item_kind="file")
                self.assertEqual(Path(picked).resolve(), cwd_dir.resolve())

                with (
                    patch.object(git_download, "_get_configured_paths", return_value=(str(dl_dir), "")),
                    patch("builtins.input", side_effect=["2"]),
                    contextlib.redirect_stdout(buf),
                ):
                    picked2 = git_download.prompt_destination_folder("systematic-debugging", item_kind="folder")
                self.assertEqual(Path(picked2).resolve(), dl_dir.resolve())
            finally:
                os.chdir(old_cwd)

    def test_windows_gui_picker_cancel_then_select_and_direct_pick(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            cwd_dir = tmp_root / "cwd"
            dl_dir = tmp_root / "dl"
            picked_dir = tmp_root / "ChosenViaExplorer"
            cwd_dir.mkdir()
            dl_dir.mkdir()
            picked_dir.mkdir()

            old_cwd = os.getcwd()
            os.chdir(cwd_dir)
            try:
                buf = io.StringIO()
                with (
                    patch.object(git_download, "_get_configured_paths", return_value=(str(dl_dir), "")),
                    patch.object(sys, "platform", "win32"),
                    # Lần 1 bấm chọn [3] (Explorer) nhưng Cancel (None), lần 2 chọn [3] và chọn picked_dir
                    patch("builtins.input", side_effect=["3", "3"]),
                    patch.object(git_download, "open_windows_folder_dialog", side_effect=[None, str(picked_dir)]),
                    contextlib.redirect_stdout(buf),
                ):
                    res = git_download.prompt_destination_folder("SKILL.md", item_kind="file")
                self.assertEqual(Path(res).resolve(), picked_dir.resolve())

                # Trường hợp dùng cờ --pick mở hộp thoại trực tiếp
                with (
                    patch.object(git_download, "_get_configured_paths", return_value=(str(dl_dir), "")),
                    patch.object(sys, "platform", "win32"),
                    patch.object(git_download, "open_windows_folder_dialog", return_value=str(picked_dir)) as mock_gui,
                    contextlib.redirect_stdout(buf),
                ):
                    res_direct = git_download.prompt_destination_folder(
                        "SKILL.md", item_kind="file", use_gui_directly=True
                    )
                mock_gui.assert_called_once()
                self.assertEqual(Path(res_direct).resolve(), picked_dir.resolve())
            finally:
                os.chdir(old_cwd)

    def test_custom_path_alias_file_rejection_mkdir_and_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            cwd_dir = tmp_root / "cwd"
            alias_dir = tmp_root / "AliasDest"
            existing_file = tmp_root / "already_file.txt"
            new_folder = tmp_root / "NewFolder"
            aliases_file = tmp_root / "open_aliases.json"

            cwd_dir.mkdir()
            alias_dir.mkdir()
            existing_file.write_text("hi", encoding="utf-8")
            aliases_file.write_text(json.dumps({"proj": str(alias_dir)}), encoding="utf-8")

            old_cwd = os.getcwd()
            os.chdir(cwd_dir)
            try:
                buf = io.StringIO()
                # Thử: số 99 không hợp lệ -> file có sẵn -> NewFolder từ chối tạo ('n') -> NewFolder đồng ý tạo ('y')
                inputs = [
                    "99",
                    str(existing_file),
                    f'"{new_folder}"',
                    "n",
                    f'"{new_folder}"',
                    "y",
                ]
                with (
                    patch.object(git_download, "_get_configured_paths", return_value=("", str(aliases_file))),
                    patch("builtins.input", side_effect=inputs),
                    contextlib.redirect_stdout(buf),
                ):
                    res = git_download.prompt_destination_folder("my-folder", item_kind="folder")

                self.assertEqual(Path(res).resolve(), new_folder.resolve())
                self.assertTrue(new_folder.is_dir())
                self.assertFalse((cwd_dir / "99").exists())

                # Kiểm tra @alias
                with (
                    patch.object(git_download, "_get_configured_paths", return_value=("", str(aliases_file))),
                    patch("builtins.input", side_effect=["@proj"]),
                    contextlib.redirect_stdout(buf),
                ):
                    res_alias = git_download.prompt_destination_folder("my-folder", item_kind="folder")
                self.assertEqual(Path(res_alias).resolve(), alias_dir.resolve())

                # Kiểm tra hủy với 'q' / 'quit'
                for cancel_key in ("q", "quit"):
                    with (
                        patch.object(git_download, "_get_configured_paths", return_value=("", "")),
                        patch("builtins.input", side_effect=[cancel_key]),
                        contextlib.redirect_stdout(buf),
                    ):
                        with self.assertRaises(SystemExit) as cm:
                            git_download.prompt_destination_folder("my-folder", item_kind="folder")
                        self.assertEqual(cm.exception.code, 0)
            finally:
                os.chdir(old_cwd)


class TestGitDownloadExecutionFlows(unittest.TestCase):
    def test_dl_folder_prompts_when_dest_omitted_and_skips_prompt_when_explicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            prompted_dest = tmp_root / "PromptedDest"
            explicit_dest = tmp_root / "ExplicitDest"
            prompted_dest.mkdir()
            explicit_dest.mkdir()

            def fake_subprocess_run(cmd, **kwargs):
                if cmd[:2] == ["git", "clone"]:
                    clone_dir = Path(cmd[7])
                    sub_dir = clone_dir / "skills" / "systematic-debugging"
                    sub_dir.mkdir(parents=True, exist_ok=True)
                    (sub_dir / "SKILL.md").write_text("# Debugging\n", encoding="utf-8")
                    # Tạo .git giả ở temp clone để chắc chắn output không copy .git sang đích
                    (clone_dir / ".git").mkdir(exist_ok=True)
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            buf = io.StringIO()
            # 1. Không truyền dest -> gọi prompt_destination_folder
            with (
                patch.object(git_download, "prompt_destination_folder", return_value=str(prompted_dest)) as mock_prompt,
                patch.object(git_download.subprocess, "run", side_effect=fake_subprocess_run),
                patch.object(sys, "argv", ["git_download.py", "dl-folder", SAMPLE_FOLDER_URL]),
                contextlib.redirect_stdout(buf),
            ):
                git_download.main()

            mock_prompt.assert_called_once_with(
                "systematic-debugging",
                item_kind="folder",
                use_gui_directly=False,
            )
            saved_folder = prompted_dest / "systematic-debugging"
            self.assertTrue((saved_folder / "SKILL.md").is_file())
            self.assertFalse((saved_folder / ".git").exists())

            # 2. Có truyền dest -> không gọi prompt_destination_folder
            with (
                patch.object(git_download, "prompt_destination_folder") as mock_prompt2,
                patch.object(git_download.subprocess, "run", side_effect=fake_subprocess_run),
                patch.object(sys, "argv", ["git_download.py", "dl-folder", SAMPLE_FOLDER_URL, str(explicit_dest)]),
                contextlib.redirect_stdout(buf),
            ):
                git_download.main()

            mock_prompt2.assert_not_called()
            self.assertTrue((explicit_dest / "systematic-debugging" / "SKILL.md").is_file())

    def test_dl_file_prompts_when_dest_omitted_and_handles_dot_in_folder_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            # Thư mục đích có dấu chấm (v1.1.2) — phải lưu thành <dest>/SKILL.md chứ không nhầm thành file v1.1.2
            dotted_folder = tmp_root / "v1.1.2"
            explicit_custom_file = tmp_root / "custom_dir" / "MY_SKILL.md"

            buf = io.StringIO()
            with (
                patch.object(git_download, "prompt_destination_folder", return_value=str(dotted_folder)) as mock_prompt,
                patch.object(git_download.urllib.request, "urlopen", return_value=_FakeHTTPResponse(b"# File content\n")),
                patch.object(sys, "argv", ["git_download.py", "dl-file", SAMPLE_FILE_URL]),
                contextlib.redirect_stdout(buf),
            ):
                git_download.main()

            mock_prompt.assert_called_once_with(
                "SKILL.md",
                item_kind="file",
                use_gui_directly=False,
            )
            saved_file = dotted_folder / "SKILL.md"
            self.assertTrue(saved_file.is_file())
            self.assertEqual(saved_file.read_bytes(), b"# File content\n")

            # Trường hợp user chủ động truyền tên file đích cụ thể qua CLI vẫn giữ nguyên
            with (
                patch.object(git_download, "prompt_destination_folder") as mock_prompt2,
                patch.object(git_download.urllib.request, "urlopen", return_value=_FakeHTTPResponse(b"custom\n")),
                patch.object(
                    sys,
                    "argv",
                    ["git_download.py", "dl-file", SAMPLE_FILE_URL, str(explicit_custom_file)],
                ),
                contextlib.redirect_stdout(buf),
            ):
                git_download.main()

            mock_prompt2.assert_not_called()
            self.assertEqual(explicit_custom_file.read_bytes(), b"custom\n")


if __name__ == "__main__":
    unittest.main()
