"""Unit tests cho `features.skill_add` (`mod skill add <folder|zip|rar> [--category <cat>]`)."""

from __future__ import annotations

import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from features import skill_add  # noqa: E402


def _write_skill(skill_dir: Path, name: str, description: str = "Demo description", off_invo: bool = False) -> None:
    skill_dir.mkdir(parents=True, exist_ok=True)
    extra = "disable-model-invocation: true\n" if off_invo else ""
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n{extra}---\n\n# {name}\n",
        encoding="utf-8",
    )
    (skill_dir / "helper.txt").write_text("helper", encoding="utf-8")


class TestSkillAddValidationAndParsing(unittest.TestCase):
    def test_parse_args_and_validate_source_types(self):
        self.assertEqual(skill_add.parse_args(["C:/tmp/bundle.zip"]), ("C:/tmp/bundle.zip", None))
        self.assertEqual(
            skill_add.parse_args(["C:/tmp/bundle.rar", "--category", "outside"]),
            ("C:/tmp/bundle.rar", "outside"),
        )
        self.assertEqual(
            skill_add.parse_args(["--category=my-skill", "C:/tmp/folder"]),
            ("C:/tmp/folder", "my-skill"),
        )

        with self.assertRaises(ValueError):
            skill_add.parse_args([])
        with self.assertRaises(ValueError):
            skill_add.parse_args(["a", "--category"])
        with self.assertRaises(ValueError):
            skill_add.parse_args(["a", "b"])
        with self.assertRaises(ValueError):
            skill_add.parse_args(["a", "--unknown"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "folder_src"
            zip_file = root / "pack.ZIP"
            rar_file = root / "pack.RaR"
            txt_file = root / "notes.txt"
            seven_z = root / "pack.7z"

            folder.mkdir()
            zip_file.write_bytes(b"zip")
            rar_file.write_bytes(b"rar")
            txt_file.write_text("hi", encoding="utf-8")
            seven_z.write_bytes(b"7z")

            self.assertEqual(skill_add.validate_and_classify_source(str(folder))[1], "folder")
            self.assertEqual(skill_add.validate_and_classify_source(str(zip_file))[1], "zip")
            self.assertEqual(skill_add.validate_and_classify_source(str(rar_file))[1], "rar")

            for bad in (txt_file, seven_z):
                with self.assertRaises(ValueError):
                    skill_add.validate_and_classify_source(str(bad))

            with self.assertRaises(FileNotFoundError):
                skill_add.validate_and_classify_source(str(root / "does_not_exist"))

    def test_zip_slip_traversal_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evil_zip = root / "evil.zip"
            out_dir = root / "out"
            out_dir.mkdir()

            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("../../outside_evil.txt", "pwned")

            with self.assertRaises(ValueError):
                skill_add.extract_zip_safely(evil_zip, out_dir)


class TestSkillAddDiscoveryAndExecution(unittest.TestCase):
    def test_add_single_skill_folder_directly_and_prompt_category(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills_repo = root / "SKILLs"
            (skills_repo / "my-skill").mkdir(parents=True)
            (skills_repo / "outside-skill").mkdir(parents=True)

            src_skill = root / "downloads" / "cool-skill"
            _write_skill(src_skill, "cool-skill", "Cool test skill")
            # Nằm trong .git bên trong nguồn phải bị bỏ qua khi copy
            (src_skill / ".git").mkdir()
            (src_skill / ".git" / "config").write_text("git", encoding="utf-8")

            buf = io.StringIO()
            with (
                patch.object(skill_add, "SKILLS_FOLDER_PATH", str(skills_repo)),
                patch("builtins.input", side_effect=["2"]),
                contextlib.redirect_stdout(buf),
            ):
                with self.assertRaises(SystemExit) as cm:
                    skill_add.main(["add", str(src_skill)])
                self.assertEqual(cm.exception.code, 0)

            dest = skills_repo / "outside-skill" / "cool-skill"
            self.assertTrue((dest / "SKILL.md").is_file())
            self.assertTrue((dest / "helper.txt").is_file())
            self.assertFalse((dest / ".git").exists())
            self.assertIn("1 skill hợp lệ", buf.getvalue())

    def test_add_multi_skill_folder_prompts_category_per_skill(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills_repo = root / "SKILLs"
            (skills_repo / "my-skill").mkdir(parents=True)
            (skills_repo / "outside-skill").mkdir(parents=True)

            pack = root / "multi_pack"
            _write_skill(pack / "alpha-skill", "alpha-skill", "Alpha")
            _write_skill(pack / "nested" / ".agents" / "skills" / "beta-skill", "beta-skill", "Beta", off_invo=True)
            # Bỏ qua node_modules / thư mục không chứa SKILL.md / subfolder bên trong 1 skill
            _write_skill(pack / "node_modules" / "ignored-skill", "ignored-skill")
            (pack / "not-a-skill").mkdir(parents=True)
            (pack / "alpha-skill" / "nested_ignored").mkdir()
            (pack / "alpha-skill" / "nested_ignored" / "SKILL.md").write_text("---\nname: inner\n---\n", encoding="utf-8")

            buf = io.StringIO()
            # alpha-skill -> [1] my-skill; beta-skill -> [2] outside-skill
            with (
                patch.object(skill_add, "SKILLS_FOLDER_PATH", str(skills_repo)),
                patch("builtins.input", side_effect=["1", "2"]),
                contextlib.redirect_stdout(buf),
            ):
                with self.assertRaises(SystemExit) as cm:
                    skill_add.main(["add", str(pack)])
                self.assertEqual(cm.exception.code, 0)

            out = buf.getvalue()
            self.assertIn("2 skill hợp lệ", out)
            self.assertTrue((skills_repo / "my-skill" / "alpha-skill" / "SKILL.md").is_file())
            self.assertTrue((skills_repo / "outside-skill" / "beta-skill" / "SKILL.md").is_file())
            self.assertFalse((skills_repo / "my-skill" / "ignored-skill").exists())
            self.assertFalse((skills_repo / "outside-skill" / "ignored-skill").exists())

    def test_add_zip_with_multiple_skills_and_category_flag_shorthand(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills_repo = root / "SKILLs"
            (skills_repo / "my-skill").mkdir(parents=True)
            (skills_repo / "outside-skill").mkdir(parents=True)

            staging = root / "staging"
            _write_skill(staging / "zip-one", "zip-one")
            _write_skill(staging / "group" / "zip-two", "zip-two")
            archive_zip = root / "bundle.zip"
            with zipfile.ZipFile(archive_zip, "w") as zf:
                for fp in staging.rglob("*"):
                    if fp.is_file():
                        zf.write(fp, fp.relative_to(staging).as_posix())

            buf = io.StringIO()
            # Dùng gõ tắt `--category outside` -> tự khớp `outside-skill`, KHÔNG hỏi prompt category
            with (
                patch.object(skill_add, "SKILLS_FOLDER_PATH", str(skills_repo)),
                patch("builtins.input", side_effect=[]),
                contextlib.redirect_stdout(buf),
            ):
                with self.assertRaises(SystemExit) as cm:
                    skill_add.main(["add", str(archive_zip), "--category", "outside"])
                self.assertEqual(cm.exception.code, 0)

            self.assertTrue((skills_repo / "outside-skill" / "zip-one" / "SKILL.md").is_file())
            self.assertTrue((skills_repo / "outside-skill" / "zip-two" / "SKILL.md").is_file())

    def test_add_zip_with_root_level_skill_md_uses_frontmatter_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills_repo = root / "SKILLs"
            (skills_repo / "my-skill").mkdir(parents=True)

            archive_zip = root / "single_root_skill.zip"
            with zipfile.ZipFile(archive_zip, "w") as zf:
                zf.writestr("SKILL.md", "---\nname: root-skill-name\ndescription: Direct root\n---\n")
                zf.writestr("notes.txt", "abc")

            buf = io.StringIO()
            with (
                patch.object(skill_add, "SKILLS_FOLDER_PATH", str(skills_repo)),
                patch("builtins.input", side_effect=[]),
                contextlib.redirect_stdout(buf),
            ):
                with self.assertRaises(SystemExit) as cm:
                    skill_add.main(["add", str(archive_zip), "--category", "my-skill"])
                self.assertEqual(cm.exception.code, 0)

            saved = skills_repo / "my-skill" / "root-skill-name"
            self.assertTrue((saved / "SKILL.md").is_file())
            self.assertTrue((saved / "notes.txt").is_file())

    def test_add_rar_archive_via_extractor_fallback_and_missing_extractor_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills_repo = root / "SKILLs"
            (skills_repo / "outside-skill").mkdir(parents=True)

            fake_rar = root / "skills_pack.rar"
            fake_rar.write_bytes(b"Rar!\x1a\x07\x00dummy")

            def fake_extract_run(cmd, **kwargs):
                # Tìm thư mục đích trong cmd `7z x -y -o<dest> <rar>`
                out_arg = next(part[2:] for part in cmd if part.startswith("-o"))
                out_dir = Path(out_arg)
                _write_skill(out_dir / "rar-alpha", "rar-alpha", "From RAR")
                _write_skill(out_dir / "sub" / "rar-beta", "rar-beta", "From RAR 2")
                return subprocess.CompletedProcess(cmd, 0, stdout="Everything is Ok", stderr="")

            buf = io.StringIO()
            with (
                patch.object(skill_add, "SKILLS_FOLDER_PATH", str(skills_repo)),
                patch.object(skill_add, "find_rar_extractors", return_value=[("7z", ["C:/Program Files/7-Zip/7z.exe"])]),
                patch.object(skill_add.subprocess, "run", side_effect=fake_extract_run),
                patch("builtins.input", side_effect=[]),
                contextlib.redirect_stdout(buf),
            ):
                with self.assertRaises(SystemExit) as cm:
                    skill_add.main(["add", str(fake_rar), "--category", "outside-skill"])
                self.assertEqual(cm.exception.code, 0)

            self.assertTrue((skills_repo / "outside-skill" / "rar-alpha" / "SKILL.md").is_file())
            self.assertTrue((skills_repo / "outside-skill" / "rar-beta" / "SKILL.md").is_file())

            # Không có công cụ giải nén RAR -> báo lỗi rõ ràng (exit 1)
            buf_err = io.StringIO()
            with (
                patch.object(skill_add, "SKILLS_FOLDER_PATH", str(skills_repo)),
                patch.object(skill_add, "find_rar_extractors", return_value=[]),
                contextlib.redirect_stdout(buf_err),
            ):
                with self.assertRaises(SystemExit) as cm2:
                    skill_add.main(["add", str(fake_rar), "--category", "outside-skill"])
                self.assertEqual(cm2.exception.code, 1)
            self.assertIn("WinRAR", buf_err.getvalue())

    def test_add_folder_without_any_skill_md_exits_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills_repo = root / "SKILLs"
            (skills_repo / "my-skill").mkdir(parents=True)

            empty_pack = root / "no_skills_here"
            (empty_pack / "random_dir").mkdir(parents=True)
            (empty_pack / "random_dir" / "README.md").write_text("hi", encoding="utf-8")

            buf = io.StringIO()
            with (
                patch.object(skill_add, "SKILLS_FOLDER_PATH", str(skills_repo)),
                contextlib.redirect_stdout(buf),
            ):
                with self.assertRaises(SystemExit) as cm:
                    skill_add.main(["add", str(empty_pack)])
                self.assertEqual(cm.exception.code, 1)
            self.assertIn("SKILL.md", buf.getvalue())

    def test_add_create_new_category_and_overwrite_handling(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills_repo = root / "SKILLs"
            (skills_repo / "existing-cat-skill").mkdir(parents=True)
            # Tạo sẵn dupe-skill bên trong custom-cat để test hỏi ghi đè
            _write_skill(skills_repo / "custom-cat" / "dupe-skill", "dupe-skill", "Old desc")

            pack = root / "pack"
            _write_skill(pack / "dupe-skill", "dupe-skill", "New desc")
            _write_skill(pack / "skip-me", "skip-me", "Skip desc")

            buf = io.StringIO()
            # skill 1 (dupe-skill): gõ 'custom-cat' (khớp có sẵn vì đã tạo ở trên), rồi 'y' ghi đè
            # skill 2 (skip-me): gõ 's' bỏ qua
            with (
                patch.object(skill_add, "SKILLS_FOLDER_PATH", str(skills_repo)),
                patch("builtins.input", side_effect=["custom-cat", "y", "s"]),
                contextlib.redirect_stdout(buf),
            ):
                with self.assertRaises(SystemExit) as cm:
                    skill_add.main(["add", str(pack)])
                self.assertEqual(cm.exception.code, 0)

            self.assertIn(
                "New desc",
                (skills_repo / "custom-cat" / "dupe-skill" / "SKILL.md").read_text(encoding="utf-8"),
            )
            self.assertFalse((skills_repo / "custom-cat" / "skip-me").exists())

            # Test tạo category mới bằng '--category brand-new-skill'
            single = root / "single"
            _write_skill(single / "fresh-skill", "fresh-skill")
            with (
                patch.object(skill_add, "SKILLS_FOLDER_PATH", str(skills_repo)),
                patch("builtins.input", side_effect=["y"]),
                contextlib.redirect_stdout(buf),
            ):
                with self.assertRaises(SystemExit) as cm2:
                    skill_add.main(["add", str(single), "--category", "brand-new-skill"])
                self.assertEqual(cm2.exception.code, 0)

            self.assertTrue((skills_repo / "brand-new-skill" / "fresh-skill" / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
