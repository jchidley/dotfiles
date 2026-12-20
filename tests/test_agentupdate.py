"""Unit tests for home/dot_local/lib/agentupdate.py."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

MODULE_PATH = Path(__file__).resolve().parents[1] / "home" / "dot_local" / "lib" / "agentupdate.py"


def load_module():
    spec = importlib.util.spec_from_file_location("agentupdate", MODULE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.dont_write_bytecode = True
    lib_dir = str(MODULE_PATH.parent)
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


agentupdate = load_module()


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


if __name__ == "__main__":
    unittest.main()
