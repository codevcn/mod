"""Unit tests cho `features.update_cli` (`mod update`)."""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from configs import build_profile  # noqa: E402
from features import update_cli  # noqa: E402
from utils import interactive_cli  # noqa: E402


def _make_fake_response(
    *,
    status_code: int = 200,
    json_data: dict | None = None,
    text: str = "",
    content_bytes: bytes = b"",
    url: str = "",
    headers: dict | None = None,
):
    resp = MagicMock()
    resp.status_code = status_code
    resp.url = url
    resp.text = text
    resp.headers = headers or {}
    if json_data is not None:
        resp.json.return_value = json_data
    resp.raise_for_status.return_value = None

    def _iter_content(chunk_size=65536):
        for i in range(0, len(content_bytes), chunk_size):
            yield content_bytes[i : i + chunk_size]

    resp.iter_content.side_effect = _iter_content
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


class TestUpdateSemVerAndChecksums(unittest.TestCase):
    def test_semver_parsing_and_comparison(self):
        self.assertEqual(update_cli.parse_semver_tuple("v1.3.0"), (1, 3, 0, ""))
        self.assertEqual(update_cli.parse_semver_tuple("1.2.4-beta.1"), (1, 2, 4, "beta.1"))
        self.assertTrue(update_cli.is_newer_version("v1.3.0", "1.2.0"))
        self.assertTrue(update_cli.is_newer_version("1.3.0", "1.3.0-rc.1"))
        self.assertFalse(update_cli.is_newer_version("1.3.0-rc.1", "1.3.0"))
        # SemVer 2.0.0 prerelease precedence
        self.assertTrue(update_cli.is_newer_version("1.0.0-beta.10", "1.0.0-beta.2"))
        self.assertFalse(update_cli.is_newer_version("1.0.0-beta.2", "1.0.0-beta.10"))
        self.assertTrue(update_cli.is_newer_version("1.0.0-alpha", "1.0.0-1"))
        self.assertFalse(update_cli.is_newer_version("1.0.0-1", "1.0.0-alpha"))
        self.assertTrue(update_cli.is_newer_version("1.0.0-alpha.1", "1.0.0-alpha"))
        self.assertFalse(update_cli.is_newer_version("1.0.0-alpha", "1.0.0-alpha.1"))
        self.assertTrue(update_cli.is_newer_version("1.0.0-beta", "1.0.0-alpha.beta"))
        self.assertFalse(update_cli.is_newer_version("1.0.0+build.2", "1.0.0+build.1"))
        self.assertTrue(update_cli.is_newer_version("1.0.0-beta.10+exp.sha", "1.0.0-beta.2+20130313"))
        self.assertFalse(update_cli.is_newer_version("1.2.0", "1.2.0"))
        self.assertFalse(update_cli.is_newer_version("1.1.2", "1.2.0"))
        with self.assertRaises(ValueError):
            update_cli.parse_semver_tuple("not-a-version")

    def test_parse_sha256sums_formats(self):
        raw = (
            "# generated checksums\n"
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa  ModCLI-Setup-v1.3.0.exe\n"
            "BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB *dist/ModCLI-Portable-v1.3.0-win64.zip\n"
        )
        sums = update_cli.parse_sha256sums(raw)
        self.assertEqual(sums["ModCLI-Setup-v1.3.0.exe"], "a" * 64)
        self.assertEqual(sums["ModCLI-Portable-v1.3.0-win64.zip"], "b" * 64)


