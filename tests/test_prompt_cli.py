"""Automated unit tests cho nhóm lệnh `mod prompt` (src/features/prompt_cli.py)."""

import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import main as mod_main  # noqa: E402
from features import prompt_cli  # noqa: E402


SAMPLE_PROMPTS_TEXT = """\ufeff# Header comment before first prompt
# Ignored line

@@@ Giới thiệu công nghệ rất dài cần giữ nguyên toàn bộ tiêu đề khi liệt kê
Hãy giới thiệu chi tiết về "{{tên công nghệ}}".
Dòng thứ hai mô tả bối cảnh.

@@@ Viết caption TikTok
Bạn là một tiktoker chuyên nghiệp.
Viết caption ngắn gọn kèm hashtag.

@@@ Đọc file để nắm bối cảnh
Đọc file nguồn để hiểu kiến trúc dự án.

@@@ Đọc file để nắm bối cảnh
Đọc toàn bộ test và tài liệu gửi kèm.

@@@ Phân tích ảnh chân dung siêu dài
""" + ("Đây là đoạn văn bản mẫu rất dài dùng để kiểm tra chức năng cắt gọn preview nội dung. " * 6) + '\nTừ khóa ẩn cuối bài: GEMINI_SECRET_MARKER.\n\n@@@ Redesign UI với nhiều biến\nHãy sửa phần {{ phần muốn redesign }} theo hướng {{ hướng redesign muốn làm }} với công cụ {{tên công nghệ}}.\n'


class TestPromptParsingAndPreview(unittest.TestCase):
    def test_parse_prompts_text_preserves_multiline_and_skips_comments(self):
        items = prompt_cli.parse_prompts_text(SAMPLE_PROMPTS_TEXT)
        self.assertEqual(len(items), 6)
        self.assertEqual(
            items[0].title,
            "Giới thiệu công nghệ rất dài cần giữ nguyên toàn bộ tiêu đề khi liệt kê",
        )
        self.assertEqual(
            items[0].content,
            'Hãy giới thiệu chi tiết về "{{tên công nghệ}}".\nDòng thứ hai mô tả bối cảnh.',
        )
        self.assertEqual(items[1].title, "Viết caption TikTok")
        self.assertIn("GEMINI_SECRET_MARKER", items[4].content)
        self.assertIn("{{ phần muốn redesign }}", items[5].content)

    def test_ls_and_list_show_full_title_and_partial_content_with_key_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prompts_dir = base / "prompts"
            prompts_dir.mkdir()
            (prompts_dir / "prompts.txt").write_text(SAMPLE_PROMPTS_TEXT, encoding="utf-8")

            with patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)):
                for action in ("ls", "list"):
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit) as cm:
                        prompt_cli.main([action])
                    self.assertEqual(cm.exception.code, 0)
                    out = buf.getvalue()
                    self.assertIn(
                        "Giới thiệu công nghệ rất dài cần giữ nguyên toàn bộ tiêu đề khi liệt kê",
                        out,
                    )
                    self.assertNotIn("GEMINI_SECRET_MARKER", out)

                buf_key = io.StringIO()
                with contextlib.redirect_stdout(buf_key), self.assertRaises(SystemExit) as cm_key:
                    prompt_cli.main(["list", "-k", "GEMINI_SECRET_MARKER"])
                self.assertEqual(cm_key.exception.code, 0)
                out_key = buf_key.getvalue()
                self.assertIn("Phân tích ảnh chân dung siêu dài", out_key)
                self.assertIn("GEMINI_SECRET_MARKER", out_key)
                self.assertNotIn("Viết caption TikTok", out_key)

    def test_print_interactive_full_detail_and_key_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prompts_dir = base / "prompts"
            prompts_dir.mkdir()
            (prompts_dir / "prompts.txt").write_text(SAMPLE_PROMPTS_TEXT, encoding="utf-8")

            # 1. `prompt print` không cờ: menu tương tác, từ chối input sai, in đầy đủ title + toàn bộ content dài
            buf = io.StringIO()
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                patch("builtins.input", side_effect=["abc", "99", "5"]),
                contextlib.redirect_stdout(buf),
                self.assertRaises(SystemExit) as cm,
            ):
                prompt_cli.main(["print"])
            self.assertEqual(cm.exception.code, 0)
            out = buf.getvalue()
            self.assertIn("Index không hợp lệ", out)
            self.assertIn("Phân tích ảnh chân dung siêu dài", out)
            self.assertIn("GEMINI_SECRET_MARKER", out)
            self.assertIn("Đây là đoạn văn bản mẫu rất dài", out)

            # 2. `prompt print -k`: menu chỉ chứa các prompt khớp keyword, chọn theo index của menu lọc
            buf_key = io.StringIO()
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                patch("builtins.input", side_effect=["2", "1"]),
                contextlib.redirect_stdout(buf_key),
                self.assertRaises(SystemExit) as cm_key,
            ):
                prompt_cli.main(["print", "-k", "GEMINI_SECRET_MARKER"])
            self.assertEqual(cm_key.exception.code, 0)
            out_key = buf_key.getvalue()
            self.assertIn("Index không hợp lệ", out_key)
            self.assertIn("Phân tích ảnh chân dung siêu dài", out_key)
            self.assertIn("GEMINI_SECRET_MARKER", out_key)
            self.assertNotIn("Viết caption TikTok", out_key)

    def test_seek_searches_title_and_content_case_insensitively(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prompts_dir = base / "prompts"
            prompts_dir.mkdir()
            (prompts_dir / "prompts.txt").write_text(SAMPLE_PROMPTS_TEXT, encoding="utf-8")

            buf = io.StringIO()
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                contextlib.redirect_stdout(buf),
                self.assertRaises(SystemExit) as cm,
            ):
                prompt_cli.main(["seek", "gemini_secret_marker"])
            self.assertEqual(cm.exception.code, 0)
            out = buf.getvalue()
            self.assertIn("Phân tích ảnh chân dung siêu dài", out)
            self.assertIn("Nội dung", out)

            buf_missing = io.StringIO()
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                contextlib.redirect_stdout(buf_missing),
                self.assertRaises(SystemExit) as cm_missing,
            ):
                prompt_cli.main(["seek"])
            self.assertEqual(cm_missing.exception.code, 1)


