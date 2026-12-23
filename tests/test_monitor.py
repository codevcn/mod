"""Automated unit & integration tests cho `mod monitor` (setup, start, stop, file-path, report, reset)."""

from __future__ import annotations

import contextlib
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from features.monitor import (  # noqa: E402
    analytics,
    cli as monitor_cli,
    config as monitor_config,
    renderers,
    schema,
    setup_cmd,
    store,
    writer,
)
from utils.errors import InvalidTypeError, ModCLIError, VALID_TYPES  # noqa: E402
from utils import interactive_cli  # noqa: E402


class TestMonitorSchemaAndPrivacy(unittest.TestCase):
    def test_extract_flag_names_strips_values_and_ignores_negative_numbers(self):
        flags = schema.extract_flag_names(
            ["prompt", "copy", "-k", "secret_kw", "--value=MyToken", "-1", "--key", "-k", "--", "-"]
        )
        self.assertEqual(flags, ("-k", "--value", "--key"))

    def test_classify_preserves_exact_aliases_and_redacts_private_args(self):
        self.assertEqual(schema.classify_command_invocation(["ls"])[:2], ("ls", None))
        self.assertEqual(schema.classify_command_invocation(["list"])[:2], ("list", None))
        self.assertEqual(schema.classify_command_invocation(["keep"])[:2], ("keep", None))
        self.assertEqual(schema.classify_command_invocation(["run", "keep-screen"])[:2], ("run", "keep-screen"))

        t_open_path, a_open_path, _, _ = schema.classify_command_invocation(["open", r"D:\Private\Secrets"])
        self.assertEqual((t_open_path, a_open_path), ("open", "<custom_path>"))

        t_open_alias, a_open_alias, _, _ = schema.classify_command_invocation(["open", "secretalias"])
        self.assertEqual((t_open_alias, a_open_alias), ("open", "<alias>"))

        t_toast, a_toast, _, _ = schema.classify_command_invocation(["toast", "Top Secret Title", "Body"])
        self.assertEqual((t_toast, a_toast), ("toast", "<message>"))

        ev = schema.build_monitor_event(
            ["prompt", "copy", "Sensitive Prompt Title", "--value", "API_SECRET_12345"],
            duration_ms=42,
            exit_code=0,
            status="ok",
        )
        serialized = json.dumps(ev.to_dict(), ensure_ascii=False)
        self.assertEqual((ev.cmd_type, ev.action), ("prompt", "copy"))
        self.assertEqual(ev.flags, ("--value",))
        self.assertNotIn("Sensitive Prompt Title", serialized)
        self.assertNotIn("API_SECRET_12345", serialized)

    def test_worker_payload_roundtrip(self):
        ev = schema.build_monitor_event(["prompt", "ls", "-k", "demo"], duration_ms=15, exit_code=0, status="ok")
        encoded = schema.encode_worker_payload(r"D:\Tmp\mod_monitor.db", ev)
        db_path, decoded = schema.decode_worker_payload(encoded)
        self.assertEqual(db_path, r"D:\Tmp\mod_monitor.db")
        self.assertEqual(decoded, ev)


