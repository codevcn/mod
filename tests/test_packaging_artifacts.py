"""Unit tests kiểm tra cấu hình đóng gói Phase 3 & Phase 4 (`packaging/`)."""

import importlib.util
from pathlib import Path
import re
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGING_DIR = REPO_ROOT / "packaging"
SRC_DIR = REPO_ROOT / "src"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from configs import version as cfg_version


class TestPackagingArtifacts(unittest.TestCase):
    def test_required_packaging_files_exist(self):
        for rel in (
            "modcli.spec",
            "modcli.iss",
            "build_onedir.ps1",
            "build_installer.ps1",
            "generate_icon.py",
            "assets/modcli.ico",
        ):
            target = PACKAGING_DIR / rel
            self.assertTrue(target.is_file(), msg=f"Thiếu tệp đóng gói: {target}")

    def test_generate_icon_creates_valid_ico(self):
        spec = importlib.util.spec_from_file_location("generate_icon", PACKAGING_DIR / "generate_icon.py")
        self.assertIsNotNone(spec)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as tmp:
            out_ico = Path(tmp) / "test.ico"
            mod.build_icon(out_ico)
            self.assertTrue(out_ico.is_file())
            data = out_ico.read_bytes()
            self.assertGreater(len(data), 1000)
            # Windows ICO header: reserved=0x0000, type=0x0001 (little-endian)
            self.assertEqual(data[:4], b"\x00\x00\x01\x00")

    def test_iss_and_spec_metadata_stay_consistent_with_version(self):
        iss_text = (PACKAGING_DIR / "modcli.iss").read_text(encoding="utf-8")
        spec_text = (PACKAGING_DIR / "modcli.spec").read_text(encoding="utf-8")

        m_ver = re.search(r'#define\s+MyAppVersion\s+"([^"]+)"', iss_text)
        self.assertIsNotNone(m_ver)
        assert m_ver
        self.assertEqual(m_ver.group(1), cfg_version.__version__)

        self.assertTrue((REPO_ROOT / "LICENSE").is_file(), msg="Thiếu tệp LICENSE ở root repo")
        self.assertIn("LicenseFile=..\\LICENSE", iss_text)
        self.assertIn("ChangesEnvironment=yes", iss_text)
        self.assertIn("PrivilegesRequired=lowest", iss_text)
        self.assertIn("PrivilegesRequiredOverridesAllowed=dialog", iss_text)
        self.assertIn("DefaultDirName={autopf}\\ModCLI", iss_text)
        self.assertIn("Source: \"..\\dist\\ModCLI\\*\"", iss_text)
        self.assertIn("OutputBaseFilename=ModCLI-Setup-v{#MyAppVersion}", iss_text)
        self.assertIn("modw.exe", iss_text)
        self.assertIn("AddDirToPath", iss_text)
        self.assertIn("RemoveDirFromPath", iss_text)

        self.assertIn('name="mod"', spec_text)
        self.assertIn('name="modw"', spec_text)
        self.assertIn('name="ModCLI"', spec_text)
        self.assertIn("modcli.ico", spec_text)


if __name__ == "__main__":
    unittest.main()
