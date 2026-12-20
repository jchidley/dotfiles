"""Unit tests for home/dot_local/lib/pimin.py."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest

MODULE_PATH = Path(__file__).resolve().parents[1] / "home" / "dot_local" / "lib" / "pimin.py"


def load_module():
    spec = importlib.util.spec_from_file_location("pimin", MODULE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    lib_dir = str(MODULE_PATH.parent)
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


pimin = load_module()
LITERAL_ARGS = ["--print", "a b", "", "*", 'quote"', "--", "after separator"]


class BuildCommandTests(unittest.TestCase):
    def test_pimin_linux_and_windows(self) -> None:
        self.assertEqual(
            pimin.build_command("pimin", LITERAL_ARGS, is_windows=False),
            (
                "pi",
                [
                    "-ne", "-ns", "-np", "-nc", "--no-themes", "--no-approve",
                    "-e", "builtin:codemode", "--no-mcp",
                    "--tools", "read,bash,edit,write,codemode",
                    *LITERAL_ARGS,
                ],
            ),
        )
        self.assertEqual(
            pimin.build_command("pimin", LITERAL_ARGS, is_windows=True),
            (
                "pi",
                [
                    "-ne", "-ns", "-np", "-nc", "--no-themes", "--no-approve",
                    "-e", "builtin:codemode", "--no-mcp",
                    "--tools", "read,powershell,edit,write,codemode",
                    *LITERAL_ARGS,
                ],
            ),
        )

    def test_jpimin_linux_and_windows(self) -> None:
        self.assertEqual(
            pimin.build_command("jpimin", LITERAL_ARGS, is_windows=False),
            (
                "jpi",
                [
                    "-ne", "-ns", "-np", "-nc", "--no-themes", "--no-approve",
                    "--tools", "read,bash,edit,write",
                    *LITERAL_ARGS,
                ],
            ),
        )
        self.assertEqual(
            pimin.build_command("jpimin", LITERAL_ARGS, is_windows=True),
            (
                "jpi",
                [
                    "-ne", "-ns", "-np", "-nc", "--no-themes", "--no-approve",
                    "--tools", "read,powershell,edit,write",
                    *LITERAL_ARGS,
                ],
            ),
        )


class ResolveWindowsCommandTests(unittest.TestCase):
    def test_extension_priority_and_pwsh_wrapping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "first"
            second = Path(tmp) / "second"
            first.mkdir()
            second.mkdir()

            exe = first / "pi.exe"
            exe.write_text("", encoding="utf-8")
            (first / "pi.ps1").write_text("", encoding="utf-8")

            jpi_ps1 = first / "jpi.ps1"
            jpi_ps1.write_text("", encoding="utf-8")
            (first / "jpi.cmd").write_text("", encoding="utf-8")

            (second / "jpi.exe").write_text("", encoding="utf-8")
            cmd = second / "other.cmd"
            cmd.write_text("", encoding="utf-8")

            search_path = os.pathsep.join([str(first), str(second)])
            self.assertEqual(
                pimin.resolve_windows_command("pi", path=search_path, pwsh="pwsh-custom"),
                [str(exe)],
            )
            self.assertEqual(
                pimin.resolve_windows_command("jpi", path=search_path, pwsh="pwsh-custom"),
                ["pwsh-custom", "-NoLogo", "-NoProfile", "-File", str(jpi_ps1)],
            )
            self.assertEqual(
                pimin.resolve_windows_command("other", path=search_path, pwsh="pwsh-custom"),
                [str(cmd)],
            )
            self.assertIsNone(
                pimin.resolve_windows_command("missing", path=search_path, pwsh="pwsh-custom")
            )


if __name__ == "__main__":
    unittest.main()