class TestMonitorStoreAndWriter(unittest.TestCase):
    def test_sqlite_init_health_and_concurrent_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "mod_monitor.db"
            health = store.init_monitor_db(db_path)
            self.assertTrue(health["ok"])
            self.assertEqual(health["event_count"], 0)

            def _write_batch(prefix_idx: int) -> None:
                for i in range(10):
                    ev = schema.build_monitor_event(
                        ["prompt", "ls", "-k", f"secret-{prefix_idx}-{i}"],
                        duration_ms=10 + i,
                        exit_code=0,
                        status="ok",
                    )
                    self.assertTrue(store.record_event(db_path, ev))

            threads = [threading.Thread(target=_write_batch, args=(idx,)) for idx in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            after = store.check_monitor_health(db_path, verify_write=True)
            self.assertTrue(after["ok"])
            self.assertEqual(after["event_count"], 40)
            self.assertEqual(after["flag_count"], 40)

    def test_writer_skips_when_unconfigured_and_is_fail_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"MOD_DATA_DIR": tmp}):
                ev = schema.build_monitor_event(["ls"])
                with patch.object(writer, "_spawn_detached_logger") as mock_spawn:
                    self.assertFalse(writer.enqueue_event_nonblocking(ev))
                    mock_spawn.assert_not_called()

        # Worker không crash ngay cả khi payload hỏng
        self.assertEqual(writer.run_worker("not-valid-base64!!!"), 0)

    def test_writer_spawns_modw_in_frozen_mode_and_repl_queue_flushes(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            mon_dir = Path(tmp) / "mon"
            db_path = mon_dir / "mod_monitor.db"
            store.init_monitor_db(db_path)

            with patch.dict(os.environ, {"MOD_DATA_DIR": str(data_dir)}):
                monitor_config.save_monitor_config(
                    {
                        "enabled": True,
                        "monitor_dir": str(mon_dir),
                        "db_path": str(db_path),
                    }
                )
                # 1. Frozen spawn target check
                fake_mod = Path(tmp) / "mod.exe"
                fake_modw = Path(tmp) / "modw.exe"
                fake_mod.write_bytes(b"")
                fake_modw.write_bytes(b"")
                ev = schema.build_monitor_event(["doctor"])
                with (
                    patch.object(sys, "frozen", True, create=True),
                    patch.object(sys, "executable", str(fake_mod)),
                    patch.object(writer.subprocess, "Popen") as mock_popen,
                ):
                    self.assertTrue(writer.enqueue_event_nonblocking(ev))
                    mock_popen.assert_called_once()
                    cmd = mock_popen.call_args.args[0]
                    self.assertEqual(cmd[0], str(fake_modw.resolve()))
                    self.assertEqual(cmd[1], "--internal-monitor-log")
                    flags = mock_popen.call_args.kwargs.get("creationflags", 0)
                    if sys.platform.startswith("win"):
                        self.assertTrue(flags & subprocess.CREATE_NO_WINDOW)
                        self.assertFalse(flags & subprocess.DETACHED_PROCESS)
                        si = mock_popen.call_args.kwargs.get("startupinfo")
                        self.assertIsNotNone(si)
                        self.assertTrue(si.dwFlags & subprocess.STARTF_USESHOWWINDOW)

                # 2. REPL queue thread flush
                repl = writer.ReplMonitorWriter()
                self.assertTrue(repl.submit(schema.build_monitor_event(["ls"])))
                self.assertTrue(repl.submit(schema.build_monitor_event(["seek", "git"])))
                repl.close(timeout_sec=3.0)

                health = store.check_monitor_health(db_path)
                self.assertEqual(health["event_count"], 2)

    def test_writer_module_does_not_import_console_modules_or_call_os_system(self):
        probe_code = (
            f"import sys; sys.path.insert(0, {str(SRC_DIR)!r}); "
            "import features.monitor.writer; "
            "assert 'utils.errors' not in sys.modules, 'utils.errors imported!'; "
            "assert 'utils.interactive_cli' not in sys.modules, 'utils.interactive_cli imported!'; "
            "print('CLEAN_IMPORTS')"
        )
        proc = subprocess.run(
            [sys.executable, "-c", probe_code],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("CLEAN_IMPORTS", proc.stdout)


class TestSetupMonitorFlows(unittest.TestCase):
    def test_setup_monitor_command_removed_and_monitor_actions_registered(self):
        import main as mod_main

        self.assertNotIn("setup-monitor", VALID_TYPES)
        self.assertNotIn("setup-monitor", interactive_cli.TYPE_ACTION_MAP)
        self.assertEqual(
            interactive_cli.TYPE_ACTION_MAP["monitor"],
            ["file-path", "report", "reset", "setup", "start", "stop"],
        )
        with self.assertRaises(InvalidTypeError):
            mod_main.dispatch_command(["setup-monitor"])

    def test_first_run_cancel_and_setup_then_second_run_health_and_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "appdata"
            custom_mon_dir = Path(tmp) / "MyMonitor"
            with patch.dict(os.environ, {"MOD_DATA_DIR": str(data_dir)}):
                # 1. Hủy lần đầu qua `monitor setup` -> KHÔNG tạo monitor-config.json
                buf_cancel = io.StringIO()
                with (
                    patch("builtins.input", side_effect=["q"]),
                    contextlib.redirect_stdout(buf_cancel),
                    self.assertRaises(SystemExit) as cm_cancel,
                ):
                    monitor_cli.main(["setup"])
                self.assertEqual(cm_cancel.exception.code, 0)
                self.assertFalse(monitor_config.get_monitor_config_path().is_file())
                self.assertIn("THIẾT LẬP MOD CLI MONITOR", buf_cancel.getvalue())

                # 2. Setup lần đầu vào custom folder chưa tồn tại -> tạo folder + DB + config
                buf_setup = io.StringIO()
                with (
                    patch("builtins.input", side_effect=[str(custom_mon_dir), "y"]),
                    contextlib.redirect_stdout(buf_setup),
                    self.assertRaises(SystemExit) as cm_setup,
                ):
                    monitor_cli.main(["setup"])
                self.assertEqual(cm_setup.exception.code, 0)
                db_path = custom_mon_dir / "mod_monitor.db"
                self.assertTrue(db_path.is_file())
                self.assertTrue(monitor_config.is_monitor_enabled())

                # 3. Chạy lần 2 khi DB khỏe mạnh -> báo nguyên vẹn
                buf_ok = io.StringIO()
                with contextlib.redirect_stdout(buf_ok), self.assertRaises(SystemExit) as cm_ok:
                    monitor_cli.main(["setup"])
                self.assertEqual(cm_ok.exception.code, 0)
                self.assertIn("còn nguyên vẹn", buf_ok.getvalue())

                # 4. Xóa DB -> chạy lại phát hiện lỗi & chọn [1] khôi phục
                db_path.unlink()
                for extra in custom_mon_dir.glob("mod_monitor.db-*"):
                    extra.unlink()
                buf_recover = io.StringIO()
                with (
                    patch("builtins.input", side_effect=["1"]),
                    contextlib.redirect_stdout(buf_recover),
                    self.assertRaises(SystemExit) as cm_rec,
                ):
                    monitor_cli.main(["setup"])
                self.assertEqual(cm_rec.exception.code, 0)
                self.assertIn("KHÔNG TRUY CẬP ĐƯỢC", buf_recover.getvalue())
                self.assertTrue(db_path.is_file())

    def test_monitor_stop_and_start_confirmation_flags_idempotency_and_health_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "appdata"
            mon_dir = Path(tmp) / "mon"
            db_path = mon_dir / "mod_monitor.db"
            store.init_monitor_db(db_path)
            store.record_event(db_path, schema.build_monitor_event(["ls"]))

            with patch.dict(os.environ, {"MOD_DATA_DIR": str(data_dir)}):
                # 1. Chưa setup -> stop / start đều báo lỗi rõ ràng hướng dẫn `mod monitor setup`
                for act in ("stop", "start"):
                    with self.assertRaises(ModCLIError) as cm_err:
                        monitor_cli.main([act])
                    self.assertIn("mod monitor setup", cm_err.exception.reason)

                monitor_config.save_monitor_config(
                    {
                        "enabled": True,
                        "monitor_dir": str(mon_dir),
                        "db_path": str(db_path),
                        "setup_at": "2026-12-23T00:00:00+00:00",
                        "created_by_version": "3.0.0",
                    }
                )

                # 2. Cờ/tham số không hợp lệ -> exit 1
                for act in ("stop", "start"):
                    with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as cm_bad:
                        monitor_cli.main([act, "--bogus"])
                    self.assertEqual(cm_bad.exception.code, 1)

                # 3. `start` khi đang bật -> idempotent, không hỏi xác nhận
                buf_start_idem = io.StringIO()
                with contextlib.redirect_stdout(buf_start_idem), self.assertRaises(SystemExit) as cm_si:
                    monitor_cli.main(["start"])
                self.assertEqual(cm_si.exception.code, 0)
                self.assertIn("HOẠT ĐỘNG", buf_start_idem.getvalue())

                # 4. `stop` mặc định [y/N]: Enter / 'n' / 'q' -> hủy, giữ nguyên enabled=True
                for cancel_ans in ("", "n", "q"):
                    with (
                        patch("builtins.input", side_effect=[cancel_ans]),
                        contextlib.redirect_stdout(io.StringIO()),
                        self.assertRaises(SystemExit) as cm_c,
                    ):
                        monitor_cli.main(["stop"])
                    self.assertEqual(cm_c.exception.code, 0)
                    self.assertTrue(monitor_config.is_monitor_enabled())

                # 5. `stop` nhập 'y' -> tắt thành công, giữ nguyên metadata & dữ liệu DB
                with (
                    patch("builtins.input", side_effect=["y"]),
                    contextlib.redirect_stdout(io.StringIO()),
                    self.assertRaises(SystemExit) as cm_stop,
                ):
                    monitor_cli.main(["stop"])
                self.assertEqual(cm_stop.exception.code, 0)
                self.assertFalse(monitor_config.is_monitor_enabled())
                cfg_paused = monitor_config.load_monitor_config()
                self.assertEqual(cfg_paused["setup_at"], "2026-12-23T00:00:00+00:00")
                self.assertEqual(cfg_paused["created_by_version"], "3.0.0")
                self.assertEqual(store.check_monitor_health(db_path)["event_count"], 1)

                # 6. `stop` khi đang tắt -> idempotent
                buf_stop_idem = io.StringIO()
                with contextlib.redirect_stdout(buf_stop_idem), self.assertRaises(SystemExit) as cm_sti:
                    monitor_cli.main(["stop"])
                self.assertEqual(cm_sti.exception.code, 0)
                self.assertIn("TẠM NGƯNG", buf_stop_idem.getvalue())

                # 7. `start` mặc định [y/N]: Enter / 'n' -> giữ nguyên enabled=False
                for cancel_ans in ("", "n"):
                    with (
                        patch("builtins.input", side_effect=[cancel_ans]),
                        contextlib.redirect_stdout(io.StringIO()),
                        self.assertRaises(SystemExit) as cm_sc,
                    ):
                        monitor_cli.main(["start"])
                    self.assertEqual(cm_sc.exception.code, 0)
                    self.assertFalse(monitor_config.is_monitor_enabled())

                # 8. `start --yes` -> bật lại không hỏi input()
                with (
                    patch("builtins.input", side_effect=AssertionError("Không được hỏi khi có --yes")),
                    contextlib.redirect_stdout(io.StringIO()),
                    self.assertRaises(SystemExit) as cm_sy,
                ):
                    monitor_cli.main(["start", "--yes"])
                self.assertEqual(cm_sy.exception.code, 0)
                self.assertTrue(monitor_config.is_monitor_enabled())

                # 9. `stop -y` -> tắt không hỏi input()
                with (
                    patch("builtins.input", side_effect=AssertionError("Không được hỏi khi có -y")),
                    contextlib.redirect_stdout(io.StringIO()),
                    self.assertRaises(SystemExit) as cm_sty,
                ):
                    monitor_cli.main(["stop", "-y"])
                self.assertEqual(cm_sty.exception.code, 0)
                self.assertFalse(monitor_config.is_monitor_enabled())

                # 10. DB bị xóa -> `start` từ chối bật lại (ModCLIError) và giữ enabled=False
                db_path.unlink()
                with self.assertRaises(ModCLIError):
                    monitor_cli.main(["start", "-y"])
                self.assertFalse(monitor_config.is_monitor_enabled())

                # 11. Nếu đang bật mà DB bị xóa -> `stop -y` vẫn cho tạm ngưng an toàn
                cfg_broken = monitor_config.load_monitor_config()
                cfg_broken["enabled"] = True
                monitor_config.save_monitor_config(cfg_broken)
                with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as cm_brk:
                    monitor_cli.main(["stop", "-y"])
                self.assertEqual(cm_brk.exception.code, 0)
                self.assertFalse(monitor_config.is_monitor_enabled())


class TestMonitorAnalyticsAndReports(unittest.TestCase):
    def _seed_sample_db(self, db_path: Path, now_utc: datetime) -> None:
        store.init_monitor_db(db_path)
        samples = [
            (["prompt", "ls", "-k", "tiktok"], now_utc - timedelta(days=30), 25, 0, "ok", "cli"),
            (["ls"], now_utc - timedelta(days=5), 10, 0, "ok", "cli"),
            (["list"], now_utc - timedelta(days=3), 12, 0, "ok", "repl"),
            (["prompt", "copy", "Demo", "--value", "SecretVal"], now_utc - timedelta(days=2), 180, 0, "ok", "cli"),
            (["prompt", "copy", "Demo", "--place", "Val2"], now_utc - timedelta(days=1), 220, 0, "ok", "cli"),
            (["prompt", "copy", "-k", "demo", "--value", "Val3"], now_utc - timedelta(hours=12), 150, 0, "ok", "cli"),
            (["prompt", "copy", "--value", "Val4", "-k", "demo"], now_utc - timedelta(hours=6), 140, 0, "ok", "cli"),
            (["git", "badaction"], now_utc - timedelta(hours=3), 18, 1, "invalid_usage", "cli"),
            (["doctor"], now_utc - timedelta(minutes=30), 500, 0, "ok", "cli"),
        ]
        for raw, ts, dur, code, st, mode in samples:
            ev = schema.build_monitor_event(
                raw,
                invocation_mode=mode,
                duration_ms=dur,
                exit_code=code,
                status=st,
                now_utc=ts,
                tz_offset_min=420,
            )
            store.record_event(db_path, ev)

    def test_analytics_and_renderers_txt_md_html_and_cli_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "appdata"
            mon_dir = Path(tmp) / "mon"
            db_path = mon_dir / "mod_monitor.db"
            now_utc = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
            self._seed_sample_db(db_path, now_utc)

            data = analytics.build_report_data(db_path, now_utc=now_utc)
            self.assertEqual(data.total_runs, 9)
            self.assertEqual(data.ok_count, 8)
            self.assertEqual(data.invalid_usage_count, 1)
            self.assertEqual(data.cli_runs, 8)
            self.assertEqual(data.repl_runs, 1)
            prompt_copy_stat = next(s for s in data.action_stats if s.label == "prompt copy")
            self.assertEqual(prompt_copy_stat.count, 4)
            # `-k --value` và `--value -k` được chuẩn hóa gộp thành 1 biến thể 2 lượt
            self.assertEqual(dict(prompt_copy_stat.flag_combos)[("--value", "-k")], 2)
            self.assertEqual(dict(prompt_copy_stat.flag_usage)["--value"], 3)
            type_counts = {s.cmd_type: s.count for s in data.type_stats}
            self.assertEqual(type_counts["ls"], 1)
            self.assertEqual(type_counts["list"], 1)
            self.assertEqual(data.stale_commands[0].label, "prompt ls")
            self.assertGreater(data.stale_commands[0].days_since_last, 29.0)
            self.assertIn("prompt open", data.never_used_commands)
            self.assertNotIn("doctor", data.never_used_commands)
            self.assertNotIn("SecretVal", renderers.render_txt(data))

            # Plain text không chứa ANSI
            txt_out = renderers.render_txt(data)
            self.assertNotIn("\033[", txt_out)
            self.assertIn("MOD CLI MONITOR REPORT", txt_out)

            # HTML self-contained (không CDN ngoài), tiêu đề mới và hiển thị đủ type · action · flag
            html_out = renderers.render_html(data)
            self.assertIn("<!DOCTYPE html>", html_out)
            self.assertNotIn("https://", html_out)
            self.assertNotIn("http://", html_out)
            self.assertNotIn("Top lệnh (Type + Action) dùng nhiều nhất", html_out)
            self.assertIn("Top lệnh dùng nhiều nhất (type · action · flag)", html_out)
            self.assertIn("badge-type", html_out)
            self.assertIn("combo-details", html_out)
            self.assertIn("prompt copy --value -k", html_out)

            # Markdown nested tree, tiêu đề mới và hiển thị đủ type · action · flag
            md_out = renderers.render_md(data)
            self.assertNotIn("Top lệnh (`type` + `action`) dùng nhiều nhất", md_out)
            self.assertIn("## 3. Top lệnh dùng nhiều nhất (type · action · flag)", md_out)
            self.assertIn("*(type: `prompt` · action: `copy`)*", md_out)
            self.assertIn("`prompt copy --value -k` — `2` lượt", md_out)

            # Test CLI `mod monitor report` với MOD_DATA_DIR tạm
            with patch.dict(os.environ, {"MOD_DATA_DIR": str(data_dir)}):
                # Chưa setup -> lỗi rõ ràng
                with self.assertRaises(ModCLIError):
                    monitor_cli.main(["report"])

                monitor_config.save_monitor_config(
                    {"enabled": True, "monitor_dir": str(mon_dir), "db_path": str(db_path)}
                )

                # Plain text ra stdout
                buf_txt = io.StringIO()
                with contextlib.redirect_stdout(buf_txt), self.assertRaises(SystemExit) as cm_txt:
                    monitor_cli.main(["report"])
                self.assertEqual(cm_txt.exception.code, 0)
                self.assertNotIn("\033[", buf_txt.getvalue())
                self.assertIn("prompt copy", buf_txt.getvalue())

                # Xuất HTML mặc định vào <monitor_dir>\reports\
                buf_html = io.StringIO()
                with contextlib.redirect_stdout(buf_html), self.assertRaises(SystemExit) as cm_html:
                    monitor_cli.main(["report", "--format", "html"])
                self.assertEqual(cm_html.exception.code, 0)
                html_files = list((mon_dir / "reports").glob("*.html"))
                self.assertEqual(len(html_files), 1)
                self.assertIn("Mod CLI Monitor Report", html_files[0].read_text(encoding="utf-8"))

                # Xuất Markdown ra đường dẫn `--out` tùy chọn
                custom_md = Path(tmp) / "exports" / "my_report.md"
                buf_md = io.StringIO()
                with contextlib.redirect_stdout(buf_md), self.assertRaises(SystemExit) as cm_md:
                    monitor_cli.main(["report", "--format", "markdown", "--out", str(custom_md)])
                self.assertEqual(cm_md.exception.code, 0)
                self.assertTrue(custom_md.is_file())
                self.assertIn("# Mod CLI Monitor Report", custom_md.read_text(encoding="utf-8"))

    def test_monitor_file_path_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "appdata"
            mon_dir = Path(tmp) / "mon"
            db_path = mon_dir / "mod_monitor.db"
            store.init_monitor_db(db_path)

            with patch.dict(os.environ, {"MOD_DATA_DIR": str(data_dir)}):
                # 1. Chưa setup -> raise ModCLIError
                with self.assertRaises(ModCLIError):
                    monitor_cli.main(["file-path"])

                # 2. Đã setup & file tồn tại -> in đúng đường dẫn ra stdout
                monitor_config.save_monitor_config(
                    {"enabled": True, "monitor_dir": str(mon_dir), "db_path": str(db_path)}
                )
                buf_out = io.StringIO()
                buf_err = io.StringIO()
                with (
                    contextlib.redirect_stdout(buf_out),
                    contextlib.redirect_stderr(buf_err),
                    self.assertRaises(SystemExit) as cm_ok,
                ):
                    monitor_cli.main(["file-path"])
                self.assertEqual(cm_ok.exception.code, 0)
                self.assertEqual(buf_out.getvalue().strip(), str(db_path.resolve()))
                self.assertEqual(buf_err.getvalue(), "")

                # 3. File bị xóa -> vẫn in đường dẫn và cảnh báo ở stderr
                db_path.unlink()
                buf_out2 = io.StringIO()
                buf_err2 = io.StringIO()
                with (
                    contextlib.redirect_stdout(buf_out2),
                    contextlib.redirect_stderr(buf_err2),
                    self.assertRaises(SystemExit) as cm_missing,
                ):
                    monitor_cli.main(["file-path"])
                self.assertEqual(cm_missing.exception.code, 0)
                self.assertEqual(buf_out2.getvalue().strip(), str(db_path.resolve()))
                self.assertIn("chưa tồn tại", buf_err2.getvalue())

    def test_monitor_reset_requires_exact_keyword_keeps_count_and_preserves_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "appdata"
            mon_dir = Path(tmp) / "mon"
            db_path = mon_dir / "mod_monitor.db"
            store.init_monitor_db(db_path)
            reports_dir = mon_dir / "reports"
            reports_dir.mkdir(parents=True, exist_ok=True)
            saved_report = reports_dir / "old-report.txt"
            saved_report.write_text("keep me", encoding="utf-8")

            with patch.dict(os.environ, {"MOD_DATA_DIR": str(data_dir)}):
                # 1. Chưa setup -> raise ModCLIError
                with self.assertRaises(ModCLIError):
                    monitor_cli.main(["reset"])

                monitor_config.save_monitor_config(
                    {"enabled": True, "monitor_dir": str(mon_dir), "db_path": str(db_path)}
                )

                # 2. DB đang có 0 bản ghi -> dừng và KHÔNG tăng reset_count
                buf_empty = io.StringIO()
                with contextlib.redirect_stdout(buf_empty), self.assertRaises(SystemExit) as cm_empty:
                    monitor_cli.main(["reset"])
                self.assertEqual(cm_empty.exception.code, 0)
                self.assertTrue(monitor_cli.consume_skip_monitor_log())
                self.assertEqual(store.check_monitor_health(db_path)["reset_count"], 0)

                # Seed 2 events
                now_utc = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
                store.record_event(db_path, schema.build_monitor_event(["ls", "-k", "a"], now_utc=now_utc))
                store.record_event(db_path, schema.build_monitor_event(["doctor"], now_utc=now_utc))
                self.assertEqual(store.check_monitor_health(db_path)["event_count"], 2)

                # 3. Nhập sai từ khóa xác nhận ("reset", "y", "") -> KHÔNG xóa
                for bad_confirm in ("reset", "y", ""):
                    buf_bad = io.StringIO()
                    with (
                        patch("builtins.input", side_effect=[bad_confirm]),
                        contextlib.redirect_stdout(buf_bad),
                        self.assertRaises(SystemExit) as cm_bad,
                    ):
                        monitor_cli.main(["reset"])
                    self.assertEqual(cm_bad.exception.code, 0)
                    self.assertEqual(store.check_monitor_health(db_path)["event_count"], 2)
                    self.assertEqual(store.check_monitor_health(db_path)["reset_count"], 0)

                # 4. Nhập đúng "RESET" -> xóa toàn bộ event/flag, giữ reports/, tăng reset_count lên 1
                buf_ok = io.StringIO()
                with (
                    patch("builtins.input", side_effect=["RESET"]),
                    contextlib.redirect_stdout(buf_ok),
                    self.assertRaises(SystemExit) as cm_ok,
                ):
                    monitor_cli.main(["reset"])
                self.assertEqual(cm_ok.exception.code, 0)
                self.assertTrue(monitor_cli.consume_skip_monitor_log())
                health_after = store.check_monitor_health(db_path)
                self.assertEqual(health_after["event_count"], 0)
                self.assertEqual(health_after["flag_count"], 0)
                self.assertEqual(health_after["reset_count"], 1)
                self.assertTrue(bool(health_after["last_reset_at"]))
                self.assertTrue(saved_report.is_file())

                # 5. Report (`txt`/`md`/`html`) & `setup-monitor` đều hiển thị reset_count = 1
                rep_data = analytics.build_report_data(db_path, now_utc=now_utc)
                self.assertEqual(rep_data.reset_count, 1)
                self.assertIn("Số lần reset monitor : 1", renderers.render_txt(rep_data))
                self.assertIn("**Số lần reset monitor:** **1**", renderers.render_md(rep_data))
                self.assertIn("Số lần reset", renderers.render_html(rep_data))

                buf_setup = io.StringIO()
                with contextlib.redirect_stdout(buf_setup), self.assertRaises(SystemExit) as cm_setup:
                    setup_cmd.main([])
                self.assertEqual(cm_setup.exception.code, 0)
                self.assertIn("Số lần reset : 1", buf_setup.getvalue())

                # 6. Seed lại rồi reset lần 2 -> reset_count tăng lên 2
                store.record_event(db_path, schema.build_monitor_event(["ls"], now_utc=now_utc))
                with (
                    patch("builtins.input", side_effect=["RESET"]),
                    contextlib.redirect_stdout(io.StringIO()),
                    self.assertRaises(SystemExit),
                ):
                    monitor_cli.main(["reset"])
                self.assertEqual(store.check_monitor_health(db_path)["reset_count"], 2)

    def test_real_cli_monitor_reset_does_not_self_log(self):
        main_py = str(SRC_DIR / "main.py")
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            mon_dir = Path(tmp) / "mon"
            db_path = mon_dir / "mod_monitor.db"
            store.init_monitor_db(db_path)
            store.record_event(db_path, schema.build_monitor_event(["ls", "-k", "demo"]))
            data_dir.mkdir(parents=True, exist_ok=True)
            (data_dir / "monitor-config.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "enabled": True,
                        "monitor_dir": str(mon_dir),
                        "db_path": str(db_path),
                    }
                ),
                encoding="utf-8",
            )
            env = dict(os.environ)
            env["MOD_DATA_DIR"] = str(data_dir)
            proc = subprocess.run(
                [sys.executable, main_py, "monitor", "reset"],
                input="RESET\n",
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            time.sleep(0.5)
            health = store.check_monitor_health(db_path)
            self.assertEqual(health["event_count"], 0)
            self.assertEqual(health["flag_count"], 0)
            self.assertEqual(health["reset_count"], 1)


class TestMainMonitorEndToEnd(unittest.TestCase):
    def test_real_cli_skips_when_unconfigured_and_logs_async_when_enabled(self):
        main_py = str(SRC_DIR / "main.py")
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Chưa setup monitor -> chạy `mod ls -k prompt` KHÔNG tạo file config/DB nào
            unconfigured_dir = Path(tmp) / "no_mon"
            env1 = dict(os.environ)
            env1["MOD_DATA_DIR"] = str(unconfigured_dir)
            proc1 = subprocess.run(
                [sys.executable, main_py, "ls", "-k", "prompt"],
                env=env1,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc1.returncode, 0)
            self.assertFalse((unconfigured_dir / "monitor-config.json").exists())

            # 2. Đã setup monitor -> chạy `mod ls -k prompt` ghi nền qua detached worker vào SQLite
            configured_dir = Path(tmp) / "with_mon"
            mon_dir = Path(tmp) / "db_dir"
            db_path = mon_dir / "mod_monitor.db"
            store.init_monitor_db(db_path)
            configured_dir.mkdir(parents=True, exist_ok=True)
            (configured_dir / "monitor-config.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "enabled": True,
                        "monitor_dir": str(mon_dir),
                        "db_path": str(db_path),
                    }
                ),
                encoding="utf-8",
            )
            env2 = dict(os.environ)
            env2["MOD_DATA_DIR"] = str(configured_dir)
            proc2 = subprocess.run(
                [sys.executable, main_py, "ls", "-k", "prompt"],
                env=env2,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc2.returncode, 0)

            # Chờ tiến trình nền detached ghi xong (tối đa 5 giây trong môi trường test)
            deadline = time.time() + 5.0
            events = []
            while time.time() < deadline:
                events = store.fetch_all_events_for_analytics(db_path)
                if events:
                    break
                time.sleep(0.1)

            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["cmd_type"], "ls")
            self.assertIsNone(events[0]["action"])
            self.assertEqual(events[0]["flags"], ["-k"])
            self.assertEqual(events[0]["exit_code"], 0)
            self.assertEqual(events[0]["status"], "ok")

            # 3. Chạy `mod monitor stop -y` -> lệnh tiếp theo KHÔNG được ghi thêm vào DB
            proc_stop = subprocess.run(
                [sys.executable, main_py, "monitor", "stop", "-y"],
                env=env2,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc_stop.returncode, 0, msg=proc_stop.stderr + proc_stop.stdout)

            proc_paused = subprocess.run(
                [sys.executable, main_py, "ls", "-k", "folder"],
                env=env2,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc_paused.returncode, 0)
            time.sleep(0.5)
            self.assertEqual(len(store.fetch_all_events_for_analytics(db_path)), 1)

            # 4. Khi `enabled: false`, fast-path trong main.py KHÔNG import features.monitor.*
            probe_code = (
                f"import sys; sys.path.insert(0, {str(SRC_DIR)!r}); "
                "import main; "
                "main._emit_cli_monitor_event(['ls'], info_flag=False, duration_ms=1, exit_code=0, status='ok'); "
                "assert 'features.monitor.schema' not in sys.modules, 'schema imported while stopped!'; "
                "assert 'features.monitor.writer' not in sys.modules, 'writer imported while stopped!'; "
                "print('FAST_PATH_SKIPPED')"
            )
            proc_probe = subprocess.run(
                [sys.executable, "-c", probe_code],
                env=env2,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc_probe.returncode, 0, msg=proc_probe.stderr)
            self.assertIn("FAST_PATH_SKIPPED", proc_probe.stdout)

            # 5. Chạy `mod monitor start -y` -> lệnh tiếp theo ghi log trở lại bình thường
            proc_start = subprocess.run(
                [sys.executable, main_py, "monitor", "start", "-y"],
                env=env2,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc_start.returncode, 0, msg=proc_start.stderr + proc_start.stdout)

            proc_resumed = subprocess.run(
                [sys.executable, main_py, "ls", "-k", "folder"],
                env=env2,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc_resumed.returncode, 0)

            deadline = time.time() + 5.0
            resumed_events = []
            while time.time() < deadline:
                resumed_events = store.fetch_all_events_for_analytics(db_path)
                if any(ev["cmd_type"] == "ls" and ev["flags"] == ["-k"] for ev in resumed_events[1:]):
                    break
                time.sleep(0.1)

            self.assertTrue(
                any(ev["cmd_type"] == "ls" and ev["flags"] == ["-k"] for ev in resumed_events[1:]),
                msg=f"Expected resumed `ls -k` event after monitor start, got: {resumed_events}",
            )


if __name__ == "__main__":
    unittest.main()
