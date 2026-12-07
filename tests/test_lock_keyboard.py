"""Automated unit tests cho `src/features/lock_keyboard/lock_keyboard.py` (không cài hook thật lên máy)."""

import ctypes
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from features.lock_keyboard import lock_keyboard as lk


def make_fake_api() -> MagicMock:
    """Tạo Win32API giả lập với các giá trị trả về chuẩn cho kernel32 & user32."""
    api = MagicMock()
    api.HOOKPROC = MagicMock(side_effect=lambda fn: fn)
    api.user32 = MagicMock()
    api.kernel32 = MagicMock()
    api.user32.GetAsyncKeyState.return_value = 0
    api.user32.PeekMessageW.return_value = 0
    api.kernel32.GetModuleHandleW.return_value = 0x1000
    return api


class TestCLIAndValidation(unittest.TestCase):
    def test_default_action_is_lock_with_default_timeout(self):
        parser = lk.build_parser()
        args = parser.parse_args([])
        self.assertEqual(args.action, "lock")
        self.assertEqual(args.timeout, lk.DEFAULT_TIMEOUT_SECONDS)
        self.assertFalse(args.foreground)

    def test_custom_timeout_and_subcommands(self):
        parser = lk.build_parser()
        for cmd in ("lock", "unlock", "toggle", "status", "launchers"):
            parsed = parser.parse_args([cmd])
            self.assertEqual(parsed.action, cmd)

        parsed_timeout = parser.parse_args(["--timeout", "600"])
        self.assertEqual(parsed_timeout.action, "lock")
        self.assertEqual(parsed_timeout.timeout, 600)

    def test_invalid_timeout_rejected(self):
        parser = lk.build_parser()
        for bad in ("0", "-10", "abc", "999999"):
            with patch("sys.stderr", new=MagicMock()), self.assertRaises(SystemExit) as cm:
                parser.parse_args(["--timeout", bad])
            self.assertEqual(cm.exception.code, 2)

    def test_pointer_sized_types_definition(self):
        self.assertEqual(ctypes.sizeof(lk.ULONG_PTR), ctypes.sizeof(ctypes.c_void_p))
        self.assertEqual(ctypes.sizeof(lk.LRESULT), ctypes.sizeof(ctypes.c_void_p))
        fields = dict(lk.KBDLLHOOKSTRUCT._fields_)
        self.assertIs(fields["dwExtraInfo"], lk.ULONG_PTR)


class TestSynchronizationStatus(unittest.TestCase):
    def test_status_unlocked_when_mutex_missing(self):
        api = make_fake_api()
        api.kernel32.OpenMutexW.return_value = None
        with patch("ctypes.get_last_error", return_value=lk.ERROR_FILE_NOT_FOUND):
            self.assertEqual(lk.get_lock_status(api), lk.STATUS_UNLOCKED)

    def test_status_unlocked_when_mutex_abandoned_releases_mutex(self):
        api = make_fake_api()
        api.kernel32.OpenMutexW.return_value = 101
        api.kernel32.WaitForSingleObject.return_value = lk.WAIT_ABANDONED_0
        self.assertEqual(lk.get_lock_status(api), lk.STATUS_UNLOCKED)
        api.kernel32.ReleaseMutex.assert_called_once_with(101)
        api.kernel32.CloseHandle.assert_called_once_with(101)

    def test_status_starting_when_mutex_held_but_ready_event_unsignaled(self):
        api = make_fake_api()
        api.kernel32.OpenMutexW.return_value = 101
        api.kernel32.OpenEventW.side_effect = [None, 202]  # stop_ev missing, ready_ev present
        api.kernel32.WaitForSingleObject.side_effect = [lk.WAIT_TIMEOUT, lk.WAIT_TIMEOUT]
        self.assertEqual(lk.get_lock_status(api), lk.STATUS_STARTING)

    def test_status_locked_when_mutex_held_and_ready_event_signaled(self):
        api = make_fake_api()
        api.kernel32.OpenMutexW.return_value = 101
        api.kernel32.OpenEventW.side_effect = [None, 202]
        api.kernel32.WaitForSingleObject.side_effect = [lk.WAIT_TIMEOUT, lk.WAIT_OBJECT_0]
        self.assertEqual(lk.get_lock_status(api), lk.STATUS_LOCKED)

    def test_status_stopping_when_stop_event_signaled(self):
        api = make_fake_api()
        api.kernel32.OpenMutexW.return_value = 101
        api.kernel32.OpenEventW.side_effect = [303]
        api.kernel32.WaitForSingleObject.side_effect = [lk.WAIT_TIMEOUT, lk.WAIT_OBJECT_0]
        self.assertEqual(lk.get_lock_status(api), lk.STATUS_STOPPING)


