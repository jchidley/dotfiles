"""Unit tests for home/dot_local/lib/agentupdate.py."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _helpers import (  # noqa: E402
    IS_LINUX,
    IS_WINDOWS,
    REPO_ROOT,
    load_lib,
    ps_single_quote,
    render_chezmoiignore,
    resolve_uv,
    run_pwsh,
    uv_env_overrides,
    write_executable,
)

agentupdate = load_lib("agentupdate")
BASH_SCRIPT = REPO_ROOT / "home" / "dot_local" / "bin" / "executable_agentupdate"
PS_SCRIPT = REPO_ROOT / "home" / "dot_local" / "bin" / "agentupdate.ps1"
PYTHON_CORE = REPO_ROOT / "home" / "dot_local" / "lib" / "agentupdate.py"
WIN_EXEC_LIB = REPO_ROOT / "home" / "dot_local" / "lib" / "_win_exec.py"
AGENTS = ("pi", "agy", "codex", "claude")


class ParseArgsTests(unittest.TestCase):
    def test_defaults(self) -> None:
        config = agentupdate.parse_args([])
        self.assertEqual(config.targets, ("pi", "agy", "codex", "claude"))
        self.assertFalse(config.explicit_mode)
        self.assertTrue(config.include_extensions)
        self.assertFalse(config.fail_fast)
        self.assertFalse(config.show_help)

    def test_flags_and_powershell_aliases(self) -> None:
        for flag in ("--no-extensions", "-NoExtensions", "-noextensions"):
            config = agentupdate.parse_args([flag])
            self.assertFalse(config.include_extensions, flag)
        for flag in ("--fail-fast", "-FailFast", "-failfast"):
            config = agentupdate.parse_args([flag])
            self.assertTrue(config.fail_fast, flag)
        for flag in ("-h", "--help", "-Help", "-help"):
            config = agentupdate.parse_args([flag])
            self.assertTrue(config.show_help, flag)

    def test_explicit_subset_deduplicated_preserving_order(self) -> None:
        config = agentupdate.parse_args(["claude", "pi", "claude", "agy"])
        self.assertTrue(config.explicit_mode)
        self.assertEqual(config.targets, ("claude", "pi", "agy"))

    def test_double_dash_stops_option_parsing(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown agent: --no-extensions"):
            agentupdate.parse_args(["--", "--no-extensions"])

    def test_unknown_option_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown option: --nope"):
            agentupdate.parse_args(["--nope"])

    def test_unknown_agent_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown agent: unknown"):
            agentupdate.parse_args(["pi", "unknown"])


class CommandArgsTests(unittest.TestCase):
    def test_pi_uses_all_only_when_extensions_enabled(self) -> None:
        self.assertEqual(agentupdate.command_args("pi", include_extensions=True), ("update", "--all"))
        self.assertEqual(agentupdate.command_args("pi", include_extensions=False), ("update",))

    def test_other_agents_always_use_plain_update(self) -> None:
        for agent in ("agy", "codex", "claude"):
            self.assertEqual(agentupdate.command_args(agent, include_extensions=True), ("update",))
            self.assertEqual(agentupdate.command_args(agent, include_extensions=False), ("update",))


class RunUpdatesTests(unittest.TestCase):
    def _run(
        self,
        argv: list[str],
        *,
        available: dict[str, list[str]] | None = None,
        exit_codes: dict[str, int] | None = None,
    ) -> tuple[list[agentupdate.AgentResult], int, list[list[str]], list[tuple[str, bool]], list[str]]:
        commands = available if available is not None else {
            agent: [f"/bin/{agent}"] for agent in agentupdate.DEFAULT_AGENTS
        }
        codes = exit_codes or {}
        executed: list[list[str]] = []
        headers: list[tuple[str, bool]] = []
        errors: list[str] = []

        def resolve(agent: str) -> list[str] | None:
            return commands.get(agent)

        def execute(argv_cmd: list[str]) -> int:
            executed.append(list(argv_cmd))
            name = Path(argv_cmd[0]).name
            return codes.get(name, 0)

        results, rc = agentupdate.run_updates(
            agentupdate.parse_args(argv),
            resolve=resolve,
            execute=execute,
            on_header=lambda header, blank: headers.append((header, blank)),
            on_error=errors.append,
        )
        return results, rc, executed, headers, errors

    def test_default_order_and_summary(self) -> None:
        results, rc, executed, headers, errors = self._run([])
        self.assertEqual(rc, 0)
        self.assertEqual(errors, [])
        self.assertEqual(
            executed,
            [
                ["/bin/pi", "update", "--all"],
                ["/bin/agy", "update"],
                ["/bin/codex", "update"],
                ["/bin/claude", "update"],
            ],
        )
        self.assertEqual(
            headers,
            [
                ("==> pi update --all", False),
                ("==> agy update", True),
                ("==> codex update", True),
                ("==> claude update", True),
            ],
        )
        self.assertEqual(
            agentupdate.format_summary(results),
            "Summary:\n  pi      ok\n  agy     ok\n  codex   ok\n  claude  ok",
        )

    def test_no_extensions(self) -> None:
        _, rc, executed, headers, _ = self._run(["--no-extensions"])
        self.assertEqual(rc, 0)
        self.assertEqual(executed[0], ["/bin/pi", "update"])
        self.assertEqual(headers[0], ("==> pi update", False))

    def test_continue_on_failure_default(self) -> None:
        results, rc, executed, _, _ = self._run([], exit_codes={"agy": 2})
        self.assertEqual(rc, 1)
        self.assertEqual(len(executed), 4)
        self.assertEqual(
            agentupdate.format_summary(results),
            "Summary:\n  pi      ok\n  agy     failed (exit 2)\n  codex   ok\n  claude  ok",
        )

    def test_fail_fast(self) -> None:
        results, rc, executed, _, _ = self._run(["--fail-fast"], exit_codes={"agy": 2})
        self.assertEqual(rc, 1)
        self.assertEqual(executed, [["/bin/pi", "update", "--all"], ["/bin/agy", "update"]])
        self.assertEqual(
            agentupdate.format_summary(results),
            "Summary:\n  pi      ok\n  agy     failed (exit 2)\n  codex   not run\n  claude  not run",
        )

    def test_missing_cli_skipped_in_default_mode(self) -> None:
        available = {agent: [f"/bin/{agent}"] for agent in ("pi", "agy", "claude")}
        results, rc, executed, _, errors = self._run([], available=available)
        self.assertEqual(rc, 0)
        self.assertEqual(len(executed), 3)
        self.assertEqual(errors, ["agentupdate: codex not found on PATH (skipping)"])
        self.assertIn("  codex   skipped (not found)", agentupdate.format_summary(results))

    def test_explicit_missing_cli_fails(self) -> None:
        available = {agent: [f"/bin/{agent}"] for agent in ("pi", "agy", "claude")}
        results, rc, executed, _, errors = self._run(["codex", "pi"], available=available)
        self.assertEqual(rc, 1)
        self.assertEqual(errors, ["agentupdate: codex not found on PATH"])
        self.assertEqual(executed, [["/bin/pi", "update", "--all"]])
        self.assertEqual(
            agentupdate.format_summary(results),
            "Summary:\n  codex   missing (not found)\n  pi      ok",
        )

    def test_explicit_missing_cli_fail_fast(self) -> None:
        available = {agent: [f"/bin/{agent}"] for agent in ("pi", "agy", "claude")}
        results, rc, executed, _, _ = self._run(["--fail-fast", "codex", "pi"], available=available)
        self.assertEqual(rc, 1)
        self.assertEqual(executed, [])
        self.assertEqual(
            agentupdate.format_summary(results),
            "Summary:\n  codex   missing (not found)\n  pi      not run",
        )


class ResolveCommandTests(unittest.TestCase):
    def test_windows_extension_priority_and_pwsh_wrapping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "first"
            second = Path(tmp) / "second"
            first.mkdir()
            second.mkdir()

            # .exe beats .ps1 in the same directory.
            exe = first / "agy.exe"
            exe.write_text("", encoding="utf-8")
            (first / "agy.ps1").write_text("", encoding="utf-8")

            # .ps1 beats .cmd and wraps with pwsh.
            ps1 = first / "pi.ps1"
            ps1.write_text("", encoding="utf-8")
            (first / "pi.cmd").write_text("", encoding="utf-8")

            # .cmd fallback when neither .exe nor .ps1 exists.
            cmd = first / "codex.cmd"
            cmd.write_text("", encoding="utf-8")

            # Earlier directory wins over later directory.
            later_exe = second / "pi.exe"
            later_exe.write_text("", encoding="utf-8")

            search_path = os.pathsep.join([str(first), str(second)])
            self.assertEqual(
                agentupdate.resolve_command("agy", is_windows=True, path=search_path, pwsh="pwsh-custom"),
                [str(exe)],
            )
            self.assertEqual(
                agentupdate.resolve_command("pi", is_windows=True, path=search_path, pwsh="pwsh-custom"),
                ["pwsh-custom", "-NoLogo", "-NoProfile", "-File", str(ps1)],
            )
            self.assertEqual(
                agentupdate.resolve_command("codex", is_windows=True, path=search_path, pwsh="pwsh-custom"),
                [str(cmd)],
            )
            self.assertIsNone(
                agentupdate.resolve_command("claude", is_windows=True, path=search_path, pwsh="pwsh-custom")
            )

    @unittest.skipIf(os.name == "nt", "shutil.which uses PATHEXT on Windows")
    def test_posix_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tool = Path(tmp) / "pi"
            tool.write_text("#!/bin/sh\n", encoding="utf-8")
            tool.chmod(0o755)
            self.assertEqual(
                agentupdate.resolve_command("pi", is_windows=False, path=tmp),
                [str(tool)],
            )
            self.assertIsNone(agentupdate.resolve_command("agy", is_windows=False, path=tmp))


class AgentUpdateLauncherTests(unittest.TestCase):
    def _read_calls(self, log_file: Path) -> list[str]:
        raw = log_file.read_text(encoding="utf-8").strip()
        return raw.splitlines() if raw else []

    def _create_bash_fixture(
        self,
        *,
        agents: tuple[str, ...] = AGENTS,
        exit_codes: dict[str, int] | None = None,
    ) -> tuple[tempfile.TemporaryDirectory[str], Path, Path]:
        tmpdir = tempfile.TemporaryDirectory(prefix="agentupdate-sh-")
        root = Path(tmpdir.name)
        bin_dir = root / "bin"
        log_file = root / "calls.log"
        bin_dir.mkdir()
        log_file.write_text("", encoding="utf-8")
        codes = exit_codes or {}
        for agent in agents:
            code = codes.get(agent, 0)
            write_executable(
                bin_dir / agent,
                f"#!/usr/bin/env bash\n"
                f"set -euo pipefail\n"
                f"printf '%s %s\\n' '{agent}' \"$*\" >> \"$AGENTUPDATE_LOG\"\n"
                f"printf '%s stub output\\n' '{agent}'\n"
                f"exit {code}\n",
            )
        return tmpdir, bin_dir, log_file

    def _run_bash(
        self,
        root: Path,
        bin_dir: Path,
        log_file: Path,
        args: list[str],
    ) -> subprocess.CompletedProcess[str]:
        env = {
            **uv_env_overrides(),
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "HOME": os.environ.get("HOME", str(root)),
            "AGENTUPDATE_UV": resolve_uv(),
            "AGENTUPDATE_LOG": str(log_file),
        }
        return subprocess.run(
            ["/bin/bash", str(BASH_SCRIPT), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )

    def _create_pwsh_fixture(
        self,
        *,
        agents: tuple[str, ...] = AGENTS,
        exit_codes: dict[str, int] | None = None,
    ) -> tuple[tempfile.TemporaryDirectory[str], Path, Path]:
        tmpdir = tempfile.TemporaryDirectory(prefix="agentupdate-ps-")
        root = Path(tmpdir.name)
        bin_dir = root / "bin"
        log_file = root / "calls.log"
        bin_dir.mkdir()
        log_file.write_text("", encoding="utf-8")
        codes = exit_codes or {}
        for agent in agents:
            code = codes.get(agent, 0)
            stub = (
                f'Add-Content -LiteralPath $env:AGENTUPDATE_LOG -Value ("{agent} " + ($args -join \' \'))\n'
                f'Write-Output "{agent} stub output"\n'
                f"exit {code}\n"
            )
            (bin_dir / f"{agent}.ps1").write_text(stub, encoding="utf-8")
        return tmpdir, bin_dir, log_file

    def _run_pwsh_launcher(
        self,
        _root: Path,
        bin_dir: Path,
        log_file: Path,
        args: list[str],
    ) -> subprocess.CompletedProcess[str]:
        arg_literals = " ".join(ps_single_quote(a) for a in args)
        command = "\n".join(
            [
                "$ErrorActionPreference = 'Stop'",
                f"$env:AGENTUPDATE_UV = {ps_single_quote(resolve_uv())}",
                f"$env:PATH = {ps_single_quote(str(bin_dir))}",
                f"$env:AGENTUPDATE_LOG = {ps_single_quote(str(log_file))}",
                f"& {ps_single_quote(str(PS_SCRIPT))} {arg_literals}".strip(),
                "exit $LASTEXITCODE",
            ]
        )
        return run_pwsh(["-Command", command])

    def _assert_matches_matrix(self, create_fixture, run_fn) -> None:
        cases = [
            ("help", ["--help"], AGENTS, None),
            ("default order", [], AGENTS, None),
            ("no-extensions flag", ["--no-extensions"], AGENTS, None),
            ("continue on failure default", [], AGENTS, {"agy": 2}),
            ("fail-fast", ["--fail-fast"], AGENTS, {"agy": 2}),
            ("missing CLI skipped in default mode", [], ("pi", "agy", "claude"), None),
            ("explicit subset deduplicated", ["pi", "claude", "pi"], AGENTS, None),
            ("explicit missing CLI fails", ["codex", "pi"], ("pi", "agy", "claude"), None),
            ("explicit missing CLI fail-fast", ["--fail-fast", "codex", "pi"], ("pi", "agy", "claude"), None),
            ("unknown option rejected", ["--nope"], AGENTS, None),
            ("unknown agent rejected", ["pi", "unknown"], AGENTS, None),
        ]
        results = {}
        for name, args, agents, exit_codes in cases:
            tmpdir, bin_dir, log_file = create_fixture(agents=agents, exit_codes=exit_codes)
            try:
                res = run_fn(Path(tmpdir.name), bin_dir, log_file, args)
                results[name] = (res, self._read_calls(log_file))
            finally:
                tmpdir.cleanup()

        res, calls = results["help"]
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertRegex(res.stdout, r"Usage: agentupdate \[OPTIONS\] \[AGENT\.\.\.\]")
        self.assertIn("--no-extensions", res.stdout)
        self.assertIn("--fail-fast", res.stdout)
        self.assertEqual(calls, [])

        res, calls = results["default order"]
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(calls, ["pi update --all", "agy update", "codex update", "claude update"])
        for header in ("==> pi update --all", "==> agy update", "==> codex update", "==> claude update"):
            self.assertIn(header, res.stdout)
        self.assertRegex(
            res.stdout,
            r"Summary:\r?\n  pi      ok\r?\n  agy     ok\r?\n  codex   ok\r?\n  claude  ok",
        )

        res, calls = results["no-extensions flag"]
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(calls, ["pi update", "agy update", "codex update", "claude update"])
        self.assertRegex(res.stdout, r"==> pi update\r?\n")

        res, calls = results["continue on failure default"]
        self.assertEqual(res.returncode, 1)
        self.assertEqual(calls, ["pi update --all", "agy update", "codex update", "claude update"])
        self.assertRegex(
            res.stdout,
            r"Summary:\r?\n  pi      ok\r?\n  agy     failed \(exit 2\)\r?\n  codex   ok\r?\n  claude  ok",
        )

        res, calls = results["fail-fast"]
        self.assertEqual(res.returncode, 1)
        self.assertEqual(calls, ["pi update --all", "agy update"])
        self.assertRegex(
            res.stdout,
            r"Summary:\r?\n  pi      ok\r?\n  agy     failed \(exit 2\)\r?\n  codex   not run\r?\n  claude  not run",
        )

        res, calls = results["missing CLI skipped in default mode"]
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(calls, ["pi update --all", "agy update", "claude update"])
        self.assertIn("agentupdate: codex not found on PATH (skipping)", res.stderr)
        self.assertIn("  codex   skipped (not found)", res.stdout)

        res, calls = results["explicit subset deduplicated"]
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(calls, ["pi update --all", "claude update"])
        self.assertRegex(res.stdout, r"Summary:\r?\n  pi      ok\r?\n  claude  ok")

        res, calls = results["explicit missing CLI fails"]
        self.assertEqual(res.returncode, 1)
        self.assertIn("agentupdate: codex not found on PATH", res.stderr)
        self.assertEqual(calls, ["pi update --all"])
        self.assertRegex(res.stdout, r"Summary:\r?\n  codex   missing \(not found\)\r?\n  pi      ok")

        res, calls = results["explicit missing CLI fail-fast"]
        self.assertEqual(res.returncode, 1)
        self.assertEqual(calls, [])
        self.assertRegex(res.stdout, r"Summary:\r?\n  codex   missing \(not found\)\r?\n  pi      not run")

        res, calls = results["unknown option rejected"]
        self.assertEqual(res.returncode, 1)
        self.assertIn("unknown option: --nope", res.stderr)
        self.assertEqual(calls, [])

        res, calls = results["unknown agent rejected"]
        self.assertEqual(res.returncode, 1)
        self.assertIn("unknown agent: unknown", res.stderr)
        self.assertEqual(calls, [])

    def test_chezmoiignore_gates_launchers_and_deploys_shared_core(self) -> None:
        linux = render_chezmoiignore("linux")
        windows = render_chezmoiignore("windows")
        targets = {
            ".local/bin/agentupdate",
            ".local/bin/agentupdate.ps1",
            ".local/lib",
            ".local/lib/_win_exec.py",
            ".local/lib/agentupdate.py",
            ".local/lib/credential-agent.sh",
            ".local/lib/credential-login.sh",
        }
        self.assertEqual([line for line in linux if line in targets], [".local/bin/agentupdate.ps1"])
        self.assertEqual(
            [line for line in windows if line in targets],
            [
                ".local/lib/credential-agent.sh",
                ".local/lib/credential-login.sh",
                ".local/bin/agentupdate",
            ],
        )

    def test_bash_launcher_and_python_cores_use_lf(self) -> None:
        raw_bash = BASH_SCRIPT.read_bytes().decode("utf-8")
        self.assertTrue(raw_bash.startswith("#!/usr/bin/env bash\n"))
        self.assertNotIn("\r", raw_bash, "executable_agentupdate must not contain CR bytes")
        self.assertNotIn("\r", PYTHON_CORE.read_bytes().decode("utf-8"), "agentupdate.py must not contain CR bytes")
        self.assertNotIn("\r", WIN_EXEC_LIB.read_bytes().decode("utf-8"), "_win_exec.py must not contain CR bytes")

    @unittest.skipUnless(IS_LINUX, "Bash launcher contract runs on Linux")
    def test_bash_launcher_satisfies_cli_contract(self) -> None:
        self._assert_matches_matrix(self._create_bash_fixture, self._run_bash)

    @unittest.skipUnless(IS_WINDOWS, "PowerShell 7 launcher contract runs on Windows")
    def test_powershell_launcher_parses_and_satisfies_cli_contract(self) -> None:
        ps_check = run_pwsh(["-Command", "$PSVersionTable.PSVersion.Major"])
        if ps_check.returncode != 0:
            self.skipTest("pwsh.exe unavailable")
        parse_result = run_pwsh(
            [
                "-Command",
                f"$tokens = $null; $errors = $null\n"
                f"$null = [System.Management.Automation.Language.Parser]::ParseFile({ps_single_quote(str(PS_SCRIPT))}, [ref]$tokens, [ref]$errors)\n"
                f'if ($errors.Count -gt 0) {{ throw "Parse error: $($errors[0].Message)" }}\n'
                f"Write-Output 'PARSE_OK'",
            ]
        )
        self.assertEqual(parse_result.returncode, 0, parse_result.stderr)
        self.assertEqual(parse_result.stdout.strip(), "PARSE_OK")
        self._assert_matches_matrix(self._create_pwsh_fixture, self._run_pwsh_launcher)

        tmpdir, bin_dir, log_file = self._create_pwsh_fixture()
        try:
            result = self._run_pwsh_launcher(Path(tmpdir.name), bin_dir, log_file, ["-NoExtensions", "pi"])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self._read_calls(log_file), ["pi update"])
        finally:
            tmpdir.cleanup()


if __name__ == "__main__":
    unittest.main()