class TestDetectInstallAndReleaseFetch(unittest.TestCase):
    def test_detect_install_info_modes_and_packaged_visibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with (
                patch.object(update_cli, "is_frozen", return_value=True),
                patch.object(update_cli, "is_packaged_mode", return_value=True),
                patch.object(update_cli, "get_app_root", return_value=root),
                patch.object(update_cli, "_query_inno_install_location", return_value=None),
            ):
                info_portable = update_cli.detect_install_info()
                self.assertEqual(info_portable["mode"], "portable")

                (root / "unins000.exe").write_bytes(b"uninstall")
                info_inno = update_cli.detect_install_info()
                self.assertEqual(info_inno["mode"], "installer")
                self.assertEqual(info_inno["install_dir"], root.resolve())

        with patch.dict(os.environ, {"MOD_PACKAGED_MODE": "1"}):
            self.assertTrue(build_profile.is_type_allowed_in_profile("update"))
            self.assertIn("update", interactive_cli.get_type_action_map())

    def test_fetch_latest_release_api_and_rate_limit_fallback(self):
        api_payload = {
            "tag_name": "v1.4.0",
            "name": "Mod CLI v1.4.0",
            "html_url": "https://github.com/codevcn/mod/releases/tag/v1.4.0",
            "published_at": "2026-12-25T10:00:00Z",
            "body": "## Highlights\n- New stuff",
            "assets": [
                {
                    "name": "ModCLI-Setup-v1.4.0.exe",
                    "browser_download_url": "https://example.com/Setup.exe",
                    "size": 12345,
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": "https://example.com/SHA256SUMS.txt",
                    "size": 99,
                },
            ],
        }
        with patch.object(update_cli.requests, "get", return_value=_make_fake_response(json_data=api_payload)):
            rel = update_cli.fetch_latest_release()
        self.assertEqual(rel["version"], "1.4.0")
        self.assertIn("ModCLI-Setup-v1.4.0.exe", rel["assets"])

        # Fallback khi GitHub REST API bị rate limit HTTP 403
        rate_limited = _make_fake_response(status_code=403)
        web_redirect = _make_fake_response(
            status_code=200,
            url="https://github.com/codevcn/mod/releases/tag/v1.5.0",
        )
        head_ok = _make_fake_response(status_code=200, headers={"Content-Length": "4242"})
        with (
            patch.object(update_cli.requests, "get", side_effect=[rate_limited, web_redirect]),
            patch.object(update_cli.requests, "head", return_value=head_ok),
        ):
            rel_fb = update_cli.fetch_latest_release()
        self.assertEqual(rel_fb["version"], "1.5.0")
        self.assertEqual(rel_fb["source"], "github-web-fallback")
        self.assertIn("ModCLI-Setup-v1.5.0.exe", rel_fb["assets"])
        self.assertIn("SHA256SUMS.txt", rel_fb["assets"])


