"""Unit tests for home/dot_local/lib/_win_exec.py."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _helpers import load_lib  # noqa: E402

win_exec = load_lib("_win_exec")


class ResolveWindowsCommandTests(unittest.TestCase):
    def test_extension_priority_and_directory_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "first"
            second = Path(tmp) / "second"
            first.mkdir()
            second.mkdir()

            exe = first / "tool.exe"
            exe.write_text("", encoding="utf-8")
            (first / "tool.ps1").write_text("", encoding="utf-8")

            ps1 = first / "scripted.ps1"
            ps1.write_text("", encoding="utf-8")
            (first / "scripted.cmd").write_text("", encoding="utf-8")

            cmd = first / "batch.cmd"
            cmd.write_text("", encoding="utf-8")
            (second / "scripted.exe").write_text("", encoding="utf-8")

            search_path = os.pathsep.join([str(first), str(second)])
            self.assertEqual(
                win_exec.resolve_windows_command("tool", path=search_path, pwsh="pwsh-arg"),
                [str(exe)],
            )
            self.assertEqual(
                win_exec.resolve_windows_command("scripted", path=search_path, pwsh="pwsh-arg"),
                ["pwsh-arg", "-NoLogo", "-NoProfile", "-File", str(ps1)],
            )
            self.assertEqual(
                win_exec.resolve_windows_command("batch", path=search_path, pwsh="pwsh-arg"),
                [str(cmd)],
            )
            self.assertIsNone(win_exec.resolve_windows_command("missing", path=search_path, pwsh="pwsh-arg"))

    def test_pwsh_env_var_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ps1 = Path(tmp) / "pi.ps1"
            ps1.write_text("", encoding="utf-8")
            old = os.environ.get("TEST_WIN_EXEC_PWSH")
            os.environ["TEST_WIN_EXEC_PWSH"] = "pwsh-env"
            try:
                self.assertEqual(
                    win_exec.resolve_windows_command("pi", path=tmp, pwsh_env_var="TEST_WIN_EXEC_PWSH"),
                    ["pwsh-env", "-NoLogo", "-NoProfile", "-File", str(ps1)],
                )
            finally:
                if old is None:
                    os.environ.pop("TEST_WIN_EXEC_PWSH", None)
                else:
                    os.environ["TEST_WIN_EXEC_PWSH"] = old


if __name__ == "__main__":
    unittest.main()
