"""Offline deterministic property-based tests for shared Python cores."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import random
import string
import sys
import unittest

LIB_DIR = Path(__file__).resolve().parents[1] / "home" / "dot_local" / "lib"


def load_lib(name: str):
    sys.dont_write_bytecode = True
    lib_str = str(LIB_DIR)
    if lib_str not in sys.path:
        sys.path.insert(0, lib_str)
    spec = importlib.util.spec_from_file_location(name, LIB_DIR / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


agentupdate = load_lib("agentupdate")
agy_statusline = load_lib("agy_statusline")
clip1 = load_lib("clip1")
herdr_helix = load_lib("herdr_helix")
pimin = load_lib("pimin")
winapp = load_lib("winapp")

ITERATIONS = 200


def _rand_text(rng: random.Random, alphabet: str, max_len: int = 80) -> str:
    return "".join(rng.choice(alphabet) for _ in range(rng.randint(0, max_len)))


def _rand_json_value(rng: random.Random, depth: int = 0) -> object:
    if depth >= 2:
        choices = [
            None,
            True,
            False,
            rng.randint(-1000, 1000),
            rng.choice([0.0, -1.5, 50.0, 100.5, float("nan"), float("inf"), float("-inf")]),
            _rand_text(rng, string.ascii_letters + "0123456789:-Z. ", 16),
        ]
        return rng.choice(choices)
    kind = rng.randint(0, 3)
    if kind == 0:
        return _rand_json_value(rng, 2)
    if kind == 1:
        return [_rand_json_value(rng, depth + 1) for _ in range(rng.randint(0, 4))]
    keys = [
        "model", "id", "display_name", "context_window", "used_percentage",
        "used_percent", "agent_state", "terminal_width", "quota", "rate_limits",
        "quotas", "gemini-5h", "gemini-7d", "claude-5h", "claude-7d",
        "remaining_fraction", "remaining_percentage", "remaining_percent",
        "used_fraction", "reset_in_seconds", "reset_time", "resets_at", "label",
    ]
    return {rng.choice(keys): _rand_json_value(rng, depth + 1) for _ in range(rng.randint(0, 5))}


class Clip1PropertyTests(unittest.TestCase):
    def test_flatten_invariants(self) -> None:
        rng = random.Random(20261220)
        alphabet = "abcXYZ0123 \t\r\n\\`/-_\"'é"
        for _ in range(ITERATIONS):
            raw = _rand_text(rng, alphabet, 120)
            for no_space in (False, True):
                out = clip1.flatten_text(raw, no_space=no_space)
                self.assertNotIn("\n", out)
                self.assertNotIn("\r", out)
                self.assertEqual(out, out.strip(" \t\r"))
                self.assertEqual(
                    clip1.flatten_text(out, no_space=no_space),
                    out,
                    f"flatten_text not idempotent for no_space={no_space}: {raw!r} -> {out!r}",
                )

    def test_whitespace_only_always_empty(self) -> None:
        rng = random.Random(20261221)
        for _ in range(ITERATIONS):
            raw = _rand_text(rng, " \t\r\n", 40)
            self.assertEqual(clip1.flatten_text(raw, no_space=False), "")
            self.assertEqual(clip1.flatten_text(raw, no_space=True), "")


class AgentUpdatePropertyTests(unittest.TestCase):
    def test_dedup_and_orchestration_invariants(self) -> None:
        rng = random.Random(20261222)
        for _ in range(ITERATIONS):
            subset = [rng.choice(agentupdate.DEFAULT_AGENTS) for _ in range(rng.randint(1, 8))]
            expected_order = tuple(dict.fromkeys(subset))
            cfg = agentupdate.parse_args(subset)
            self.assertEqual(cfg.targets, expected_order)
            self.assertTrue(cfg.explicit_mode)

            fail_fast = rng.choice((False, True))
            present = {agent: rng.choice((True, False)) for agent in agentupdate.DEFAULT_AGENTS}
            codes = {agent: rng.choice((0, 0, 1, 2, 127)) for agent in agentupdate.DEFAULT_AGENTS}
            executed: list[str] = []

            def resolve(agent: str) -> list[str] | None:
                return [f"/bin/{agent}"] if present[agent] else None

            def execute(argv: list[str]) -> int:
                name = Path(argv[0]).name
                executed.append(name)
                return codes[name]

            run_cfg = agentupdate.Config(
                targets=expected_order,
                explicit_mode=rng.choice((False, True)),
                include_extensions=rng.choice((False, True)),
                fail_fast=fail_fast,
                show_help=False,
            )
            results, rc = agentupdate.run_updates(
                run_cfg,
                resolve=resolve,
                execute=execute,
                on_header=lambda *_: None,
                on_error=lambda *_: None,
            )
            self.assertEqual([r.agent for r in results], list(expected_order))
            self.assertEqual(rc, 1 if any(r.failed for r in results) else 0)
            if not run_cfg.explicit_mode:
                for res in results:
                    if not present[res.agent] and res.status != "not run":
                        self.assertFalse(res.failed)
            if fail_fast:
                first_fail = next((i for i, r in enumerate(results) if r.failed), None)
                if first_fail is not None:
                    self.assertTrue(all(r.status == "not run" for r in results[first_fail + 1 :]))
                    for later in expected_order[first_fail + 1 :]:
                        self.assertNotIn(later, executed)


class PiminPropertyTests(unittest.TestCase):
    def test_literal_args_and_os_tools_invariants(self) -> None:
        rng = random.Random(20261223)
        alphabet = string.ascii_letters + "0123456789 -_'\"\\/*"
        for _ in range(ITERATIONS):
            user_args = [_rand_text(rng, alphabet, 20) for _ in range(rng.randint(0, 6))]
            invoked = rng.choice(("pimin", "jpimin"))
            is_windows = rng.choice((False, True))
            command, argv = pimin.build_command(invoked, user_args, is_windows=is_windows)
            self.assertEqual(argv[len(argv) - len(user_args) :], user_args)
            expected_shell = "powershell" if is_windows else "bash"
            tools_idx = argv.index("--tools")
            self.assertIn(expected_shell, argv[tools_idx + 1].split(","))
            if invoked == "jpimin":
                self.assertEqual(command, "jpi")
                self.assertNotIn("codemode", argv[tools_idx + 1].split(","))
            else:
                self.assertEqual(command, "pi")
                self.assertIn("codemode", argv[tools_idx + 1].split(","))


class StatusLinePropertyTests(unittest.TestCase):
    def test_total_and_formatting_invariants(self) -> None:
        rng = random.Random(20261224)
        for _ in range(ITERATIONS):
            payload = _rand_json_value(rng)
            line = agy_statusline.format_status_line(payload, now_ms=1_800_000_000_000.0, color=False)
            self.assertNotIn("\x1b", line)
            self.assertEqual(len(line.split(" | ")), 5)
            if isinstance(payload, dict):
                width = payload.get("terminal_width")
                if isinstance(width, (int, float)) and not isinstance(width, bool) and width < 80:
                    parts = line.split(" | ")
                    self.assertNotIn("(", parts[2])
                    self.assertNotIn("(", parts[3])


class WinappPropertyTests(unittest.TestCase):
    def test_registry_roundtrip_and_invalid_names(self) -> None:
        rng = random.Random(20261225)
        first_chars = string.ascii_lowercase
        rest_chars = string.ascii_lowercase + string.digits + "-"
        for _ in range(ITERATIONS):
            count = rng.randint(0, 8)
            used: set[str] = set()
            entries: list[tuple[str, str]] = []
            for _ in range(count):
                name = rng.choice(first_chars) + _rand_text(rng, rest_chars, 10)
                if name in used:
                    continue
                used.add(name)
                exe = "C:\\Apps\\" + _rand_text(rng, string.ascii_letters + "0123456789 _-.", 15) + ".exe"
                entries.append((name, exe))
            raw = winapp.serialize_registry(entries)
            self.assertEqual(winapp.parse_registry(raw), entries)

        for bad_name in ("", "1abc", "Abc", "-abc", "a_b", "a b", "a/b"):
            with self.assertRaises(ValueError, msg=bad_name):
                winapp.validate_app_name(bad_name)


class HerdrHelixPropertyTests(unittest.TestCase):
    def test_open_command_and_extension_invariants(self) -> None:
        rng = random.Random(20261226)
        for _ in range(ITERATIONS):
            raw = _rand_text(rng, string.ascii_letters + '0123456789/\\"\'-_ ', 40)
            cmd = herdr_helix.format_open_command(raw)
            self.assertTrue(cmd.startswith(':open "'))
            self.assertTrue(cmd.endswith('"'))
            inner = cmd[len(':open "') : -1]
            self.assertEqual(
                inner.replace(r"\"", '"').replace(r"\\", "\\"),
                raw,
            )

        for bad_ext in ("", "-md", "_md", "../md", "a/b", "a b", "md.txt"):
            with self.assertRaises(herdr_helix.CliError, msg=bad_ext):
                herdr_helix.parse_args(["-", bad_ext])


if __name__ == "__main__":
    unittest.main()
