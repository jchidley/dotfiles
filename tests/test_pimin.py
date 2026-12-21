"""Unit tests for home/dot_local/lib/pimin.py."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _helpers import (  # noqa: E402
    IS_WINDOWS,
    REPO_ROOT,
    load_lib,
    ps_single_quote,
    render_chezmoiignore,
    resolve_uv,
    uv_env_overrides,
    write_executable,
)

pimin = load_lib("pimin")
MINIMAL_FLAGS = ["-ne", "-ns", "-np", "-nc", "--no-themes", "--no-approve"]
CODEMODE_FLAGS = ["-e", "builtin:codemode", "--no-mcp"]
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


class PiminLauncherTests(unittest.TestCase):
    def test_chezmoiignore_gates_launchers_lf_and_ps_profile_drops_function(self) -> None:
        linux = render_chezmoiignore("linux")
        windows = render_chezmoiignore("windows")
        targets = {
            ".local/bin/pimin",
            ".local/bin/jpimin",
            ".local/bin/pimin.ps1",
            ".local/lib/pimin.py",
        }
        self.assertEqual([line for line in linux if line in targets], [".local/bin/pimin.ps1"])
        self.assertEqual(
            [line for line in windows if line in targets],
            [".local/bin/jpimin", ".local/bin/pimin"],
        )

        bash_launcher = (REPO_ROOT / "home/dot_local/bin/executable_pimin").read_bytes().decode("utf-8")
        self.assertTrue(bash_launcher.startswith("#!/usr/bin/env bash\n"))
        self.assertNotIn("\r", bash_launcher, "executable_pimin must not contain CR bytes")
        self.assertNotIn(
            "\r",
            (REPO_ROOT / "home/dot_local/lib/pimin.py").read_bytes().decode("utf-8"),
            "pimin.py must not contain CR bytes",
        )

        ps_profile = (
            REPO_ROOT / "home/Documents/PowerShell/Microsoft.PowerShell_profile.ps1"
        ).read_text(encoding="utf-8")
        self.assertIsNone(
            re.search(r"function\s+pimin\b", ps_profile),
            "Microsoft.PowerShell_profile.ps1 should no longer define function pimin",
        )

    @unittest.skipIf(IS_WINDOWS, "Bash pimin/jpimin launchers run on POSIX")
    def test_bash_pimin_and_jpimin_forward_fixed_flags_and_literal_args(self) -> None:
        source_bin = REPO_ROOT / "home/dot_local/bin"
        source_lib = REPO_ROOT / "home/dot_local/lib"
        uv_bin = resolve_uv()

        for command in ("jpi", "pi"):
            with self.subTest(command=command):
                with tempfile.TemporaryDirectory(prefix="pi-min-") as tmp:
                    root = Path(tmp)
                    write_executable(
                        root / command,
                        "#!/usr/bin/env bash\n"
                        'exec "$TEST_UV" run --no-project --offline -- python -c '
                        "'import json, os, sys; print(json.dumps({"
                        '"args": sys.argv[1:], "cwd": os.getcwd(), '
                        '"marker": os.environ.get("PI_TEST_MARKER")'
                        "})); raise SystemExit(int(os.environ.get(\"PI_TEST_EXIT\") or 0))' \"$@\"\n",
                    )
                    # Materialize the chezmoi-managed executable, relative symlink, and shared core in a path with spaces.
                    bin_dir = root / "installed bin"
                    lib_dir = root / "lib"
                    bin_dir.mkdir()
                    lib_dir.mkdir()
                    (lib_dir / "_win_exec.py").write_bytes((source_lib / "_win_exec.py").read_bytes())
                    (lib_dir / "pimin.py").write_bytes((source_lib / "pimin.py").read_bytes())
                    pimin_bin = bin_dir / "pimin"
                    pimin_bin.write_bytes((source_bin / "executable_pimin").read_bytes())
                    pimin_bin.chmod(0o755)
                    target = (source_bin / "symlink_jpimin").read_text(encoding="utf-8").strip()
                    self.assertEqual(target, "pimin")
                    (bin_dir / "jpimin").symlink_to(target)

                    launcher = bin_dir / f"{command}min"
                    env_base = {
                        **os.environ,
                        **uv_env_overrides(),
                        "HOME": str(root / "home"),
                        "PIMIN_UV": uv_bin,
                        "TEST_UV": uv_bin,
                        "PI_CODING_AGENT_DIR": "",
                        "PATH": f"{root}:{os.environ.get('PATH', '')}",
                        "PI_TEST_MARKER": "keep",
                    }

                    def run(args: list[str], exit_code: str = "0") -> subprocess.CompletedProcess[str]:
                        return subprocess.run(
                            [str(launcher), *args],
                            cwd=root,
                            capture_output=True,
                            text=True,
                            encoding="utf-8",
                            env={**env_base, "PI_TEST_EXIT": exit_code},
                            check=False,
                        )

                    fixed = (
                        [*MINIMAL_FLAGS, *CODEMODE_FLAGS, "--tools", "read,bash,edit,write,codemode"]
                        if command == "pi"
                        else [*MINIMAL_FLAGS, "--tools", "read,bash,edit,write"]
                    )
                    for args in ([], LITERAL_ARGS):
                        result = run(args)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(
                            json.loads(result.stdout),
                            {"args": [*fixed, *args], "cwd": str(root), "marker": "keep"},
                        )
                    self.assertEqual(run([], "23").returncode, 23)

    @unittest.skipUnless(IS_WINDOWS, "PowerShell pimin.ps1 test runs on Windows")
    def test_powershell_pimin_forwards_fixed_flags_literal_args_and_exit_status(self) -> None:
        ps_script = REPO_ROOT / "home/dot_local/bin/pimin.ps1"
        uv_exe = resolve_uv()
        with tempfile.TemporaryDirectory(prefix="pi-min-ps-") as tmp:
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            (bin_dir / "pi.ps1").write_text(
                "$payload = @{ args = @($args); marker = $env:PI_TEST_MARKER } | ConvertTo-Json -Compress\n"
                "Write-Output $payload\n"
                "$code = if ($env:PI_TEST_EXIT) { [int]$env:PI_TEST_EXIT } else { 0 }\n"
                "exit $code\n",
                encoding="utf-8",
            )

            def run_case(args: list[str], exit_code: str = "0") -> subprocess.CompletedProcess[str]:
                command = "\n".join(
                    [
                        "$ErrorActionPreference = 'Stop'",
                        f"$env:PIMIN_UV = {ps_single_quote(uv_exe)}",
                        f"$env:PATH = {ps_single_quote(str(bin_dir))}",
                        "$env:PI_TEST_MARKER = 'keep'",
                        f"$env:PI_TEST_EXIT = {ps_single_quote(exit_code)}",
                        f"$piminArgs = ConvertFrom-Json {ps_single_quote(json.dumps(args))}",
                        f"& {ps_single_quote(str(ps_script))} @piminArgs",
                        "exit $LASTEXITCODE",
                    ]
                )
                encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
                return subprocess.run(
                    ["pwsh.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    check=False,
                )

            fixed = [*MINIMAL_FLAGS, *CODEMODE_FLAGS, "--tools", "read,powershell,edit,write,codemode"]
            for args in ([], LITERAL_ARGS):
                result = run_case(args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(
                    json.loads(result.stdout),
                    {"args": [*fixed, *args], "marker": "keep"},
                )
            self.assertEqual(run_case([], "23").returncode, 23)


if __name__ == "__main__":
    unittest.main()
