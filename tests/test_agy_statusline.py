"""Unit tests for home/dot_local/lib/agy_statusline.py."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _helpers import ChezmoiFixture, REPO_ROOT, load_lib, resolve_uv  # noqa: E402

sl = load_lib("agy_statusline")
SCRIPT_PATH = REPO_ROOT / "home" / "dot_local" / "lib" / "agy_statusline.py"
RELATIVE_SETTINGS = Path(".gemini/antigravity-cli/settings.json")
RELATIVE_SCRIPT = Path(".local/lib/agy_statusline.py")
EXPECTED_COMMANDS = {
    "linux": '"$HOME/.local/bin/uv" run --no-project --offline -- python "$HOME/.local/lib/agy_statusline.py"',
    "windows": r"%USERPROFILE%\.local\bin\uv.exe run --no-project --offline -- python %USERPROFILE%\.local\lib\agy_statusline.py",
}
EXPECTED_DEFAULTS = {
    "agentViewOnStart": True,
    "allowNonWorkspaceAccess": True,
    "artifactReviewPolicy": "agent-decides",
    "model": "Orchestrator (Neon)",
    "orchestrator": {
        "planner": "Gemini Neon (High)",
        "executor": "Gemini Helium (XHigh)",
    },
    "sharedServer": "auto-start",
    "toolPermission": "always-proceed",
    "verbosity": "low",
}


class FormatStatusLineTests(unittest.TestCase):
    def test_gemini_buckets_and_reset_countdowns(self) -> None:
        line = sl.format_status_line(
            {
                "model": {"id": "gemini-4-neon", "display_name": "Gemini 4 Neon (High)"},
                "context_window": {"used_percentage": 18.4},
                "agent_state": "thinking",
                "quota": {
                    "gemini-5h": {"remaining_fraction": 0.82, "reset_in_seconds": 5400},
                    "gemini-7d": {"remaining_fraction": 0.64, "reset_in_seconds": 176400},
                },
            },
            color=False,
        )
        self.assertEqual(
            line,
            "Gemini 4 Neon (High) | thinking\nctx 18% | 5h 82% (1h30m) | 7d 64% (2d1h, 7%/d vs 31%/d)",
        )

    def test_model_family_selection(self) -> None:
        line = sl.format_status_line(
            {
                "model": {"id": "claude-sonnet-4-6", "display_name": "Claude Sonnet 4.6"},
                "context_window": {"used_percentage": 42},
                "agent_state": "running",
                "quota": {
                    "gemini-5h": {"remaining_fraction": 0.99, "reset_in_seconds": 3600},
                    "gemini-7d": {"remaining_fraction": 0.99, "reset_in_seconds": 86400},
                    "claude-5h": {"remaining_fraction": 0.5, "reset_in_seconds": 1800},
                    "claude-7d": {"remaining_fraction": 0.25, "reset_in_seconds": 259200},
                },
            },
            color=False,
        )
        self.assertEqual(
            line,
            "Claude Sonnet 4.6 | running\nctx 42% | 5h 50% (30m) | 7d 25% (3d0h, 19%/d vs 8%/d)",
        )

    def test_rate_limits_schema(self) -> None:
        now_ms = datetime(2026, 12, 9, 10, 0, 0, tzinfo=timezone.utc).timestamp() * 1000.0
        line = sl.format_status_line(
            {
                "model": {"display_name": "Gemini 4 Flash"},
                "context_window": {"used_percent": 5},
                "rate_limits": {
                    "five_hour": {"used_percentage": 20, "resets_at": int(now_ms // 1000) + 4500},
                    "seven_day": {
                        "used_percentage": 70,
                        "resets_at": datetime.fromtimestamp((now_ms + 90000 * 1000) / 1000.0, tz=timezone.utc)
                        .isoformat()
                        .replace("+00:00", "Z"),
                    },
                },
            },
            now_ms=now_ms,
            color=False,
        )
        self.assertEqual(
            line,
            "Gemini 4 Flash | idle\nctx 5% | 5h 80% (1h15m) | 7d 30% (1d1h, 12%/d vs 29%/d)",
        )

    def test_ansi_colors_and_narrow_width(self) -> None:
        colored = sl.format_status_line(
            {
                "model": {"display_name": "Gemini"},
                "context_window": {"used_percentage": 92},
                "quota": {
                    "gemini-5h": {"remaining_fraction": 0.25, "reset_in_seconds": 600},
                    "gemini-7d": {"remaining_fraction": 0.08, "reset_in_seconds": 7200},
                },
            },
            color=True,
        )
        self.assertIn("\x1b[31m92%\x1b[0m", colored)
        self.assertIn("\x1b[33m25%\x1b[0m", colored)
        self.assertIn("\x1b[31m8%\x1b[0m", colored)

        narrow = sl.format_status_line(
            {
                "model": {"display_name": "Gemini"},
                "terminal_width": 60,
                "context_window": {"used_percentage": 92},
                "quota": {
                    "gemini-5h": {"remaining_fraction": 0.25, "reset_in_seconds": 600},
                    "gemini-7d": {"remaining_fraction": 0.08, "reset_in_seconds": 7200},
                },
            },
            color=False,
        )
        self.assertEqual(narrow, "Gemini | idle\nctx 92% | 5h 25% | 7d 8%")

    def test_weekly_pace_and_boundaries(self) -> None:
        line = sl.format_status_line(
            {
                "model": {"display_name": "Orchestrator (Neon)"},
                "context_window": {"used_percentage": 34},
                "agent_state": "idle",
                "quota": {
                    "gemini-5h": {"remaining_fraction": 0.49, "reset_in_seconds": 10740},
                    "gemini-7d": {"remaining_fraction": 0.7781, "reset_in_seconds": 6 * 86400 + 4 * 3600},
                },
            },
            color=False,
        )
        self.assertEqual(
            line,
            "Orchestrator (Neon) | idle\nctx 34% | 5h 49% (2h59m) | 7d 78% (6d4h, 27%/d vs 13%/d)",
        )

        early = sl.format_status_line(
            {
                "model": {"display_name": "Gemini"},
                "quota": {"gemini-7d": {"remaining_fraction": 0.99, "reset_in_seconds": 7 * 86400 - 3600}},
            },
            color=False,
        )
        self.assertEqual(early, "Gemini | idle\nctx -- | 5h -- | 7d 99% (6d23h)")

        near_reset = sl.format_status_line(
            {
                "model": {"display_name": "Gemini"},
                "quota": {"gemini-7d": {"remaining_fraction": 0.1, "reset_in_seconds": 3 * 3600}},
            },
            color=False,
        )
        self.assertEqual(near_reset, "Gemini | idle\nctx -- | 5h -- | 7d 10% (3h0m)")

    def test_booleans_are_not_treated_as_numbers(self) -> None:
        line = sl.format_status_line(
            {
                "context_window": {"used_percentage": True},
                "quota": {"gemini-5h": {"remaining_fraction": True, "reset_in_seconds": False}},
            },
            color=False,
        )
        self.assertEqual(line, "unknown | idle\nctx -- | 5h -- | 7d --")

    def test_workspace_directory_precedence_and_fallback(self) -> None:
        line = sl.format_status_line(
            {
                "model": {"display_name": "Orchestrator (Neon)"},
                "agent_state": "working",
                "workspace": {"current_dir": "/home/jack/git/energy-hub"},
                "cwd": "/tmp/other",
            },
            color=False,
            home="/home/jack",
        )
        self.assertEqual(line, "~/git/energy-hub | Orchestrator (Neon) | working\nctx -- | 5h -- | 7d --")

        for bad_workspace in (
            None,
            "not-a-dict",
            {},
            {"current_dir": None},
            {"current_dir": ""},
            {"current_dir": "   \r\n  "},
            {"current_dir": 123},
            {"current_dir": True},
        ):
            with self.subTest(workspace=bad_workspace):
                payload = {"model": {"display_name": "Gemini"}, "cwd": "/home/jack/git/fallback"}
                if bad_workspace is not None:
                    payload["workspace"] = bad_workspace
                out = sl.format_status_line(payload, color=False, home="/home/jack")
                self.assertEqual(out, "~/git/fallback | Gemini | idle\nctx -- | 5h -- | 7d --")

    def test_format_directory_posix_and_windows_cases(self) -> None:
        cases = [
            ("/home/jack/git/energy-hub", "/home/jack", "~/git/energy-hub"),
            ("/home/jack/git/energy-hub/", "/home/jack", "~/git/energy-hub"),
            ("/home/jack", "/home/jack", "~"),
            ("/home/jack/", "/home/jack", "~"),
            ("/tmp/work", "/home/jack", "/tmp/work"),
            ("/", "/home/jack", "/"),
            ("/home/jackson/git/repo", "/home/jack", "/home/jackson/git/repo"),
            ("/Home/Jack/git", "/home/jack", "/Home/Jack/git"),
            ("/etc", "/", "/etc"),
            (r"C:\Users\jack\git\energy-hub", r"C:\Users\jack", r"~\git\energy-hub"),
            (r"C:\Users\jack", r"C:\Users\jack", "~"),
            ("C:\\Users\\jack\\", r"C:\Users\jack", "~"),
            (r"c:\users\jack\git\Energy-Hub", r"C:\Users\Jack", r"~\git\Energy-Hub"),
            ("C:/Users/jack/git/energy-hub", r"C:\Users\jack", "~/git/energy-hub"),
            (r"C:\Users\jackson\git\repo", r"C:\Users\jack", r"C:\Users\jackson\git\repo"),
            (r"D:\work\repo", r"C:\Users\jack", r"D:\work\repo"),
            ("C:\\", r"C:\Users\jack", "C:\\"),
            (r"C:\Windows", "C:\\", r"C:\Windows"),
            (
                r"\\wsl.localhost\Ubuntu\home\jack\git",
                r"\\wsl.localhost\Ubuntu\home\jack",
                r"~\git",
            ),
            (r"\\server\share\dir", r"\\server", r"\\server\share\dir"),
        ]
        for raw, home, expected in cases:
            with self.subTest(raw=raw, home=home):
                self.assertEqual(sl.format_directory(raw, home=home), expected)

    def test_narrow_width_keeps_directory_and_sanitizes_newlines(self) -> None:
        narrow = sl.format_status_line(
            {
                "model": {"display_name": "Gemini"},
                "agent_state": "working",
                "terminal_width": 60,
                "workspace": {"current_dir": "/home/jack/git/\nenergy-hub\r"},
                "context_window": {"used_percentage": 40},
                "quota": {
                    "gemini-5h": {"remaining_fraction": 0.5, "reset_in_seconds": 600},
                    "gemini-7d": {"remaining_fraction": 0.5, "reset_in_seconds": 86400},
                },
            },
            color=False,
            home="/home/jack",
        )
        self.assertEqual(narrow, "~/git/energy-hub | Gemini | working\nctx 40% | 5h 50% | 7d 50%")
        self.assertEqual(len(narrow.split("\n")), 2)


class AgyStatusLineConfigAndCliTests(unittest.TestCase):
    def _write_settings(self, fixture: ChezmoiFixture, contents: str) -> Path:
        target = fixture.home / RELATIVE_SETTINGS
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8", newline="") as handle:
            handle.write(contents)
        return target

    def _read_raw(self, target: Path) -> str:
        with target.open("r", encoding="utf-8", newline="") as handle:
            return handle.read()

    def test_windows_statusline_command_avoids_embedded_double_quotes(self) -> None:
        self.assertNotIn('"', EXPECTED_COMMANDS["windows"])

    def test_agy_statusline_uses_lf_line_endings(self) -> None:
        self.assertNotIn("\r", SCRIPT_PATH.read_bytes().decode("utf-8"))

    def test_chezmoi_creates_merges_preserves_and_deploys_per_os(self) -> None:
        for os_name in ("linux", "windows"):
            with self.subTest(os=os_name):
                # Fresh home + idempotence
                with ChezmoiFixture(os_name, prefix="agy-statusline-") as fixture:
                    settings = fixture.home / RELATIVE_SETTINGS
                    fixture.chezmoi(["apply", "--parent-dirs", settings])
                    self.assertEqual(
                        json.loads(self._read_raw(settings)),
                        {
                            **EXPECTED_DEFAULTS,
                            "statusLine": {
                                "type": "command",
                                "command": EXPECTED_COMMANDS[os_name],
                                "enabled": True,
                            },
                        },
                    )
                    rendered = self._read_raw(settings)
                    self.assertTrue(rendered.endswith("\n"))
                    self.assertFalse(rendered.endswith("\n\n"))
                    fixture.chezmoi(["apply", "--parent-dirs", settings])
                    self.assertEqual(self._read_raw(settings), rendered)

                # Merge preserving unrelated keys and options
                with ChezmoiFixture(os_name, prefix="agy-statusline-") as fixture:
                    settings = self._write_settings(
                        fixture,
                        json.dumps(
                            {
                                "theme": "dark",
                                "mcpServers": {"local": {"command": "echo"}},
                                "permissions": {"allow": ["read"]},
                                "trustedWorkspaces": ["/tmp/example"],
                                "voice": {"voice": "Tari", "playbackSpeed": 1.5},
                                "agentViewOnStart": False,
                                "allowNonWorkspaceAccess": False,
                                "artifactReviewPolicy": "asks-for-review",
                                "model": "Gemini Carbon (High)",
                                "orchestrator": {
                                    "planner": "Gemini Carbon (High)",
                                    "executor": "Gemini Hydrogen (High)",
                                    "customNote": "keep",
                                },
                                "sharedServer": "off",
                                "toolPermission": "request-review",
                                "verbosity": "high",
                                "statusLine": {
                                    "type": "command",
                                    "command": "node old.mjs",
                                    "enabled": False,
                                    "padding": 1,
                                    "stack_with_default": True,
                                },
                            },
                            indent=2,
                        ),
                    )
                    fixture.chezmoi(["apply", "--parent-dirs", settings])
                    self.assertEqual(
                        json.loads(self._read_raw(settings)),
                        {
                            "theme": "dark",
                            "mcpServers": {"local": {"command": "echo"}},
                            "permissions": {"allow": ["read"]},
                            "trustedWorkspaces": ["/tmp/example"],
                            "voice": {"voice": "Tari", "playbackSpeed": 1.5},
                            **EXPECTED_DEFAULTS,
                            "orchestrator": {
                                "planner": EXPECTED_DEFAULTS["orchestrator"]["planner"],
                                "executor": EXPECTED_DEFAULTS["orchestrator"]["executor"],
                                "customNote": "keep",
                            },
                            "statusLine": {
                                "type": "command",
                                "command": EXPECTED_COMMANDS[os_name],
                                "enabled": True,
                                "padding": 1,
                                "stack_with_default": True,
                            },
                        },
                    )

                # Compliant CRLF file stays byte-for-byte unchanged
                with ChezmoiFixture(os_name, prefix="agy-statusline-") as fixture:
                    original = (
                        json.dumps(
                            {
                                "theme": "solarized",
                                **EXPECTED_DEFAULTS,
                                "statusLine": {
                                    "enabled": True,
                                    "command": EXPECTED_COMMANDS[os_name],
                                    "type": "command",
                                    "padding": 2,
                                },
                            }
                        ).replace("\n", "\r\n")
                        + "\r\n"
                    )
                    settings = self._write_settings(fixture, original)
                    fixture.chezmoi(["apply", "--parent-dirs", settings])
                    self.assertEqual(self._read_raw(settings), original)

                # Deploys Python script
                with ChezmoiFixture(os_name, prefix="agy-statusline-") as fixture:
                    script_target = fixture.home / RELATIVE_SCRIPT
                    fixture.chezmoi(["apply", "--parent-dirs", script_target])
                    self.assertTrue(script_target.exists())

    def test_preserves_local_neon_effort_preference(self) -> None:
        with ChezmoiFixture("linux") as fixture:
            path = self._write_settings(fixture, '{"orchestrator":{"planner":"Gemini Neon (XHigh)"}}')
            fixture.chezmoi(["apply", "--parent-dirs", path])
            self.assertEqual(json.loads(self._read_raw(path))["orchestrator"]["planner"], "Gemini Neon (XHigh)")

    def test_chezmoi_fails_loudly_and_preserves_malformed_or_non_object_settings(self) -> None:
        with ChezmoiFixture("linux", prefix="agy-statusline-") as fixture:
            malformed = '{"statusLine": {'
            settings = self._write_settings(fixture, malformed)
            bad = fixture.chezmoi(["apply", "--parent-dirs", settings], check=False)
            self.assertNotEqual(bad.returncode, 0)
            self.assertEqual(self._read_raw(settings), malformed)

            array_json = '["not-an-object"]\n'
            self._write_settings(fixture, array_json)
            non_object = fixture.chezmoi(["apply", "--parent-dirs", settings], check=False)
            self.assertNotEqual(non_object.returncode, 0)
            self.assertIn("expected a JSON object", non_object.stderr)
            self.assertEqual(self._read_raw(settings), array_json)

    def test_chezmoi_replaces_wrong_typed_managed_defaults_even_when_statusline_compliant(self) -> None:
        with ChezmoiFixture("linux", prefix="agy-statusline-") as fixture:
            settings = self._write_settings(
                fixture,
                json.dumps(
                    {
                        "agentViewOnStart": "true",
                        "allowNonWorkspaceAccess": 1,
                        "artifactReviewPolicy": True,
                        "model": {},
                        "orchestrator": {
                            "planner": ["bad"],
                            "executor": 42,
                        },
                        "sharedServer": [],
                        "toolPermission": 0,
                        "verbosity": ["low"],
                        "statusLine": {
                            "type": "command",
                            "command": EXPECTED_COMMANDS["linux"],
                            "enabled": True,
                        },
                    },
                    indent=2,
                ),
            )
            fixture.chezmoi(["apply", "--parent-dirs", settings])
            self.assertEqual(
                json.loads(self._read_raw(settings)),
                {
                    **EXPECTED_DEFAULTS,
                    "statusLine": {
                        "type": "command",
                        "command": EXPECTED_COMMANDS["linux"],
                        "enabled": True,
                    },
                },
            )

    def test_cli_respects_no_color_and_exits_zero_on_empty_or_malformed_stdin(self) -> None:
        uv_bin = resolve_uv()
        for raw_input in ("", "{}", "{not-json"):
            with self.subTest(input=raw_input):
                res = subprocess.run(
                    [uv_bin, "run", "--no-project", "--offline", "--", "python", str(SCRIPT_PATH)],
                    input=raw_input,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    env={**os.environ, "NO_COLOR": "1"},
                    check=False,
                )
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertEqual(res.stdout.rstrip("\r\n"), "unknown | idle\nctx -- | 5h -- | 7d --")

    def test_cli_renders_two_lines_with_shortened_workspace_dir(self) -> None:
        uv_bin = resolve_uv()
        payload = json.dumps(
            {
                "workspace": {"current_dir": str(Path.home() / "git" / "energy-hub")},
                "model": {"display_name": "Orchestrator (Neon)"},
                "agent_state": "working",
                "context_window": {"used_percentage": 22},
            }
        )
        res = subprocess.run(
            [uv_bin, "run", "--no-project", "--offline", "--", "python", str(SCRIPT_PATH)],
            input=payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**os.environ, "NO_COLOR": "1"},
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        expected_dir = f"~{os.sep}git{os.sep}energy-hub"
        self.assertEqual(
            res.stdout.rstrip("\r\n"),
            f"{expected_dir} | Orchestrator (Neon) | working\nctx 22% | 5h -- | 7d --",
        )


if __name__ == "__main__":
    unittest.main()
