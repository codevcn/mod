import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from features import print_os_info, print_pc_power


SAMPLE_HW_DATA = {
    "CPU": {
        "Name": "AMD Ryzen 5 3500U with Radeon Vega Mobile Gfx",
        "BaseSpeed": "2.10 GHz",
        "Sockets": 1,
        "Cores": 4,
        "LogicalProcessors": 8,
        "Virtualization": "Enabled",
        "L1Cache": "384 KB",
        "L2Cache": "2.0 MB",
        "L3Cache": "4.0 MB",
        "Utilization": "0%",
        "Speed": "2.10 GHz",
        "UpTime": "0:06:10:22",
        "Processes": 306,
        "Threads": 3461,
        "Handles": 120648,
    },
    "Memory": {
        "Title": "16.0 GB DDR4",
        "Speed": "2400 MT/s",
        "Slots": "2 of 2",
        "FormFactor": "SODIMM",
        "HardwareReserved": "2.1 GB",
        "Available": "1.6 GB",
        "Cached": "1.3 GB",
        "Committed": "13.9/20.4 GB",
        "PagedPool": "607 MB",
        "NonPagedPool": "581 MB",
        "InUse": "12.3 GB (0 MB)",
    },
    "Disks": [
        {
            "Title": "Disk 0 (C: D:)",
            "Model": "CL1-3D512-Q11 NVMe SSSTC 512GB",
            "Capacity": "477 GB",
            "Formatted": "477 GB",
            "SystemDisk": "Yes",
            "PageFile": "Yes",
            "Type": "SSD",
            "ReadSpeed": "0 KB/s",
            "WriteSpeed": "0 KB/s",
            "ActiveTime": "0%",
            "ResponseTime": "0 ms",
        }
    ],
    "WiFi": {
        "AdapterDesc": "Realtek 8821CE Wireless LAN 802.11ac PCI-E NIC",
        "AdapterName": "Wi-Fi",
        "SSID": "DLM",
        "ConnectionType": "802.11ac",
        "IPv4": "192.168.2.10",
        "IPv6": "fe80::1%11",
        "Receive": "0 Kbps",
        "Send": "0 Kbps",
    },
    "GPUs": [
        {
            "Title": "GPU 0",
            "Name": "AMD Radeon(TM) Graphics",
            "DriverVersion": "31.0.21924.1004",
            "DriverDate": "1/14/2026",
            "DirectX": "12 (FL 12.1)",
            "Location": "PCI bus 4, device 0, function 0",
            "Utilization": "2%",
            "Dedicated": "0.4/2.0 GB",
            "Shared": "0.1/6.9 GB",
            "GPUMemory": "0.5/8.9 GB",
        }
    ],
}


class TestPrintPcPowerClipboard(unittest.TestCase):
    def test_copies_exact_specs_without_progress_or_confirmation(self):
        captured: list[str] = []
        buf = io.StringIO()
        with (
            patch.object(print_pc_power, "gather_pc_power_data", return_value=SAMPLE_HW_DATA),
            patch("features.prompt_cli.copy_text_to_clipboard", side_effect=captured.append),
            contextlib.redirect_stdout(buf),
        ):
            print_pc_power.print_pc_power([])

        self.assertEqual(len(captured), 1)
        copied = captured[0]
        self.assertTrue(copied.startswith("CPU\n"))
        self.assertIn("AMD Ryzen 5 3500U", copied)
        self.assertIn("Memory", copied)
        self.assertIn("Disk 0 (C: D:)", copied)
        self.assertIn("Wi-Fi", copied)
        self.assertIn("GPU Memory\t0.5/8.9 GB", copied)
        self.assertNotIn("Thu thập dữ liệu", copied)
        self.assertNotIn("Đã copy thông tin phần cứng", copied)
        self.assertIn("Đã copy thông tin phần cứng vào clipboard", buf.getvalue())

    def test_clipboard_failure_warns_without_crashing(self):
        buf = io.StringIO()
        with (
            patch.object(print_pc_power, "gather_pc_power_data", return_value=SAMPLE_HW_DATA),
            patch("features.prompt_cli.copy_text_to_clipboard", side_effect=RuntimeError("clipboard busy")),
            contextlib.redirect_stdout(buf),
        ):
            print_pc_power.print_pc_power([])

        out = buf.getvalue()
        self.assertIn("AMD Ryzen 5 3500U", out)
        self.assertIn("Không thể copy vào clipboard", out)


