"""Unit tests for home/dot_local/lib/winapp.py."""

from __future__ import annotations

import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _helpers import IS_WINDOWS, load_lib  # noqa: E402

winapp = load_lib("winapp")


class ParseArgsTests(unittest.TestCase):
    def test_modes_and_arity(self) -> None:
        self.assertEqual(winapp.parse_args([]), winapp.ParsedArgs("detach", ()))
        self.assertEqual(winapp.parse_args(["-f", "notepad"]), winapp.ParsedArgs("foreground", ("notepad",)))
        self.assertEqual(winapp.parse_args(["--detach", "app", "path"]), winapp.ParsedArgs("detach", ("app", "path")))
        self.assertEqual(winapp.parse_args(["--list"]), winapp.ParsedArgs("list", ()))
        self.assertEqual(winapp.parse_args(["-a", "foo", "C:\\foo.exe"]), winapp.ParsedArgs("add", ("foo", "C:\\foo.exe")))
        self.assertEqual(winapp.parse_args(["-c", "foo", "C:\\bar.exe"]), winapp.ParsedArgs("change", ("foo", "C:\\bar.exe")))
        self.assertEqual(winapp.parse_args(["--help"]), winapp.ParsedArgs("help", ()))

        for bad in (["--list", "extra"], ["--add", "only-one"], ["a", "b", "c"], ["--unknown"]):
            with self.assertRaises(winapp.UsageError, msg=str(bad)):
                winapp.parse_args(bad)


class RegistryTests(unittest.TestCase):
    def test_roundtrip_and_edits(self) -> None:
        entries = [("editor", r"C:\Apps\Editor.exe"), ("viewer-2", r"C:\Apps\View.exe")]
        raw = winapp.serialize_registry(entries)
        self.assertEqual(winapp.parse_registry(raw), entries)

        added = winapp.apply_registry_edit(entries, "add", "calc", r"C:\Windows\calc.exe")
        self.assertEqual(added[-1], ("calc", r"C:\Windows\calc.exe"))
        changed = winapp.apply_registry_edit(added, "change", "editor", r"C:\Apps\New.exe")
        self.assertEqual(changed[0], ("editor", r"C:\Apps\New.exe"))

        with self.assertRaisesRegex(ValueError, "App already exists"):
            winapp.apply_registry_edit(entries, "add", "editor", r"C:\x.exe")
        with self.assertRaisesRegex(ValueError, "Unknown app"):
            winapp.apply_registry_edit(entries, "change", "missing", r"C:\x.exe")

    def test_rejects_malformed_and_duplicate_entries(self) -> None:
        for bad in (
            "no-tab-here\n",
            "BadName\tC:\\a.exe\n",
            "good\t\n",
            "good\tC:\\a.exe\textra\n",
            "dup\tC:\\a.exe\ndup\tC:\\b.exe\n",
        ):
            with self.assertRaises(ValueError, msg=bad):
                winapp.parse_registry(bad)

    def test_format_registry_list(self) -> None:
        text = winapp.format_registry_list([("app", r"C:\a.exe")])
        self.assertEqual(text, "APP          WINDOWS_EXECUTABLE\napp          C:\\a.exe")


class TargetSelectionTests(unittest.TestCase):
    def test_disambiguates_program_vs_path(self) -> None:
        self.assertEqual(winapp.select_launch_target([], path_exists=lambda _: False), ("explorer.exe", ""))
        self.assertEqual(winapp.select_launch_target(["notepad"], path_exists=lambda _: False), ("notepad", ""))
        self.assertEqual(winapp.select_launch_target(["localfile"], path_exists=lambda p: p == "localfile"), ("explorer.exe", "localfile"))
        self.assertEqual(winapp.select_launch_target(["./name"], path_exists=lambda _: False), ("explorer.exe", "./name"))
        self.assertEqual(winapp.select_launch_target(["", r"C:\dir"], path_exists=lambda _: False), ("explorer.exe", r"C:\dir"))
        self.assertEqual(winapp.select_launch_target(["notepad", "file.txt"], path_exists=lambda _: False), ("notepad", "file.txt"))


class WslPathErrorTests(unittest.TestCase):
    def test_to_windows_raises_runtime_error_with_detail(self) -> None:
        failed = subprocess.CompletedProcess(
            args=["wslpath", "-w", "--", "/bad"],
            returncode=1,
            stdout="",
            stderr="wslpath: /bad: Permission denied\n",
        )
        with mock.patch.object(winapp.subprocess, "run", return_value=failed):
            with self.assertRaisesRegex(RuntimeError, r"wslpath failed for /bad: wslpath: /bad: Permission denied"):
                winapp._to_windows("/bad")

    def test_main_reports_wslpath_failure_cleanly_on_add(self) -> None:
        with tempfile.TemporaryDirectory(prefix="winapp-err-") as tmp:
            fake_exe = Path(tmp) / "sample.exe"
            fake_exe.write_text("#!/bin/sh\n", encoding="utf-8")
            fake_exe.chmod(0o755)
            failed = subprocess.CompletedProcess(
                args=["wslpath", "-w", "--", str(fake_exe)],
                returncode=1,
                stdout="",
                stderr="conversion error",
            )
            stderr = io.StringIO()
            with (
                mock.patch.dict(winapp.os.environ, {"HOME": tmp}),
                # A native Windows temp path is not a WSL path. Stub just the first
                # conversion so the failure under test is always wslpath -w.
                mock.patch.object(winapp, "_to_linux", return_value=str(fake_exe))
                if IS_WINDOWS else contextlib.nullcontext(),
                mock.patch.object(winapp.subprocess, "run", return_value=failed),
                mock.patch.object(sys, "stderr", stderr),
            ):
                rc = winapp.main(["--add", "sample", str(fake_exe)])
            self.assertEqual(rc, 1)
            self.assertIn("wslpath failed for", stderr.getvalue())
            self.assertIn("conversion error", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
