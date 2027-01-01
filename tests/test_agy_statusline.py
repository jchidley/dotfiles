"""Unit tests for home/dot_local/lib/agy_statusline.py."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shlex
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _helpers import ChezmoiFixture, IS_WINDOWS, REPO_ROOT, load_lib, resolve_uv, write_executable  # noqa: E402

_SUPPORTS_POSIX_UNIX_SOCKET = os.name != "nt" and hasattr(socket, "AF_UNIX")

sl = load_lib("agy_statusline")
SCRIPT_PATH = REPO_ROOT / "home" / "dot_local" / "lib" / "agy_statusline.py"
RELATIVE_SETTINGS = Path(".gemini/antigravity-cli/settings.json")
RELATIVE_SCRIPT = Path(".local/lib/agy_statusline.py")
EXPECTED_COMMANDS = {
    "linux": '"$HOME/.local/bin/uv" run --no-project --no-config --offline --python 3 -- python "$HOME/.local/lib/agy_statusline.py"',
    "windows": r"%USERPROFILE%\.local\bin\uv.exe run --no-project --no-config --offline --python 3 -- python %USERPROFILE%\.local\lib\agy_statusline.py",
}
UV_RUN_PREFIX = ("run", "--no-project", "--no-config", "--offline", "--python", "3", "--", "python")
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

                # Deploys Python script and shared _win_exec helper
                with ChezmoiFixture(os_name, prefix="agy-statusline-") as fixture:
                    script_target = fixture.home / RELATIVE_SCRIPT
                    win_exec_target = fixture.home / ".local" / "lib" / "_win_exec.py"
                    fixture.chezmoi(["apply", "--parent-dirs", script_target, win_exec_target])
                    self.assertTrue(script_target.exists())
                    self.assertTrue(win_exec_target.exists())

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
                    [uv_bin, *UV_RUN_PREFIX, str(SCRIPT_PATH)],
                    input=raw_input,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    env={**os.environ, "NO_COLOR": "1"},
                    check=False,
                )
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertEqual(res.stdout.rstrip("\r\n"), "unknown | idle\nctx -- | 5h -- | 7d --")

    def test_cli_ignores_cwd_python_version_uv_toml_and_uv_python_env(self) -> None:
        uv_bin = resolve_uv()
        argv = shlex.split(EXPECTED_COMMANDS["linux"])
        argv = [
            uv_bin if part == "$HOME/.local/bin/uv"
            else str(SCRIPT_PATH) if part == "$HOME/.local/lib/agy_statusline.py"
            else part
            for part in argv
        ]
        with tempfile.TemporaryDirectory(prefix="agy-sl-pyver-") as tmpdir:
            root = Path(tmpdir)
            (root / ".python-version").write_text("3.99\n", encoding="utf-8")
            (root / "uv.toml").write_text('python-preference = "only-system"\n', encoding="utf-8")
            res = subprocess.run(
                argv,
                cwd=tmpdir,
                input="{}",
                capture_output=True,
                text=True,
                encoding="utf-8",
                env={**os.environ, "NO_COLOR": "1", "UV_PYTHON": "3.99"},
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
            [uv_bin, *UV_RUN_PREFIX, str(SCRIPT_PATH)],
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


class HerdrSessionReportingTests(unittest.TestCase):
    def _assert_reported_cli_args(
        self,
        argv: list[str],
        *,
        pane_id: str,
        session_id: str,
        transcript_path: str | None = None,
        prefix: list[str] | None = None,
    ) -> None:
        offset = 0
        if prefix is not None:
            self.assertEqual(argv[: len(prefix)], prefix)
            offset = len(prefix)
        self.assertEqual(
            argv[offset : offset + 8],
            [
                "pane",
                "report-agent-session",
                pane_id,
                "--source",
                "herdr:antigravity_cli",
                "--agent",
                "agy",
                "--seq",
            ],
        )
        self.assertTrue(argv[offset + 8].isdigit(), f"expected numeric seq in {argv!r}")
        expected_tail = ["--agent-session-id", session_id]
        if transcript_path is not None:
            expected_tail.extend(["--agent-session-path", transcript_path])
        self.assertEqual(argv[offset + 9 :], expected_tail)

    def _start_unix_server(
        self,
        sock_path: Path,
        responses: list[dict[str, object] | list[bytes]],
    ) -> tuple[list[dict[str, object]], threading.Event, threading.Thread]:
        received: list[dict[str, object]] = []
        stop_event = threading.Event()
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(sock_path))
        server.listen(8)
        server.settimeout(0.1)

        def serve() -> None:
            try:
                while not stop_event.is_set():
                    try:
                        conn, _ = server.accept()
                    except socket.timeout:
                        continue
                    except OSError:
                        break
                    with conn:
                        conn.settimeout(0.5)
                        try:
                            data = conn.recv(8192)
                        except OSError:
                            continue
                        if not data:
                            continue
                        parsed = json.loads(data.decode("utf-8").splitlines()[0])
                        received.append(parsed)
                        reply = responses.pop(0) if responses else {"id": parsed["id"], "result": {"ok": True}}
                        try:
                            if isinstance(reply, list):
                                for idx, chunk in enumerate(reply):
                                    conn.sendall(chunk)
                                    if idx + 1 < len(reply):
                                        threading.Event().wait(0.01)
                            else:
                                conn.sendall((json.dumps(reply) + "\n").encode("utf-8"))
                        except OSError:
                            pass
            finally:
                server.close()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        return received, stop_event, thread

    def test_value_objects_enforce_invariants_by_construction(self) -> None:
        for bad_str in ("", "   ", " padded", "padded ", 123, None):
            with self.subTest(bad_str=bad_str):
                with self.assertRaises(ValueError):
                    sl.HerdrSessionReport(endpoint=bad_str, pane_id="p1", session_id="s1")  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    sl.HerdrSessionReport(endpoint="/tmp/h.sock", pane_id=bad_str, session_id="s1")  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    sl.HerdrSessionReport(endpoint="/tmp/h.sock", pane_id="p1", session_id=bad_str)  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    sl.UnixSocketTransport(socket_path=bad_str)  # type: ignore[arg-type]

        for bad_transcript in ("", "   ", " /tmp/a", "/tmp/a "):
            with self.subTest(bad_transcript=bad_transcript):
                with self.assertRaises(ValueError):
                    sl.HerdrSessionReport(
                        endpoint="/tmp/h.sock",
                        pane_id="p1",
                        session_id="s1",
                        transcript_path=bad_transcript,
                    )

        for bad_ts in (True, False, float("nan"), float("inf"), float("-inf"), "123"):
            with self.subTest(bad_ts=bad_ts):
                with self.assertRaises(ValueError):
                    sl.HerdrCacheEntry(
                        endpoint="/tmp/h.sock",
                        pane_id="p1",
                        session_id="s1",
                        transcript_path=None,
                        reported_at=bad_ts,  # type: ignore[arg-type]
                    )

        for bad_cmd in ((), ["herdr"], ("",), (" herdr",), ("herdr", "   ")):
            with self.subTest(bad_cmd=bad_cmd):
                with self.assertRaises(ValueError):
                    sl.CliTransport(command=bad_cmd)  # type: ignore[arg-type]

    def test_parse_herdr_session_report_and_request_builders(self) -> None:
        env = {"HERDR_ENV": "1", "HERDR_PANE_ID": "w8:p1S9", "HERDR_SOCKET_PATH": "/tmp/h.sock"}
        self.assertIsNone(sl.parse_herdr_session_report({"conversation_id": "conv-1"}, {}))
        self.assertIsNone(
            sl.parse_herdr_session_report({"conversation_id": "conv-1"}, {**env, "HERDR_ENV": "0"})
        )
        self.assertIsNone(
            sl.parse_herdr_session_report({"conversation_id": "conv-1"}, {**env, "HERDR_PANE_ID": "  "})
        )
        self.assertIsNone(
            sl.parse_herdr_session_report({"conversation_id": "conv-1"}, {**env, "HERDR_SOCKET_PATH": "  "})
        )
        self.assertIsNone(sl.parse_herdr_session_report("not-a-dict", env))
        self.assertIsNone(sl.parse_herdr_session_report({}, env))
        self.assertIsNone(sl.parse_herdr_session_report({"conversation_id": "   ", "session_id": ""}, env))

        report = sl.parse_herdr_session_report(
            {
                "conversation_id": "conv-123",
                "session_id": "sess-ignored",
                "transcript_path": "/tmp/transcript.jsonl",
            },
            env,
        )
        self.assertEqual(
            report,
            sl.HerdrSessionReport(
                endpoint="/tmp/h.sock",
                pane_id="w8:p1S9",
                session_id="conv-123",
                transcript_path="/tmp/transcript.jsonl",
            ),
        )
        assert report is not None
        self.assertEqual(
            sl.build_herdr_rpc_request(report, seq=42),
            {
                "id": "herdr:antigravity_cli:42",
                "method": "pane.report_agent_session",
                "params": {
                    "pane_id": "w8:p1S9",
                    "source": "herdr:antigravity_cli",
                    "agent": "agy",
                    "seq": 42,
                    "agent_session_id": "conv-123",
                    "agent_session_path": "/tmp/transcript.jsonl",
                },
            },
        )
        self.assertEqual(
            sl.build_herdr_cli_args(report, seq=42, command=("pwsh.exe", "-File", "herdr.ps1")),
            [
                "pwsh.exe",
                "-File",
                "herdr.ps1",
                "pane",
                "report-agent-session",
                "w8:p1S9",
                "--source",
                "herdr:antigravity_cli",
                "--agent",
                "agy",
                "--seq",
                "42",
                "--agent-session-id",
                "conv-123",
                "--agent-session-path",
                "/tmp/transcript.jsonl",
            ],
        )

        fallback = sl.parse_herdr_session_report({"session_id": "sess-456", "transcript_path": "  "}, env)
        self.assertEqual(
            fallback,
            sl.HerdrSessionReport(
                endpoint="/tmp/h.sock",
                pane_id="w8:p1S9",
                session_id="sess-456",
                transcript_path=None,
            ),
        )
        assert fallback is not None
        self.assertNotIn("agent_session_path", sl.build_herdr_rpc_request(fallback, seq=99)["params"])
        self.assertNotIn("--agent-session-path", sl.build_herdr_cli_args(fallback, seq=99, command=("herdr",)))

        for bad_seq in (-1, True, False, "42"):
            with self.subTest(bad_seq=bad_seq):
                with self.assertRaises(ValueError):
                    sl.build_herdr_rpc_request(report, seq=bad_seq)  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    sl.build_herdr_cli_args(report, seq=bad_seq, command=("herdr",))  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            sl.build_herdr_cli_args(report, seq=1, command=())

    def test_herdr_cache_filename_and_cache_serialization(self) -> None:
        name = sl.herdr_cache_filename(r"\\.\pipe\herdr", "w8:p1S9")
        self.assertNotIn(":", name)
        self.assertRegex(name, r"^agy-herdr-session-[0-9a-f]{16}\.json$")

        entry = sl.HerdrCacheEntry(
            endpoint=r"\\.\pipe\herdr",
            pane_id="w8:p1S9",
            session_id="conv-1",
            transcript_path="/tmp/t.jsonl",
            reported_at=123.5,
        )
        self.assertEqual(sl.parse_cache_entry(sl.serialize_cache_entry(entry)), entry)

        for bad_raw in (
            "",
            "{bad json",
            "[]",
            json.dumps({"endpoint": "e", "pane_id": "p", "session_id": "s", "reported_at": True}),
            json.dumps({"endpoint": "", "pane_id": "p", "session_id": "s", "reported_at": 1.0}),
            json.dumps({"endpoint": "e", "pane_id": "p", "session_id": "s", "reported_at": "1.0"}),
        ):
            with self.subTest(bad_raw=bad_raw):
                with self.assertRaises(ValueError):
                    sl.parse_cache_entry(bad_raw)

    def _write_fake_herdr_shim(self, bin_dir: Path, log_path: Path) -> Path:
        bin_dir.mkdir(parents=True, exist_ok=True)
        if IS_WINDOWS:
            shim_path = bin_dir / "herdr.cmd"
            script = (
                "@echo off\r\n"
                "setlocal\r\n"
                ":loop\r\n"
                'if "%~1"=="" goto done\r\n'
                f'>> "{log_path}" echo(%~1\r\n'
                "shift\r\n"
                "goto loop\r\n"
                ":done\r\n"
                f'>> "{log_path}" echo(---END---\r\n'
                "if defined FAKE_HERDR_EXIT exit /b %FAKE_HERDR_EXIT%\r\n"
                "exit /b 0\r\n"
            )
            with shim_path.open("w", encoding="utf-8", newline="") as handle:
                handle.write(script)
            return shim_path
        shim_path = bin_dir / "herdr"
        script = (
            "#!/bin/sh\n"
            "{\n"
            '  for arg in "$@"; do\n'
            "    printf '%s\\n' \"$arg\"\n"
            "  done\n"
            "  printf '%s\\n' '---END---'\n"
            f"}} >> {shlex.quote(str(log_path))}\n"
            'exit "${FAKE_HERDR_EXIT:-0}"\n'
        )
        write_executable(shim_path, script)
        return shim_path

    def _read_shim_calls(self, log_path: Path) -> list[list[str]]:
        if not log_path.exists():
            return []
        calls: list[list[str]] = []
        current: list[str] = []
        for line in log_path.read_text(encoding="utf-8").splitlines():
            if line == "---END---":
                calls.append(current)
                current = []
            else:
                current.append(line)
        return calls

    def test_parse_herdr_response_handles_null_and_non_null_error(self) -> None:
        ok_cases = [
            (b'{"id":"1","result":{"ok":true}}\n', {"id": "1", "result": {"ok": True}}),
            (b'{"id":"1","error":null,"result":{"ok":true}}\n', {"id": "1", "error": None, "result": {"ok": True}}),
            (b'\n  \n{"id":"1","error":null,"result":null}\n', {"id": "1", "error": None, "result": None}),
        ]
        for raw, expected in ok_cases:
            with self.subTest(ok=raw):
                self.assertEqual(sl.parse_herdr_response(raw), expected)

        bad_cases = [
            (b'{"id":"1","error":{"code":"not_found"},"result":null}\n', "reported error"),
            (b'{"id":"1","error":"boom"}\n', "reported error"),
            (b'{"id":"1","error":false,"result":{"ok":true}}\n', "reported error"),
            (b'{"id":"1","error":"","result":{"ok":true}}\n', "reported error"),
            (b'{"id":"1","error":null}\n', "missing 'result'"),
            (b"", "empty response"),
            (b"   \n\t\n", "empty response"),
            (b"not-json\n", "invalid JSON"),
            (b"[]\n", "JSON object"),
            (b"\xff\xfe", "UTF-8"),
        ]
        for raw, pattern in bad_cases:
            with self.subTest(bad=raw):
                with self.assertRaisesRegex(sl.HerdrReportError, pattern):
                    sl.parse_herdr_response(raw)

    def test_resolve_herdr_command_and_transport_cross_platform(self) -> None:
        report = sl.HerdrSessionReport(endpoint=r"\\.\pipe\herdr", pane_id="w8:p1S9", session_id="conv-1")
        with tempfile.TemporaryDirectory(prefix="herdr-resolve-") as tmpdir:
            root = Path(tmpdir)
            first = root / "first"
            second = root / "second"
            empty = root / "empty"
            for d in (first, second, empty):
                d.mkdir()

            cmd_file = first / "herdr.cmd"
            cmd_file.write_text("", encoding="utf-8")
            ps1_file = second / "herdr.ps1"
            ps1_file.write_text("", encoding="utf-8")
            exe_file = second / "herdr.exe"
            exe_file.write_text("", encoding="utf-8")

            # Windows PATH precedence delegates to shared _win_exec.resolve_windows_command.
            self.assertEqual(
                sl.resolve_herdr_command(
                    {"PATH": os.pathsep.join([str(second), str(first)])},
                    is_windows=True,
                    pwsh="pwsh-test",
                ),
                (str(exe_file),),
            )
            self.assertEqual(
                sl.resolve_herdr_command(
                    {"PATH": str(first)},
                    is_windows=True,
                    pwsh="pwsh-test",
                ),
                (str(cmd_file),),
            )

            # Windows .ps1 from PATH and explicit HERDR_BIN_PATH both wrap with pwsh.
            exe_file.unlink()
            self.assertEqual(
                sl.resolve_herdr_command(
                    {"PATH": str(second)},
                    is_windows=True,
                    pwsh="pwsh-test",
                ),
                ("pwsh-test", "-NoLogo", "-NoProfile", "-File", str(ps1_file)),
            )
            self.assertEqual(
                sl.resolve_herdr_command(
                    {"HERDR_BIN_PATH": str(ps1_file), "PATH": ""},
                    is_windows=True,
                    pwsh="pwsh-test",
                ),
                ("pwsh-test", "-NoLogo", "-NoProfile", "-File", str(ps1_file)),
            )
            self.assertEqual(
                sl.resolve_herdr_command(
                    {"HERDR_BIN_PATH": r"C:\herdr\herdr.exe", "PATH": ""},
                    is_windows=True,
                ),
                (r"C:\herdr\herdr.exe",),
            )
            self.assertIsNone(sl.resolve_herdr_command({"PATH": str(empty)}, is_windows=True))
            self.assertIsNone(sl.resolve_herdr_command({}, is_windows=True))

            transport_win = sl.resolve_herdr_transport(
                report,
                {"PATH": str(second)},
                is_windows=True,
                has_af_unix=True,
                pwsh="pwsh-test",
            )
            self.assertEqual(
                transport_win,
                sl.CliTransport(("pwsh-test", "-NoLogo", "-NoProfile", "-File", str(ps1_file))),
            )
            with self.assertRaisesRegex(sl.HerdrReportError, "not found"):
                sl.resolve_herdr_transport(report, {"PATH": ""}, is_windows=True, has_af_unix=True)

            # POSIX transport selects Unix socket when AF_UNIX available, CLI fallback otherwise.
            self.assertEqual(
                sl.resolve_herdr_transport(report, {}, is_windows=False, has_af_unix=True),
                sl.UnixSocketTransport(report.endpoint),
            )
            self.assertEqual(
                sl.resolve_herdr_transport(
                    report,
                    {"HERDR_BIN_PATH": "/opt/herdr"},
                    is_windows=False,
                    has_af_unix=False,
                ),
                sl.CliTransport(("/opt/herdr",)),
            )
            with self.assertRaisesRegex(sl.HerdrReportError, "not found"):
                sl.resolve_herdr_transport(report, {}, is_windows=False, use_unix_socket=False)

    def test_sync_herdr_session_core_dedup_ttl_and_failure_retry(self) -> None:
        report_a = sl.HerdrSessionReport(endpoint="/tmp/h.sock", pane_id="p1", session_id="s1", transcript_path="/t1")
        report_b = sl.HerdrSessionReport(endpoint="/tmp/h.sock", pane_id="p1", session_id="s1", transcript_path="/t2")
        report_c = sl.HerdrSessionReport(endpoint="/tmp/h.sock", pane_id="p1", session_id="s2", transcript_path="/t2")
        cache: list[sl.HerdrCacheEntry | None] = [None]
        sent: list[tuple[sl.HerdrSessionReport, int]] = []

        def read_cache() -> sl.HerdrCacheEntry | None:
            return cache[0]

        def write_cache(entry: sl.HerdrCacheEntry) -> None:
            cache[0] = entry

        def send_fail(_report: sl.HerdrSessionReport, _seq: int) -> None:
            raise sl.HerdrReportError("transient failure")

        def send_ok(r: sl.HerdrSessionReport, s: int) -> None:
            sent.append((r, s))

        with self.assertRaisesRegex(sl.HerdrReportError, "transient failure"):
            sl.sync_herdr_session(report_a, now=10.0, seq=1, ttl_secs=10.0, read_cache=read_cache, write_cache=write_cache, send=send_fail)
        self.assertIsNone(cache[0])

        self.assertEqual(
            sl.sync_herdr_session(report_a, now=10.0, seq=2, ttl_secs=10.0, read_cache=read_cache, write_cache=write_cache, send=send_ok),
            "reported",
        )
        self.assertEqual(
            sl.sync_herdr_session(report_a, now=19.99, seq=3, ttl_secs=10.0, read_cache=read_cache, write_cache=write_cache, send=send_ok),
            "deduplicated",
        )
        # Exact TTL boundary re-sends.
        self.assertEqual(
            sl.sync_herdr_session(report_a, now=20.0, seq=4, ttl_secs=10.0, read_cache=read_cache, write_cache=write_cache, send=send_ok),
            "reported",
        )
        # Backward clock jump re-sends.
        self.assertEqual(
            sl.sync_herdr_session(report_a, now=19.0, seq=5, ttl_secs=10.0, read_cache=read_cache, write_cache=write_cache, send=send_ok),
            "reported",
        )
        # Changed transcript_path or session_id re-sends immediately.
        self.assertEqual(
            sl.sync_herdr_session(report_b, now=19.1, seq=6, ttl_secs=10.0, read_cache=read_cache, write_cache=write_cache, send=send_ok),
            "reported",
        )
        self.assertEqual(
            sl.sync_herdr_session(report_c, now=19.2, seq=7, ttl_secs=10.0, read_cache=read_cache, write_cache=write_cache, send=send_ok),
            "reported",
        )
        self.assertEqual([(r.session_id, r.transcript_path, s) for r, s in sent], [
            ("s1", "/t1", 2),
            ("s1", "/t1", 4),
            ("s1", "/t1", 5),
            ("s1", "/t2", 6),
            ("s2", "/t2", 7),
        ])

    def test_cli_fallback_via_herdr_bin_path_shim(self) -> None:
        with tempfile.TemporaryDirectory(prefix="herdr-shim-") as tmpdir:
            root = Path(tmpdir)
            cache_dir = root / "cache"
            log_path = root / "calls.log"
            shim = self._write_fake_herdr_shim(root / "bin", log_path)
            transcript = str(root / "t.jsonl")
            base_env = {
                "HERDR_ENV": "1",
                "HERDR_PANE_ID": "w8:p1S9",
                "HERDR_SOCKET_PATH": r"\\.\pipe\herdr-shim-test",
                "HERDR_BIN_PATH": str(shim),
            }
            payload = {"conversation_id": "conv-shim-1", "transcript_path": transcript}

            fail_env = {**base_env, "FAKE_HERDR_EXIT": "1"}
            with self.assertRaisesRegex(sl.HerdrReportError, "exited 1"):
                sl.report_herdr_session(payload, env=fail_env, now=300.0, cache_dir=cache_dir, use_unix_socket=False)
            self.assertEqual(len(self._read_shim_calls(log_path)), 1)
            self.assertEqual(list(cache_dir.glob("*")) if cache_dir.exists() else [], [])

            self.assertEqual(
                sl.report_herdr_session(payload, env=base_env, now=301.0, cache_dir=cache_dir, use_unix_socket=False),
                "reported",
            )
            calls = self._read_shim_calls(log_path)
            self.assertEqual(len(calls), 2)
            self._assert_reported_cli_args(calls[1], pane_id="w8:p1S9", session_id="conv-shim-1", transcript_path=transcript)

            # Call within TTL is deduplicated.
            self.assertEqual(
                sl.report_herdr_session(payload, env=base_env, now=305.0, cache_dir=cache_dir, use_unix_socket=False),
                "deduplicated",
            )
            self.assertEqual(len(self._read_shim_calls(log_path)), 2)

    def test_cli_fallback_hermetic_env_path_lookup(self) -> None:
        with tempfile.TemporaryDirectory(prefix="herdr-path-") as tmpdir:
            root = Path(tmpdir)
            bin_dir = root / "bin"
            empty_dir = root / "empty"
            empty_dir.mkdir()
            cache_dir = root / "cache"
            log_path = root / "calls.log"
            self._write_fake_herdr_shim(bin_dir, log_path)
            transcript = str(root / "p.jsonl")
            payload = {"conversation_id": "conv-path-1", "transcript_path": transcript}

            env_with_bin = {
                "HERDR_ENV": "1",
                "HERDR_PANE_ID": "w8:p1S9",
                "HERDR_SOCKET_PATH": r"\\.\pipe\herdr-path-test",
                "PATH": str(bin_dir),
            }
            self.assertEqual(
                sl.report_herdr_session(payload, env=env_with_bin, now=400.0, cache_dir=cache_dir, use_unix_socket=False),
                "reported",
            )
            calls = self._read_shim_calls(log_path)
            self.assertEqual(len(calls), 1)
            self._assert_reported_cli_args(calls[0], pane_id="w8:p1S9", session_id="conv-path-1", transcript_path=transcript)

            for case_name, path_value in (
                ("empty_dir", str(empty_dir)),
                ("empty_string", ""),
                ("omitted", None),
            ):
                with self.subTest(path_case=case_name):
                    env_no_herdr = {
                        "HERDR_ENV": "1",
                        "HERDR_PANE_ID": "w8:p1S9",
                        "HERDR_SOCKET_PATH": rf"\\.\pipe\herdr-miss-{case_name}",
                    }
                    if path_value is not None:
                        env_no_herdr["PATH"] = path_value
                    with mock.patch.object(
                        sl.subprocess,
                        "run",
                        side_effect=AssertionError("subprocess.run must not be called without herdr in env PATH"),
                    ):
                        with self.assertRaisesRegex(sl.HerdrReportError, "not found"):
                            sl.report_herdr_session(
                                payload,
                                env=env_no_herdr,
                                now=401.0,
                                cache_dir=cache_dir,
                                use_unix_socket=False,
                            )

    def test_cli_fallback_captures_stderr_and_handles_timeout(self) -> None:
        with tempfile.TemporaryDirectory(prefix="herdr-cli-err-") as tmpdir:
            cache_dir = Path(tmpdir) / "cache"
            env = {
                "HERDR_ENV": "1",
                "HERDR_PANE_ID": "w8:p1S9",
                "HERDR_SOCKET_PATH": r"\\.\pipe\herdr-test",
                "HERDR_BIN_PATH": r"C:\herdr\herdr.exe",
            }
            payload = {"conversation_id": "conv-win", "transcript_path": r"C:\logs\t.jsonl"}

            failed = subprocess.CompletedProcess(args=[], returncode=2, stderr="pane missing\n")
            timeout_exc = subprocess.TimeoutExpired(cmd=[r"C:\herdr\herdr.exe"], timeout=1.0)
            ok = subprocess.CompletedProcess(args=[], returncode=0, stderr="")
            with mock.patch.object(sl.subprocess, "run", side_effect=[failed, timeout_exc, ok]) as run_mock:
                with self.assertRaisesRegex(sl.HerdrReportError, r"exited 2: pane missing"):
                    sl.report_herdr_session(payload, env=env, now=200.0, cache_dir=cache_dir, use_unix_socket=False)
                with self.assertRaisesRegex(sl.HerdrReportError, r"timed out"):
                    sl.report_herdr_session(payload, env=env, now=200.5, cache_dir=cache_dir, use_unix_socket=False)
                self.assertEqual(
                    sl.report_herdr_session(payload, env=env, now=201.0, cache_dir=cache_dir, use_unix_socket=False),
                    "reported",
                )
                self.assertEqual(
                    sl.report_herdr_session(payload, env=env, now=205.0, cache_dir=cache_dir, use_unix_socket=False),
                    "deduplicated",
                )
                self.assertEqual(run_mock.call_count, 3)
                call_kwargs = run_mock.call_args_list[2].kwargs
                self.assertEqual(call_kwargs["stderr"], subprocess.PIPE)
                if hasattr(subprocess, "CREATE_NO_WINDOW"):
                    self.assertEqual(call_kwargs["creationflags"], subprocess.CREATE_NO_WINDOW)
                self._assert_reported_cli_args(
                    run_mock.call_args_list[2].args[0],
                    pane_id="w8:p1S9",
                    session_id="conv-win",
                    transcript_path=r"C:\logs\t.jsonl",
                    prefix=[r"C:\herdr\herdr.exe"],
                )

    @unittest.skipUnless(_SUPPORTS_POSIX_UNIX_SOCKET, "POSIX AF_UNIX socket required")
    def test_unix_socket_delivery_dedup_ttl_and_error_retry(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hs-") as tmpdir:
            root = Path(tmpdir)
            sock_path = root / "h.sock"
            cache_dir = root / "cache"
            env = {
                "HERDR_ENV": "1",
                "HERDR_PANE_ID": "w8:p1S9",
                "HERDR_SOCKET_PATH": str(sock_path),
            }
            payload_a = {"conversation_id": "conv-a", "transcript_path": "/tmp/a.jsonl"}
            payload_b = {"conversation_id": "conv-b", "transcript_path": "/tmp/b.jsonl"}

            # Missing socket raises HerdrReportError without caching.
            with self.assertRaisesRegex(sl.HerdrReportError, "unix socket error"):
                sl.report_herdr_session(payload_a, env=env, now=100.0, cache_dir=cache_dir, use_unix_socket=True)
            self.assertEqual(list(cache_dir.glob("*")) if cache_dir.exists() else [], [])

            responses: list[dict[str, object] | list[bytes]] = [
                {"id": "err", "error": {"code": "not_found", "message": "pane not found"}},
                [b'\n{"id":"ok1","error":null,', b'"result":{"type":"ack"}}\n'],
                {"id": "ok2", "result": {"type": "ack"}},
                {"id": "ok3", "result": {"type": "ack"}},
            ]
            received, stop_event, thread = self._start_unix_server(sock_path, responses)
            try:
                # Server error response raises HerdrReportError and does not cache.
                with self.assertRaisesRegex(sl.HerdrReportError, "pane not found"):
                    sl.report_herdr_session(payload_a, env=env, now=100.0, cache_dir=cache_dir, use_unix_socket=True)
                self.assertEqual(len(received), 1)

                # Retry with fragmented multi-chunk JSON + null error succeeds and caches.
                self.assertEqual(
                    sl.report_herdr_session(payload_a, env=env, now=101.0, cache_dir=cache_dir, use_unix_socket=True),
                    "reported",
                )
                self.assertEqual(len(received), 2)
                self.assertEqual(received[1]["method"], "pane.report_agent_session")
                self.assertEqual(received[1]["params"]["pane_id"], "w8:p1S9")
                self.assertEqual(received[1]["params"]["source"], "herdr:antigravity_cli")
                self.assertEqual(received[1]["params"]["agent"], "agy")
                self.assertEqual(received[1]["params"]["agent_session_id"], "conv-a")
                self.assertEqual(received[1]["params"]["agent_session_path"], "/tmp/a.jsonl")
                self.assertIsInstance(received[1]["params"]["seq"], int)

                # Identical payload within TTL is deduplicated.
                self.assertEqual(
                    sl.report_herdr_session(payload_a, env=env, now=105.0, cache_dir=cache_dir, use_unix_socket=True),
                    "deduplicated",
                )
                self.assertEqual(len(received), 2)

                # New conversation_id sends immediately.
                self.assertEqual(
                    sl.report_herdr_session(payload_b, env=env, now=106.0, cache_dir=cache_dir, use_unix_socket=True),
                    "reported",
                )
                self.assertEqual(len(received), 3)
                self.assertEqual(received[2]["params"]["agent_session_id"], "conv-b")

                # Expired TTL re-sends.
                self.assertEqual(
                    sl.report_herdr_session(
                        payload_b,
                        env=env,
                        now=116.0,
                        ttl_secs=10.0,
                        cache_dir=cache_dir,
                        use_unix_socket=True,
                    ),
                    "reported",
                )
                self.assertEqual(len(received), 4)
                self.assertEqual(received[3]["params"]["agent_session_id"], "conv-b")
            finally:
                stop_event.set()
                thread.join(timeout=2.0)

    @unittest.skipUnless(IS_WINDOWS, "Windows CLI fallback e2e")
    def test_windows_cli_end_to_end_reports_session_via_herdr_bin_path(self) -> None:
        uv_bin = resolve_uv()
        with tempfile.TemporaryDirectory(prefix="hs-win-e2e-") as tmpdir:
            root = Path(tmpdir)
            log_path = root / "calls.log"
            shim = self._write_fake_herdr_shim(root / "bin", log_path)
            transcript = str(root / "conv-win-e2e.jsonl")
            payload = json.dumps(
                {
                    "workspace": {"current_dir": str(Path.home() / "git" / "energy-hub")},
                    "model": {"display_name": "Orchestrator (Neon)"},
                    "agent_state": "working",
                    "context_window": {"used_percentage": 22},
                    "conversation_id": "conv-win-e2e-1",
                    "transcript_path": transcript,
                }
            )
            base_env = {k: v for k, v in os.environ.items() if not k.startswith("HERDR_")}
            base_env.update(
                {
                    "NO_COLOR": "1",
                    "TMPDIR": tmpdir,
                    "HERDR_ENV": "1",
                    "HERDR_PANE_ID": "w8:p1S9",
                    "HERDR_SOCKET_PATH": rf"\\.\pipe\herdr-e2e-{root.name}",
                    "HERDR_BIN_PATH": str(shim),
                }
            )
            res = subprocess.run(
                [uv_bin, *UV_RUN_PREFIX, str(SCRIPT_PATH)],
                input=payload,
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=base_env,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            expected_dir = f"~{os.sep}git{os.sep}energy-hub"
            self.assertEqual(
                res.stdout.rstrip("\r\n"),
                f"{expected_dir} | Orchestrator (Neon) | working\nctx 22% | 5h -- | 7d --",
            )
            calls = self._read_shim_calls(log_path)
            self.assertEqual(len(calls), 1)
            self._assert_reported_cli_args(calls[0], pane_id="w8:p1S9", session_id="conv-win-e2e-1", transcript_path=transcript)

            fail_env = {
                **base_env,
                "HERDR_SOCKET_PATH": rf"\\.\pipe\herdr-e2e-fail-{root.name}",
                "FAKE_HERDR_EXIT": "1",
            }
            res = subprocess.run(
                [uv_bin, *UV_RUN_PREFIX, str(SCRIPT_PATH)],
                input=payload,
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=fail_env,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(
                res.stdout.rstrip("\r\n"),
                f"{expected_dir} | Orchestrator (Neon) | working\nctx 22% | 5h -- | 7d --",
            )

    @unittest.skipUnless(_SUPPORTS_POSIX_UNIX_SOCKET, "POSIX AF_UNIX socket required")
    def test_cli_end_to_end_reports_session_and_handles_unreachable_socket(self) -> None:
        uv_bin = resolve_uv()
        with tempfile.TemporaryDirectory(prefix="hs-e2e-") as tmpdir:
            root = Path(tmpdir)
            sock_path = root / "h.sock"
            received, stop_event, thread = self._start_unix_server(sock_path, [])
            try:
                base_env = {k: v for k, v in os.environ.items() if not k.startswith("HERDR_")}
                base_env.update(
                    {
                        "NO_COLOR": "1",
                        "TMPDIR": tmpdir,
                        "HERDR_ENV": "1",
                        "HERDR_PANE_ID": "w8:p1S9",
                        "HERDR_SOCKET_PATH": str(sock_path),
                    }
                )
                payload = json.dumps(
                    {
                        "workspace": {"current_dir": str(Path.home() / "git" / "energy-hub")},
                        "model": {"display_name": "Orchestrator (Neon)"},
                        "agent_state": "working",
                        "context_window": {"used_percentage": 22},
                        "conversation_id": "conv-e2e-1",
                        "transcript_path": "/tmp/conv-e2e-1.jsonl",
                    }
                )
                res = subprocess.run(
                    [uv_bin, *UV_RUN_PREFIX, str(SCRIPT_PATH)],
                    input=payload,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    env=base_env,
                    check=False,
                )
                self.assertEqual(res.returncode, 0, res.stderr)
                expected_dir = f"~{os.sep}git{os.sep}energy-hub"
                self.assertEqual(
                    res.stdout.rstrip("\r\n"),
                    f"{expected_dir} | Orchestrator (Neon) | working\nctx 22% | 5h -- | 7d --",
                )
                self.assertEqual(len(received), 1)
                self.assertEqual(received[0]["method"], "pane.report_agent_session")
                self.assertEqual(received[0]["params"]["agent_session_id"], "conv-e2e-1")
                self.assertEqual(received[0]["params"]["agent_session_path"], "/tmp/conv-e2e-1.jsonl")
            finally:
                stop_event.set()
                thread.join(timeout=2.0)

            # Unreachable socket must still exit 0 with normal 2-line stdout.
            bad_env = {k: v for k, v in os.environ.items() if not k.startswith("HERDR_")}
            bad_env.update(
                {
                    "NO_COLOR": "1",
                    "TMPDIR": tmpdir,
                    "HERDR_ENV": "1",
                    "HERDR_PANE_ID": "w8:p1S9",
                    "HERDR_SOCKET_PATH": str(root / "missing.sock"),
                }
            )
            res = subprocess.run(
                [uv_bin, *UV_RUN_PREFIX, str(SCRIPT_PATH)],
                input=payload,
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=bad_env,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(
                res.stdout.rstrip("\r\n"),
                f"{expected_dir} | Orchestrator (Neon) | working\nctx 22% | 5h -- | 7d --",
            )


if __name__ == "__main__":
    unittest.main()