class TestUpdateEndToEndFlows(unittest.TestCase):
    def _sample_release(self, ver: str = "9.9.9") -> dict:
        return {
            "tag_name": f"v{ver}",
            "version": ver,
            "name": f"Mod CLI v{ver}",
            "url": f"https://github.com/codevcn/mod/releases/tag/v{ver}",
            "published_at": "2026-12-25T10:00:00Z",
            "body": "### Features\n- Something cool",
            "assets": {
                f"ModCLI-Setup-v{ver}.exe": {
                    "name": f"ModCLI-Setup-v{ver}.exe",
                    "url": f"https://dl.example.com/ModCLI-Setup-v{ver}.exe",
                    "size": 12,
                },
                f"ModCLI-Portable-v{ver}-win64.zip": {
                    "name": f"ModCLI-Portable-v{ver}-win64.zip",
                    "url": f"https://dl.example.com/ModCLI-Portable-v{ver}-win64.zip",
                    "size": 200,
                },
                "SHA256SUMS.txt": {
                    "name": "SHA256SUMS.txt",
                    "url": "https://dl.example.com/SHA256SUMS.txt",
                    "size": 120,
                },
            },
        }

    def test_already_up_to_date_and_check_flag_skip_download(self):
        rel_same = self._sample_release("1.0.0")
        buf = io.StringIO()
        with (
            patch.object(update_cli, "__version__", "1.3.0"),
            patch.object(update_cli, "fetch_latest_release", return_value=rel_same),
            patch.object(update_cli, "detect_install_info", return_value={"mode": "installer", "app_root": Path("."), "install_dir": None}),
            patch.object(update_cli.requests, "get") as mock_get,
            contextlib.redirect_stdout(buf),
        ):
            rc = update_cli.main([])
        self.assertEqual(rc, 0)
        mock_get.assert_not_called()
        self.assertIn("mới nhất", buf.getvalue())

        rel_newer = self._sample_release("9.9.9")
        buf2 = io.StringIO()
        with (
            patch.object(update_cli, "__version__", "1.3.0"),
            patch.object(update_cli, "fetch_latest_release", return_value=rel_newer),
            patch.object(update_cli, "detect_install_info", return_value={"mode": "installer", "app_root": Path("."), "install_dir": None}),
            patch.object(update_cli.requests, "get") as mock_get2,
            contextlib.redirect_stdout(buf2),
        ):
            rc2 = update_cli.main(["--check"])
        self.assertEqual(rc2, 0)
        mock_get2.assert_not_called()
        self.assertIn("v9.9.9", buf2.getvalue())

    def test_sha256_mismatch_deletes_corrupt_installer_and_blocks_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            dl_dir = Path(tmp) / "dl"
            payload_bytes = b"corrupted-installer-payload"
            wrong_sha = "0" * 64
            sums_text = f"{wrong_sha}  ModCLI-Setup-v9.9.9.exe\n"

            rel = self._sample_release("9.9.9")
            buf = io.StringIO()
            with (
                patch.object(update_cli, "__version__", "1.3.0"),
                patch.object(update_cli, "fetch_latest_release", return_value=rel),
                patch.object(
                    update_cli,
                    "detect_install_info",
                    return_value={"mode": "installer", "app_root": Path(tmp), "install_dir": Path(tmp)},
                ),
                patch.object(
                    update_cli.requests,
                    "get",
                    side_effect=[
                        _make_fake_response(text=sums_text),
                        _make_fake_response(
                            content_bytes=payload_bytes,
                            headers={"Content-Length": str(len(payload_bytes))},
                        ),
                    ],
                ),
                patch.object(update_cli, "launch_inno_installer") as mock_launch,
                contextlib.redirect_stdout(buf),
            ):
                rc = update_cli.main(["-y", "--dir", str(dl_dir)])

            self.assertEqual(rc, 1)
            mock_launch.assert_not_called()
            self.assertFalse((dl_dir / "ModCLI-Setup-v9.9.9.exe").exists())
            self.assertIn("SHA-256 không khớp", buf.getvalue())

    def test_valid_installer_update_verifies_sha256_and_launches_detached(self):
        with tempfile.TemporaryDirectory() as tmp:
            dl_dir = Path(tmp) / "dl"
            install_dir = Path(tmp) / "InstalledModCLI"
            install_dir.mkdir()

            payload_bytes = b"valid-inno-setup-binary"
            real_sha = hashlib.sha256(payload_bytes).hexdigest().lower()
            sums_text = f"{real_sha}  ModCLI-Setup-v9.9.9.exe\n"

            rel = self._sample_release("9.9.9")
            buf = io.StringIO()
            with (
                patch.object(update_cli, "__version__", "1.3.0"),
                patch.object(update_cli, "fetch_latest_release", return_value=rel),
                patch.object(
                    update_cli,
                    "detect_install_info",
                    return_value={"mode": "installer", "app_root": install_dir, "install_dir": install_dir},
                ),
                patch.object(
                    update_cli.requests,
                    "get",
                    side_effect=[
                        _make_fake_response(text=sums_text),
                        _make_fake_response(
                            content_bytes=payload_bytes,
                            headers={"Content-Length": str(len(payload_bytes))},
                        ),
                    ],
                ),
                patch.object(update_cli, "launch_inno_installer", return_value=43210) as mock_launch,
                contextlib.redirect_stdout(buf),
            ):
                rc = update_cli.main(["-y", "--silent", "--dir", str(dl_dir)])

            self.assertEqual(rc, 0)
            expected_exe = dl_dir.resolve() / "ModCLI-Setup-v9.9.9.exe"
            self.assertTrue(expected_exe.is_file())
            mock_launch.assert_called_once_with(
                expected_exe,
                install_dir=install_dir,
                silent=True,
            )
            self.assertIn("43210", buf.getvalue())

    def test_valid_portable_update_extracts_and_triggers_portable_updater(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dl_dir = root / "dl"
            portable_app_dir = root / "ModCLI"
            (portable_app_dir / "_internal").mkdir(parents=True)
            (portable_app_dir / "mod.exe").write_bytes(b"old-exe")

            zip_buf = io.BytesIO()
            with zipfile.ZipFile(zip_buf, "w") as zf:
                zf.writestr("ModCLI/mod.exe", b"new-exe")
                zf.writestr("ModCLI/_internal/marker.txt", b"v9.9.9")
            zip_bytes = zip_buf.getvalue()
            real_sha = hashlib.sha256(zip_bytes).hexdigest().lower()
            sums_text = f"{real_sha}  ModCLI-Portable-v9.9.9-win64.zip\n"

            rel = self._sample_release("9.9.9")
            buf = io.StringIO()
            with (
                patch.object(update_cli, "__version__", "1.3.0"),
                patch.object(update_cli, "fetch_latest_release", return_value=rel),
                patch.object(
                    update_cli,
                    "detect_install_info",
                    return_value={"mode": "portable", "app_root": portable_app_dir, "install_dir": portable_app_dir},
                ),
                patch.object(
                    update_cli.requests,
                    "get",
                    side_effect=[
                        _make_fake_response(text=sums_text),
                        _make_fake_response(
                            content_bytes=zip_bytes,
                            headers={"Content-Length": str(len(zip_bytes))},
                        ),
                    ],
                ),
                patch.object(update_cli, "launch_portable_self_updater", return_value=55555) as mock_port,
                contextlib.redirect_stdout(buf),
            ):
                rc = update_cli.main(["-y", "--dir", str(dl_dir)])

            self.assertEqual(rc, 0)
            mock_port.assert_called_once()
            staged_arg = mock_port.call_args.args[0]
            work_arg = mock_port.call_args.args[2]
            self.assertTrue((staged_arg / "mod.exe").is_file())
            self.assertTrue((staged_arg / "_internal").is_dir())
            self.assertEqual(mock_port.call_args.args[1], portable_app_dir)
            self.assertEqual(work_arg.parent, portable_app_dir.parent)
            self.assertEqual(mock_port.call_args.kwargs.get("expected_version"), "9.9.9")


if __name__ == "__main__":
    unittest.main()
