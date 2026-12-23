"""Automated unit tests cho tính năng `mod folder init-tree`."""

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

import main as mod_main
from features import init_folder_tree as ift
from features.registry import FEATURE_LOADERS
from features.system import _print_feature_description as pfd
from utils import inprocess, interactive_cli


class TestMultiLineBuffer(unittest.TestCase):
    def test_backspace_deletes_and_merges_previous_lines(self):
        buf = ift._MultiLineBuffer()
        for ch in "line1":
            buf.insert_char(ch)
        buf.newline()
        for ch in "line2":
            buf.insert_char(ch)
        buf.newline()
        self.assertEqual(buf.lines, ["line1", "line2", ""])
        self.assertEqual((buf.row, buf.col), (2, 0))

        # Backspace ở đầu dòng trống -> xóa dòng 3, nhảy về cuối dòng 2
        buf.backspace()
        self.assertEqual(buf.lines, ["line1", "line2"])
        self.assertEqual((buf.row, buf.col), (1, 5))

        # Di chuyển về đầu dòng 2 rồi Backspace -> gộp dòng 2 lên cuối dòng 1
        buf.move_home()
        self.assertEqual((buf.row, buf.col), (1, 0))
        buf.backspace()
        self.assertEqual(buf.lines, ["line1line2"])
        self.assertEqual((buf.row, buf.col), (0, 5))

    def test_navigation_delete_and_line_clear(self):
        buf = ift._MultiLineBuffer(["abc", "def", "ghi"])
        buf.move_up()
        self.assertEqual((buf.row, buf.col), (1, 3))
        # Delete ở cuối dòng 2 -> gộp dòng 3 lên
        buf.delete()
        self.assertEqual(buf.lines, ["abc", "defghi"])

        # Left/Right xuyên biên dòng
        buf.move_home()
        buf.move_left()
        self.assertEqual((buf.row, buf.col), (0, 3))
        buf.move_right()
        self.assertEqual((buf.row, buf.col), (1, 0))

        # Tab được chuyển thành 4 spaces
        buf.insert_char("\t")
        self.assertEqual(buf.lines[1], "    defghi")

        # Ctrl+U xóa nội dung dòng hiện tại trước, nhấn lần 2 xóa dòng trống
        buf.delete_current_line()
        self.assertEqual(buf.lines, ["abc", ""])
        buf.delete_current_line()
        self.assertEqual(buf.lines, ["abc"])
        self.assertEqual((buf.row, buf.col), (0, 3))

    def test_end_boundary_detection(self):
        buf = ift._MultiLineBuffer(["root\\", "├── a.txt", "/end"])
        self.assertEqual(buf.current_line_command(), "/end")
        self.assertTrue(buf.is_at_end_boundary())
        self.assertEqual(buf.content_before_current_line(), "root\\\n├── a.txt")

        buf2 = ift._MultiLineBuffer(["root\\", "/end", "└── b.txt"])
        buf2.row = 1
        buf2.col = 4
        self.assertFalse(buf2.is_at_end_boundary())

    def test_layout_and_render_stay_within_terminal_bounds(self):
        long_text = "a" * 120
        chunks, cvr, cvc = ift._layout_logical_line(long_text, prefix_w=6, wrap_w=40, cursor_col=120)
        self.assertGreater(len(chunks), 1)
        self.assertEqual(cvr, len(chunks) - 1)
        self.assertLessEqual(cvc, 40)

        # Kiểm tra ký tự wide (CJK)
        wide_chunks, _, wide_cvc = ift._layout_logical_line("中" * 15, prefix_w=6, wrap_w=24, cursor_col=15)
        self.assertGreater(len(wide_chunks), 1)
        self.assertLessEqual(wide_cvc, 24)

        buf = ift._MultiLineBuffer([f"line-{i}" for i in range(40)])
        frame, cursor_vrow = ift._render_editor_frame(buf, prev_cursor_vrow=0, term_cols=80, term_rows=12)
        self.assertIn("↑", frame)
        self.assertLess(cursor_vrow, 12)