class TestLockUnlockToggleAndCleanup(unittest.TestCase):
    def test_lock_is_idempotent_when_already_locked(self):
        api = make_fake_api()
        with (
            patch.object(lk, "get_lock_status", return_value=lk.STATUS_LOCKED),
            patch.object(lk, "_spawn_detached_worker") as spawn_mock,
        ):
            rc = lk.handle_lock(300, api=api)
        self.assertEqual(rc, 0)
        spawn_mock.assert_not_called()

    def test_lock_spawns_worker_and_waits_until_locked(self):
        api = make_fake_api()
        dummy_proc = SimpleNamespace(poll=lambda: None, terminate=MagicMock())
        with (
            patch.object(lk, "get_lock_status", side_effect=[lk.STATUS_UNLOCKED, lk.STATUS_STARTING, lk.STATUS_LOCKED]),
            patch.object(lk, "_spawn_detached_worker", return_value=dummy_proc),
            patch("time.sleep"),
        ):
            rc = lk.handle_lock(300, api=api)
        self.assertEqual(rc, 0)
        dummy_proc.terminate.assert_not_called()

    def test_lock_raises_if_worker_exits_early(self):
        api = make_fake_api()
        dummy_proc = SimpleNamespace(poll=lambda: 1, terminate=MagicMock())
        with (
            patch.object(lk, "get_lock_status", side_effect=[lk.STATUS_UNLOCKED, lk.STATUS_STARTING]),
            patch.object(lk, "_spawn_detached_worker", return_value=dummy_proc),
        ):
            with self.assertRaises(lk.KeyboardLockError):
                lk.handle_lock(300, api=api)

    def test_unlock_is_idempotent_when_already_unlocked(self):
        api = make_fake_api()
        with patch.object(lk, "get_lock_status", return_value=lk.STATUS_UNLOCKED):
            rc = lk.handle_unlock(api=api)
        self.assertEqual(rc, 0)
        api.kernel32.OpenEventW.assert_not_called()

    def test_unlock_signals_stop_event_and_waits_for_mutex_release(self):
        api = make_fake_api()
        api.kernel32.OpenEventW.return_value = 303
        api.kernel32.SetEvent.return_value = 1
        api.kernel32.OpenMutexW.return_value = 101
        api.kernel32.WaitForSingleObject.return_value = lk.WAIT_OBJECT_0
        with patch.object(lk, "get_lock_status", return_value=lk.STATUS_LOCKED):
            rc = lk.handle_unlock(api=api)
        self.assertEqual(rc, 0)
        api.kernel32.SetEvent.assert_called_once_with(303)
        api.kernel32.ReleaseMutex.assert_called_once_with(101)
        api.kernel32.CloseHandle.assert_any_call(303)
        api.kernel32.CloseHandle.assert_any_call(101)

    def test_toggle_routes_by_real_status(self):
        api = make_fake_api()
        with (
            patch.object(lk, "get_lock_status", return_value=lk.STATUS_UNLOCKED),
            patch.object(lk, "handle_lock", return_value=0) as lock_mock,
        ):
            self.assertEqual(lk.handle_toggle(450, api=api), 0)
        lock_mock.assert_called_once_with(timeout_seconds=450, foreground=False, api=api)

        with (
            patch.object(lk, "get_lock_status", return_value=lk.STATUS_LOCKED),
            patch.object(lk, "handle_unlock", return_value=0) as unlock_mock,
        ):
            self.assertEqual(lk.handle_toggle(450, api=api), 0)
        unlock_mock.assert_called_once_with(api=api)

    def test_worker_cleans_up_handles_when_hook_install_fails(self):
        api = make_fake_api()
        api.kernel32.CreateMutexW.return_value = 101
        api.kernel32.WaitForSingleObject.return_value = lk.WAIT_OBJECT_0
        api.kernel32.CreateEventW.side_effect = [202, 303]
        api.user32.SetWindowsHookExW.return_value = None

        with patch("ctypes.get_last_error", return_value=5), self.assertRaises(lk.KeyboardLockError):
            lk.run_worker(300, api=api)

        api.kernel32.ResetEvent.assert_any_call(202)
        api.user32.UnhookWindowsHookEx.assert_not_called()
        api.kernel32.CloseHandle.assert_any_call(303)
        api.kernel32.CloseHandle.assert_any_call(202)
        api.kernel32.ReleaseMutex.assert_called_once_with(101)
        api.kernel32.CloseHandle.assert_any_call(101)

    def test_worker_recovers_abandoned_mutex_and_unhooks_on_stop_event(self):
        api = make_fake_api()
        api.kernel32.CreateMutexW.return_value = 101
        api.kernel32.WaitForSingleObject.return_value = lk.WAIT_ABANDONED_0
        api.kernel32.CreateEventW.side_effect = [202, 303]
        api.user32.SetWindowsHookExW.return_value = 999
        api.kernel32.SetEvent.return_value = 1
        api.user32.MsgWaitForMultipleObjectsEx.return_value = lk.WAIT_OBJECT_0

        rc = lk.run_worker(300, api=api)
        self.assertEqual(rc, 0)
        api.user32.SetWindowsHookExW.assert_called_once()
        api.kernel32.SetEvent.assert_called_once_with(202)
        api.user32.UnhookWindowsHookEx.assert_called_once_with(999)
        api.kernel32.ReleaseMutex.assert_called_once_with(101)


if __name__ == "__main__":
    unittest.main(verbosity=2)
