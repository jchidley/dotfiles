"""Unit tests for home/dot_local/lib/_win_exec.py."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest

MODULE_PATH = Path(__file__).resolve().parents[1] / "home" / "dot_local" / "lib" / "_win_exec.py"


def load_module():
    spec = importlib.util.spec_from_file_location("_win_exec", MODULE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


win_exec = load_module()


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