class TestPrintOsInfoGracefulCancel(unittest.TestCase):
    def test_main_prints_expected_sections(self):
        fake_sysinfo = (
            "OS Name: Microsoft Windows 11\n"
            "OS Version: 10.0\n"
            "System Type: x64-based PC\n"
            "Total Physical Memory: 16,384 MB\n"
        )
        buf = io.StringIO()
        with (
            patch.object(print_os_info, "get_systeminfo_output", return_value=fake_sysinfo),
            patch.object(print_os_info, "get_cpu_output", return_value="Name\nAMD Ryzen 5 3500U\n"),
            patch.object(print_os_info, "get_ipconfig_output", return_value="   IPv4 Address. . : 192.168.1.2\n"),
            contextlib.redirect_stdout(buf),
        ):
            print_os_info.main([])
        out = buf.getvalue()
        self.assertIn("Microsoft Windows 11", out)
        self.assertIn("AMD Ryzen 5 3500U", out)
        self.assertIn("192.168.1.2", out)

    def test_cancel_with_q_terminates_child_and_exits_cleanly(self):
        fake_proc = MagicMock()
        fake_proc.poll.side_effect = [None, None, 0]
        fake_proc.stdout = io.StringIO("")
        fake_proc.stderr = io.StringIO("")

        buf = io.StringIO()
        with (
            patch.object(print_os_info, "resolve_executable", return_value=r"C:\Windows\System32\systeminfo.exe"),
            patch.object(print_os_info.subprocess, "Popen", return_value=fake_proc) as mock_popen,
            patch.object(print_os_info, "poll_cancel_key", side_effect=[None, ("phím 'q'", 0)]),
            patch.object(print_os_info.time, "sleep"),
            contextlib.redirect_stdout(buf),
        ):
            print_os_info.main([])

        self.assertFalse(mock_popen.call_args.kwargs.get("shell"))
        fake_proc.terminate.assert_called_once()
        self.assertIn("phím 'q'", buf.getvalue())

    def test_cancel_with_keyboard_interrupt_terminates_child_and_exits_130(self):
        fake_proc = MagicMock()
        fake_proc.poll.side_effect = [None, None, 0]
        fake_proc.stdout = io.StringIO("")
        fake_proc.stderr = io.StringIO("")

        buf = io.StringIO()
        with (
            patch.object(print_os_info, "resolve_executable", return_value=r"C:\Windows\System32\systeminfo.exe"),
            patch.object(print_os_info.subprocess, "Popen", return_value=fake_proc),
            patch.object(print_os_info, "poll_cancel_key", return_value=None),
            patch.object(print_os_info.time, "sleep", side_effect=KeyboardInterrupt),
            contextlib.redirect_stdout(buf),
        ):
            with self.assertRaises(SystemExit) as cm:
                print_os_info.main([])

        self.assertEqual(cm.exception.code, 130)
        fake_proc.terminate.assert_called_once()
        self.assertIn("Ctrl+C", buf.getvalue())

    def test_cancel_before_subprocess_skips_spawn(self):
        buf = io.StringIO()
        with (
            patch.object(print_os_info, "resolve_executable", return_value=r"C:\Windows\System32\systeminfo.exe"),
            patch.object(print_os_info.subprocess, "Popen") as mock_popen,
            patch.object(print_os_info, "poll_cancel_key", return_value=("phím 'q'", 0)),
            contextlib.redirect_stdout(buf),
        ):
            print_os_info.main([])
        mock_popen.assert_not_called()
        self.assertIn("phím 'q'", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