class TestParseAndCreateFolderTree(unittest.TestCase):
    def test_user_photobooth_example_parses_and_creates_empty_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Photobooth" / "testing"
            tree_text = f"""\
{root}\\
├── wasm\\
│   ├── image_info.cpp          # Code C++ + OpenCV cực gọn
│   └── Dockerfile              # Build OpenCV tĩnh + em++
└── web\\                        # App React + Vite (tạo ở Bước 3)
    ├── public\\
    │   └── wasm\\
    │       ├── image_info.js   # Glue JS copy từ Docker ra
    │       └── image_info.wasm # Binary WASM copy từ Docker ra
    └── src\\
        ├── useImageInfoWasm.ts # Hook nạp & gọi WASM
        └── App.tsx             # Upload ảnh & xem kết quả
"""
            parsed = ift.parse_folder_tree(tree_text)
            self.assertEqual(parsed.errors, [])
            self.assertEqual(parsed.root_path, root)

            report = ift.create_tree_entries(parsed)
            self.assertFalse(report.has_failures)

            expected_dirs = [
                root,
                root / "wasm",
                root / "web",
                root / "web" / "public",
                root / "web" / "public" / "wasm",
                root / "web" / "src",
            ]
            expected_files = [
                root / "wasm" / "image_info.cpp",
                root / "wasm" / "Dockerfile",
                root / "web" / "public" / "wasm" / "image_info.js",
                root / "web" / "public" / "wasm" / "image_info.wasm",
                root / "web" / "src" / "useImageInfoWasm.ts",
                root / "web" / "src" / "App.tsx",
            ]

            for d in expected_dirs:
                self.assertTrue(d.is_dir(), f"Thiếu thư mục: {d}")
            for f in expected_files:
                self.assertTrue(f.is_file(), f"Thiếu file: {f}")
                self.assertEqual(f.stat().st_size, 0, f"File không rỗng: {f}")

            self.assertEqual(len(report.created_dirs), len(expected_dirs))
            self.assertEqual(len(report.created_files), len(expected_files))

    def test_single_line_dir_and_file_and_ascii_tree_and_nbsp(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            # 1. Single-line folder
            p1 = ift.parse_folder_tree(f'"{base / "single_dir"}\\"')
            r1 = ift.create_tree_entries(p1)
            self.assertFalse(r1.has_failures)
            self.assertTrue((base / "single_dir").is_dir())

            # 2. Single-line file
            p2 = ift.parse_folder_tree(str(base / "nested" / "hello.py"))
            r2 = ift.create_tree_entries(p2)
            self.assertFalse(r2.has_failures)
            self.assertTrue((base / "nested" / "hello.py").is_file())
            self.assertEqual((base / "nested" / "hello.py").stat().st_size, 0)

            # 3. ASCII tree + markdown fence + comment lines + nbsp + dot-dir with children + dotfile
            nb = "\u00a0"
            ascii_tree = "\n".join(
                [
                    "```text",
                    f"{base / 'ascii_app'}",
                    f"+---v1.0{nb*2}# folder có dấu chấm nhưng có con",
                    "|   +---.env",
                    f"|   \\---src/main.ts",
                    "|   ",
                    "# comment thuần trong cây",
                    "\\---README.md",
                    "```",
                ]
            )
            p3 = ift.parse_folder_tree(ascii_tree)
            self.assertEqual(p3.errors, [])
            r3 = ift.create_tree_entries(p3)
            self.assertFalse(r3.has_failures)
            self.assertTrue((base / "ascii_app" / "v1.0").is_dir())
            self.assertTrue((base / "ascii_app" / "v1.0" / ".env").is_file())
            self.assertTrue((base / "ascii_app" / "v1.0" / "src" / "main.ts").is_file())
            self.assertTrue((base / "ascii_app" / "README.md").is_file())

    def test_tree_without_root_uses_default_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            tree_text = "├── a.txt\n└── sub/\n    └── b.txt\n"
            parsed = ift.parse_folder_tree(tree_text, default_root=base)
            self.assertEqual(parsed.errors, [])
            report = ift.create_tree_entries(parsed)
            self.assertFalse(report.has_failures)
            self.assertTrue((base / "a.txt").is_file())
            self.assertTrue((base / "sub" / "b.txt").is_file())

    def test_reports_failures_and_never_overwrites_existing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "mixed"
            root.mkdir()
            existing_file = root / "keep.txt"
            existing_file.write_text("do not overwrite", encoding="utf-8")

            # Tạo sẵn thư mục trùng tên file mà cây muốn khởi tạo
            conflict_dir = root / "blocked.txt"
            conflict_dir.mkdir()

            # Tạo sẵn file trùng tên thư mục cha mà cây muốn khởi tạo
            parent_is_file = root / "parent_file"
            parent_is_file.write_text("i am a file", encoding="utf-8")

            tree_text = f"""\
{root}\\
├── keep.txt
├── ok.txt
├── blocked.txt
├── parent_file\\
│   └── child.txt
├── bad:name.txt
├── CON.txt
└── ..\\escape.txt
"""
            parsed = ift.parse_folder_tree(tree_text)
            report = ift.create_tree_entries(parsed)

            self.assertTrue(report.has_failures)
            self.assertEqual(existing_file.read_text(encoding="utf-8"), "do not overwrite")
            self.assertIn(existing_file, report.skipped_files)
            self.assertTrue((root / "ok.txt").is_file())
            self.assertEqual((root / "ok.txt").stat().st_size, 0)

            failed_targets = " | ".join(path for path, _ in report.failed_files)
            self.assertIn("blocked.txt", failed_targets)
            self.assertIn("child.txt", failed_targets)
            self.assertIn("bad:name.txt", failed_targets)
            self.assertIn("CON.txt", failed_targets)
            self.assertIn("escape.txt", failed_targets)

            out_buf = io.StringIO()
            with contextlib.redirect_stdout(out_buf):
                ift._print_report(report)
            output = out_buf.getvalue()
            self.assertIn("Không thể khởi tạo empty", output)
            self.assertIn("blocked.txt", output)

    def test_os_error_when_creating_file_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "perm_test"
            parsed = ift.parse_folder_tree(f"{root}\\\n├── good.txt\n└── fail.txt\n")
            real_open = open

            def flaky_open(file, mode="r", *args, **kwargs):
                if str(file).endswith("fail.txt") and "x" in mode:
                    raise PermissionError(13, "Permission denied")
                return real_open(file, mode, *args, **kwargs)

            with patch("builtins.open", side_effect=flaky_open):
                report = ift.create_tree_entries(parsed)

            self.assertTrue(report.has_failures)
            self.assertTrue((root / "good.txt").is_file())
            self.assertEqual(len(report.failed_files), 1)
            self.assertIn("fail.txt", report.failed_files[0][0])


class TestInitTreeCLIIntegration(unittest.TestCase):
    def test_registered_in_dispatcher_registry_interactive_and_info(self):
        self.assertIn("init_folder_tree", FEATURE_LOADERS)
        self.assertIn("init-tree", interactive_cli.TYPE_ACTION_MAP["folder"])

        info_buf = io.StringIO()
        with contextlib.redirect_stdout(info_buf):
            rc = inprocess.run_inprocess(
                lambda: pfd.print_feature_description("folder", "init-tree"),
                "info",
            )
        self.assertEqual(rc, 0)
        self.assertIn("init-tree", info_buf.getvalue())

    def test_main_fallback_end_and_quit(self):
        # /quit -> thoát 0, không tạo gì
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "should_not_exist"
            out_buf = io.StringIO()
            with patch("builtins.input", side_effect=[f"{target}\\", "/quit"]), contextlib.redirect_stdout(out_buf):
                with self.assertRaises(SystemExit) as cm:
                    ift.main([])
            self.assertEqual(cm.exception.code, 0)
            self.assertFalse(target.exists())

            # /end -> tạo cấu trúc thành công
            with patch(
                "builtins.input",
                side_effect=[f"{target}\\", "└── app.py", "/end"],
            ), contextlib.redirect_stdout(out_buf):
                with self.assertRaises(SystemExit) as cm2:
                    mod_main.dispatch_command(["folder", "init-tree"])
            self.assertEqual(cm2.exception.code, 0)
            self.assertTrue((target / "app.py").is_file())
            self.assertEqual((target / "app.py").stat().st_size, 0)

    def test_main_returns_nonzero_when_file_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "bad_tree"
            out_buf = io.StringIO()
            with patch(
                "builtins.input",
                side_effect=[f"{target}\\", "├── bad:file.txt", "/end"],
            ), contextlib.redirect_stdout(out_buf):
                with self.assertRaises(SystemExit) as cm:
                    ift.main([])
            self.assertEqual(cm.exception.code, 1)
            self.assertIn("bad:file.txt", out_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