class TestPromptAddAndOpen(unittest.TestCase):
    def test_add_interactive_supports_multiline_and_blank_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prompts_dir = base / "prompts"
            prompts_dir.mkdir()
            prompts_txt = prompts_dir / "prompts.txt"
            prompts_txt.write_text("@@@ Existing Prompt\nNội dung cũ.\n", encoding="utf-8")

            inputs = iter(
                [
                    "Existing Prompt",  # trùng tiêu đề -> từ chối
                    "n",
                    "Prompt Đa Dòng Mới",  # tiêu đề hợp lệ
                    "Dòng 1: Giới thiệu",
                    "",  # dòng trống bên trong prompt
                    "Dòng 3: Chi tiết {{bien}}",
                    "/end",
                ]
            )
            buf = io.StringIO()
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                patch("builtins.input", side_effect=inputs),
                contextlib.redirect_stdout(buf),
                self.assertRaises(SystemExit) as cm,
            ):
                prompt_cli.main(["add"])
            self.assertEqual(cm.exception.code, 0)

            parsed = prompt_cli.parse_prompts_text(prompts_txt.read_text(encoding="utf-8"))
            self.assertEqual(len(parsed), 2)
            self.assertEqual(parsed[1].title, "Prompt Đa Dòng Mới")
            self.assertEqual(
                parsed[1].content,
                "Dòng 1: Giới thiệu\n\nDòng 3: Chi tiết {{bien}}",
            )

    def test_add_initializes_prompts_file_when_missing_and_blocks_separator_in_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            inputs = iter(
                [
                    "Prompt Đầu Tiên",
                    "Nội dung hợp lệ dòng 1",
                    "@@@ fake header inside body",  # bị cảnh báo & bỏ qua
                    "Nội dung hợp lệ dòng 2",
                    "/end",
                ]
            )
            buf = io.StringIO()
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                patch("builtins.input", side_effect=inputs),
                contextlib.redirect_stdout(buf),
                self.assertRaises(SystemExit) as cm,
            ):
                prompt_cli.main(["add"])
            self.assertEqual(cm.exception.code, 0)

            prompts_txt = base / "prompts" / "prompts.txt"
            self.assertTrue(prompts_txt.is_file())
            parsed = prompt_cli.parse_prompts_text(prompts_txt.read_text(encoding="utf-8"))
            self.assertEqual(len(parsed), 1)
            self.assertEqual(parsed[0].content, "Nội dung hợp lệ dòng 1\nNội dung hợp lệ dòng 2")

    def test_prompt_open_launches_explorer(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prompts_dir = base / "prompts"
            prompts_dir.mkdir()

            buf = io.StringIO()
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                patch.object(prompt_cli.subprocess, "Popen") as mock_popen,
                contextlib.redirect_stdout(buf),
                self.assertRaises(SystemExit) as cm,
            ):
                mod_main.dispatch_command(["prompt", "open"])
            self.assertEqual(cm.exception.code, 0)
            mock_popen.assert_called_once_with(["explorer.exe", str(prompts_dir.resolve())])

    def test_add_quit_and_eof_exit_without_saving_and_no_ctrlz_hint(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prompts_dir = base / "prompts"
            prompts_dir.mkdir()
            prompts_txt = prompts_dir / "prompts.txt"
            initial_text = "@@@ Existing\nGiữ nguyên.\n"
            prompts_txt.write_text(initial_text, encoding="utf-8")

            # 1. Thoát bằng `/quit` khi nhập tiêu đề
            buf1 = io.StringIO()
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                patch("builtins.input", side_effect=["/quit"]) as mock_input1,
                contextlib.redirect_stdout(buf1),
                self.assertRaises(SystemExit) as cm1,
            ):
                prompt_cli.main(["add"])
            self.assertEqual(cm1.exception.code, 0)
            self.assertEqual(prompts_txt.read_text(encoding="utf-8"), initial_text)
            self.assertIn("/quit", mock_input1.call_args.args[0])
            self.assertNotIn("/cancel", mock_input1.call_args.args[0])

            # 2. Thoát bằng `/quit` giữa chừng khi đang nhập content -> không lưu
            buf2 = io.StringIO()
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                patch("builtins.input", side_effect=["Tiêu đề mới", "Dòng nháp 1", "/quit"]),
                contextlib.redirect_stdout(buf2),
                self.assertRaises(SystemExit) as cm2,
            ):
                prompt_cli.main(["add"])
            self.assertEqual(cm2.exception.code, 0)
            self.assertNotIn("Ctrl+Z", buf2.getvalue())
            self.assertNotIn("/cancel", buf2.getvalue())
            self.assertIn("/end", buf2.getvalue())
            self.assertIn("/quit", buf2.getvalue())
            self.assertEqual(prompts_txt.read_text(encoding="utf-8"), initial_text)

            # 3. Gặp EOF (như Ctrl+Z + Enter) khi chưa gõ `/end` -> KHÔNG tự động lưu
            buf3 = io.StringIO()
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                patch("builtins.input", side_effect=["Tiêu đề EOF", "Dòng nháp EOF", EOFError()]),
                contextlib.redirect_stdout(buf3),
                self.assertRaises(SystemExit) as cm3,
            ):
                prompt_cli.main(["add"])
            self.assertEqual(cm3.exception.code, 0)
            self.assertEqual(prompts_txt.read_text(encoding="utf-8"), initial_text)

    def test_prompt_edit_inline_replaces_content_and_respects_quit(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prompts_dir = base / "prompts"
            prompts_dir.mkdir()
            prompts_txt = prompts_dir / "prompts.txt"
            prompts_txt.write_text(SAMPLE_PROMPTS_TEXT, encoding="utf-8")

            # 1. Chọn prompt trùng tên thứ 2 (#4: index 4 trong SAMPLE_PROMPTS_TEXT) bằng số index và thay content đa dòng
            buf1 = io.StringIO()
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                patch(
                    "builtins.input",
                    side_effect=[
                        "Đọc file để nắm bối cảnh",  # trùng #3 và #4 -> nhắc chọn index
                        "4",
                        "Nội dung thay thế dòng 1",
                        "",
                        "Nội dung thay thế dòng 3",
                        "/end",
                    ],
                ),
                contextlib.redirect_stdout(buf1),
                self.assertRaises(SystemExit) as cm1,
            ):
                prompt_cli.main(["edit", "--inline"])
            self.assertEqual(cm1.exception.code, 0)
            self.assertIn("trùng tiêu đề", buf1.getvalue())

            updated_raw = prompts_txt.read_text(encoding="utf-8")
            self.assertTrue(updated_raw.startswith("\ufeff# Header comment before first prompt") or updated_raw.startswith("# Header comment before first prompt"))
            parsed = prompt_cli.parse_prompts_text(updated_raw)
            self.assertEqual(len(parsed), 6)
            self.assertEqual(parsed[2].content, "Đọc file nguồn để hiểu kiến trúc dự án.")
            self.assertEqual(parsed[3].title, "Đọc file để nắm bối cảnh")
            self.assertEqual(parsed[3].content, "Nội dung thay thế dòng 1\n\nNội dung thay thế dòng 3")
            self.assertEqual(parsed[5].title, "Redesign UI với nhiều biến")

            # 2. `/quit` giữa chừng khi sửa inline -> giữ nguyên file cũ
            before_quit = updated_raw
            buf2 = io.StringIO()
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                patch("builtins.input", side_effect=["1", "Thay đổi nháp", "/quit"]),
                contextlib.redirect_stdout(buf2),
                self.assertRaises(SystemExit) as cm2,
            ):
                prompt_cli.main(["edit", "--inline"])
            self.assertEqual(cm2.exception.code, 0)
            self.assertEqual(prompts_txt.read_text(encoding="utf-8"), before_quit)

            # 3. `edit --inline -k`: sửa prompt cuối cùng của file
            buf3 = io.StringIO()
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                patch("builtins.input", side_effect=["1", "Nội dung cuối mới", "/end"]),
                contextlib.redirect_stdout(buf3),
                self.assertRaises(SystemExit) as cm3,
            ):
                prompt_cli.main(["edit", "--inline", "-k", "Redesign UI"])
            self.assertEqual(cm3.exception.code, 0)
            parsed_after = prompt_cli.parse_prompts_text(prompts_txt.read_text(encoding="utf-8"))
            self.assertEqual(parsed_after[5].content, "Nội dung cuối mới")

    def test_multiline_content_uses_shared_editor_and_retries_on_separator_line(self):
        # Giả lập TTY editor trả về nội dung có dòng `@@@` ở lần 1 -> giữ nguyên buffer để sửa dòng #2 ở lần 2
        captured_calls: list[dict] = []

        def fake_read_multiline(**kwargs):
            captured_calls.append(kwargs)
            if len(captured_calls) == 1:
                return "Dòng 1\n@@@ lỗi\nDòng 3"
            return "Dòng 1\nDòng 2 đã sửa\nDòng 3"

        buf = io.StringIO()
        with (
            patch.object(prompt_cli, "read_multiline_input", side_effect=fake_read_multiline),
            contextlib.redirect_stdout(buf),
        ):
            content = prompt_cli._read_multiline_prompt_content(
                heading="Nhập content:",
                cancel_msg="Đã hủy.",
            )

        self.assertEqual(content, "Dòng 1\nDòng 2 đã sửa\nDòng 3")
        self.assertEqual(len(captured_calls), 2)
        self.assertEqual(captured_calls[1]["initial_lines"], ["Dòng 1", "@@@ lỗi", "Dòng 3"])
        self.assertEqual(captured_calls[1]["initial_row"], 1)
        self.assertIn("Backspace", buf.getvalue())
        self.assertIn("dòng #2", buf.getvalue())


