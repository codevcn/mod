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

from features import skill_remove


def _make_skill(base: Path, name: str) -> Path:
    d = base / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\n---\n", encoding="utf-8")
    return d


class TestSkillRemoveMultiSelect(unittest.TestCase):
    def test_single_agent_interactive_multiple_names_and_commas_and_mixed(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent_dir = Path(tmp) / "agy"
            names = [
                "alpha-skill",
                "anime-fashion-sketch-style",
                "core-yangyry-style",
                "disk-cleanup",
                "kannan-auto",
                "kannan-copilot",
                "kannan-translator",
                "keep-me",
            ]
            for n in names:
                _make_skill(agent_dir, n)

            # Exact user scenario: multiple space-separated names (plus one duplicate and one missing)
            inputs = iter(
                [
                    "kannan-auto kannan-copilot kannan-translator disk-cleanup, core-yangyry-style anime-fashion-sketch-style kannan-auto ghost-skill",
                    "y",
                ]
            )
            buf = io.StringIO()
            with patch("builtins.input", side_effect=lambda _p="": next(inputs)), contextlib.redirect_stdout(buf):
                skill_remove.handle_remove_for_single_agent("Google Antigravity", str(agent_dir))

            remaining = sorted(p.name for p in agent_dir.iterdir() if p.is_dir())
            self.assertEqual(remaining, ["alpha-skill", "keep-me"])
            out = buf.getvalue()
            self.assertIn("ghost-skill", out)
            self.assertIn("6/6 Skill", out)

    def test_single_agent_interactive_mixed_indices_and_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent_dir = Path(tmp) / "agy"
            for n in ("aaa", "bbb", "ccc", "ddd"):
                _make_skill(agent_dir, n)

            inputs = iter(["1 ccc, 99", "y"])
            buf = io.StringIO()
            with patch("builtins.input", side_effect=lambda _p="": next(inputs)), contextlib.redirect_stdout(buf):
                skill_remove.handle_remove_for_single_agent("Google Antigravity", str(agent_dir))

            remaining = sorted(p.name for p in agent_dir.iterdir() if p.is_dir())
            self.assertEqual(remaining, ["bbb", "ddd"])
            self.assertIn("99", buf.getvalue())

    def test_cli_direct_multiple_positional_skills(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent_dir = Path(tmp) / "agy"
            for n in ("one", "two", "three"):
                _make_skill(agent_dir, n)

            buf = io.StringIO()
            with (
                patch.object(skill_remove, "LLM_TARGETS", {"agy": ("Google Antigravity", str(agent_dir))}),
                patch.object(sys, "argv", ["skill_remove", "remove", "one", "three", "--ai", "agy"]),
                patch("builtins.input", return_value="y"),
                contextlib.redirect_stdout(buf),
            ):
                skill_remove.main()

            remaining = sorted(p.name for p in agent_dir.iterdir() if p.is_dir())
            self.assertEqual(remaining, ["two"])

    def test_central_repo_interactive_multiple_names_and_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp) / "skills"
            for n in ("s-one", "s-two", "s-three"):
                _make_skill(repo_dir, n)

            inputs = iter(["s-one s-three", "n"])
            buf = io.StringIO()
            with (
                patch.object(skill_remove, "SKILLS_FOLDER_PATH", str(repo_dir)),
                patch("builtins.input", side_effect=lambda _p="": next(inputs)),
                contextlib.redirect_stdout(buf),
            ):
                with self.assertRaises(SystemExit) as cm:
                    skill_remove.handle_remove_for_central_repo()
            self.assertEqual(cm.exception.code, 0)
            self.assertEqual(sorted(p.name for p in repo_dir.iterdir()), ["s-one", "s-three", "s-two"])
            self.assertIn("2 Skill", buf.getvalue())

    def test_all_unknown_names_exit_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent_dir = Path(tmp) / "agy"
            _make_skill(agent_dir, "real-skill")
            buf = io.StringIO()
            with patch("builtins.input", return_value="nope-1 nope-2"), contextlib.redirect_stdout(buf):
                with self.assertRaises(SystemExit) as cm:
                    skill_remove.handle_remove_for_single_agent("Google Antigravity", str(agent_dir))
            self.assertEqual(cm.exception.code, 1)
            self.assertTrue((agent_dir / "real-skill").is_dir())


if __name__ == "__main__":
    unittest.main()