class TestPromptCopy(unittest.TestCase):
    def _setup_prompts_dir(self, tmp: str) -> Path:
        base = Path(tmp)
        prompts_dir = base / "prompts"
        prompts_dir.mkdir()
        (prompts_dir / "prompts.txt").write_text(SAMPLE_PROMPTS_TEXT, encoding="utf-8")
        return base

    def test_copy_interactive_accepts_index_or_exact_case_insensitive_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = self._setup_prompts_dir(tmp)
            copied: list[str] = []
            buf = io.StringIO()

            # 1. Chọn theo index sau khi nhập sai 1 lần (không khớp chuỗi con)
            inputs_idx = iter(["caption", "2"])
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                patch.object(prompt_cli, "copy_text_to_clipboard", side_effect=copied.append),
                patch("builtins.input", side_effect=inputs_idx),
                contextlib.redirect_stdout(buf),
                self.assertRaises(SystemExit) as cm,
            ):
                prompt_cli.main(["copy"])
            self.assertEqual(cm.exception.code, 0)
            self.assertIn("Không khớp", buf.getvalue())
            self.assertEqual(len(copied), 1)
            self.assertIn("tiktoker", copied[0])

            # 2. Chọn theo đúng tiêu đề (case-insensitive)
            copied.clear()
            inputs_title = iter(["VIẾT CAPTION TIKTOK"])
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                patch.object(prompt_cli, "copy_text_to_clipboard", side_effect=copied.append),
                patch("builtins.input", side_effect=inputs_title),
                contextlib.redirect_stdout(buf),
                self.assertRaises(SystemExit) as cm2,
            ):
                prompt_cli.main(["copy"])
            self.assertEqual(cm2.exception.code, 0)
            self.assertEqual(len(copied), 1)
            self.assertIn("tiktoker", copied[0])

    def test_copy_with_positional_title_single_vs_multiple_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = self._setup_prompts_dir(tmp)
            copied: list[str] = []
            buf = io.StringIO()

            # Khớp duy nhất 1 tiêu đề -> copy thẳng không cần menu
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                patch.object(prompt_cli, "copy_text_to_clipboard", side_effect=copied.append),
                contextlib.redirect_stdout(buf),
                self.assertRaises(SystemExit) as cm,
            ):
                prompt_cli.main(["copy", "caption", "tiktok"])
            self.assertEqual(cm.exception.code, 0)
            self.assertEqual(len(copied), 1)
            self.assertIn("tiktoker", copied[0])

            # Khớp >= 2 tiêu đề ("đọc file") -> tự chuyển sang logic `prompt copy --key "đọc file"`
            copied.clear()
            buf2 = io.StringIO()
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                patch.object(prompt_cli, "copy_text_to_clipboard", side_effect=copied.append),
                patch("builtins.input", side_effect=["2"]),
                contextlib.redirect_stdout(buf2),
                self.assertRaises(SystemExit) as cm2,
            ):
                prompt_cli.main(["copy", "đọc", "file"])
            self.assertEqual(cm2.exception.code, 0)
            self.assertEqual(copied, ["Đọc toàn bộ test và tài liệu gửi kèm."])

    def test_copy_with_key_filters_by_title_or_content_and_uses_menu_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = self._setup_prompts_dir(tmp)
            copied: list[str] = []
            buf = io.StringIO()

            # Keyword nằm trong nội dung của prompt thứ 5 (thành [1] trong menu lọc)
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                patch.object(prompt_cli, "copy_text_to_clipboard", side_effect=copied.append),
                patch("builtins.input", side_effect=["1"]),
                contextlib.redirect_stdout(buf),
                self.assertRaises(SystemExit) as cm,
            ):
                prompt_cli.main(["copy", "--key", "gemini_secret_marker"])
            self.assertEqual(cm.exception.code, 0)
            self.assertEqual(len(copied), 1)
            self.assertIn("GEMINI_SECRET_MARKER", copied[0])

    def test_copy_replaces_placeholders_with_value_and_place_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = self._setup_prompts_dir(tmp)
            copied: list[str] = []
            buf = io.StringIO()

            # 1. `--value` kết hợp `[prompt title]` (kể cả chuỗi có backslash Windows `\1`)
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                patch.object(prompt_cli, "copy_text_to_clipboard", side_effect=copied.append),
                contextlib.redirect_stdout(buf),
                self.assertRaises(SystemExit) as cm,
            ):
                prompt_cli.main(["copy", "Giới thiệu công nghệ", "--value", r"C:\Work\1\FastAPI"])
            self.assertEqual(cm.exception.code, 0)
            self.assertEqual(
                copied[0],
                'Hãy giới thiệu chi tiết về "C:\\Work\\1\\FastAPI".\nDòng thứ hai mô tả bối cảnh.',
            )
            self.assertIn("1", buf.getvalue())

            # 2. `--place` thay nhiều placeholder {{ ... }} có dấu cách bên trong và chọn qua `--key`
            copied.clear()
            buf2 = io.StringIO()
            with (
                patch.object(prompt_cli, "TEMPLATE_REPLACER_FOLDER", str(base)),
                patch.object(prompt_cli, "copy_text_to_clipboard", side_effect=copied.append),
                patch("builtins.input", side_effect=["1"]),
                contextlib.redirect_stdout(buf2),
                self.assertRaises(SystemExit) as cm2,
            ):
                prompt_cli.main(["copy", "-k", "Redesign UI", "--place", "X"])
            self.assertEqual(cm2.exception.code, 0)
            self.assertEqual(copied[0], "Hãy sửa phần X theo hướng X với công cụ X.")
            self.assertIn("3", buf2.getvalue())


if __name__ == "__main__":
    unittest.main()
