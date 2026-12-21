"""Unit tests for home/dot_local/lib/herdr_helix.py."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _helpers import (  # noqa: E402
    IS_LINUX,
    REPO_ROOT,
    load_lib,
    resolve_uv,
    uv_env_overrides,
    write_executable,
)

hh = load_lib("herdr_helix")
LAUNCHER = REPO_ROOT / "home" / "dot_local" / "bin" / "executable_herdr-helix"


class ParseArgsTests(unittest.TestCase):
    def test_valid_actions(self) -> None:
        self.assertEqual(hh.parse_args([]).kind, "ensure")
        self.assertEqual(hh.parse_args(["focus"]).kind, "focus")
        self.assertEqual(hh.parse_args(["-", "md"]).extension, "md")
        self.assertEqual(hh.parse_args(["recent"]).lines, 1000)
        self.assertEqual(hh.parse_args(["recent", "250"]).lines, 250)
        self.assertEqual(hh.parse_args(["command", ":write"]).args, (":write",))
        self.assertEqual(hh.parse_args(["open", "foo.py"]).args, ("foo.py",))
        self.assertEqual(hh.parse_args(["keys", "esc", "g", "g"]).args, ("esc", "g", "g"))
        self.assertEqual(hh.parse_args(["text", "hi"]).args, ("hi",))
        self.assertEqual(hh.parse_args(["--help"]).kind, "help")

    def test_invalid_actions(self) -> None:
        with self.assertRaisesRegex(hh.CliError, "stdin requires one file extension"):
            hh.parse_args(["-"])
        with self.assertRaisesRegex(hh.CliError, "invalid file extension"):
            hh.parse_args(["-", "../md"])
        with self.assertRaisesRegex(hh.CliError, "positive integer"):
            hh.parse_args(["recent", "0"])
        with self.assertRaisesRegex(hh.CliError, "must begin with ':'"):
            hh.parse_args(["command", "write"])
        with self.assertRaisesRegex(hh.CliError, "unknown action"):
            hh.parse_args(["wat"])


class SelectionAndFormattingTests(unittest.TestCase):
    def test_open_command_escapes_quotes_and_backslashes(self) -> None:
        self.assertEqual(hh.format_open_command(r'/tmp/a"b\c.txt'), r':open "/tmp/a\"b\\c.txt"')

    def test_expand_user_path(self) -> None:
        self.assertEqual(hh.expand_user_path("~", "/home/u"), "/home/u")
        self.assertEqual(hh.expand_user_path("~/a/b", "/home/u"), "/home/u/a/b")
        self.assertEqual(hh.expand_user_path("/abs", "/home/u"), "/abs")

    def test_select_helix_tab_and_pane(self) -> None:
        self.assertIsNone(hh.select_helix_tab({"result": {"tabs": []}}))
        self.assertEqual(
            hh.select_helix_tab({"result": {"tabs": [{"label": "helix", "tab_id": "t1"}]}}),
            "t1",
        )
        with self.assertRaisesRegex(hh.CliError, "multiple tabs"):
            hh.select_helix_tab(
                {"result": {"tabs": [{"label": "helix", "tab_id": "t1"}, {"label": "helix", "tab_id": "t2"}]}}
            )

        panes = {"result": {"panes": [{"tab_id": "t1", "pane_id": "p1"}, {"tab_id": "t1", "pane_id": "p2"}]}}
        infos = {
            "p1": {"result": {"process_info": {"foreground_processes": [{"name": "bash", "pid": 1}], "shell_pid": 1}}},
            "p2": {"result": {"process_info": {"foreground_processes": [{"name": "hx", "pid": 2}], "shell_pid": 1}}},
        }
        self.assertEqual(hh.select_helix_pane("t1", panes, infos.__getitem__), "p2")
        self.assertTrue(hh.pane_needs_helix(infos["p1"], "p1"))
        self.assertFalse(hh.pane_needs_helix(infos["p2"], "p2"))
        busy = {"result": {"process_info": {"foreground_processes": [{"name": "vim", "pid": 9}], "shell_pid": 1}}}
        with self.assertRaisesRegex(hh.CliError, "occupied by a non-Helix process"):
            hh.pane_needs_helix(busy, "p3")


    def test_herdr_json_rejects_malformed_and_non_object_json(self) -> None:
        with mock.patch.object(hh, "_herdr", return_value="{bad json"):
            with self.assertRaisesRegex(hh.CliError, "invalid JSON from herdr tab list"):
                hh._herdr_json("tab", "list")
        with mock.patch.object(hh, "_herdr", return_value='["not-an-object"]'):
            with self.assertRaisesRegex(hh.CliError, "expected object"):
                hh._herdr_json("tab", "list")


@unittest.skipUnless(IS_LINUX, "herdr-helix Bash launcher tests run on Linux")
class HerdrHelixLauncherTests(unittest.TestCase):
    def _fixture(self) -> tuple[tempfile.TemporaryDirectory[str], Path, Path, Path]:
        tmpdir = tempfile.TemporaryDirectory(prefix="herdr-helix-")
        root = Path(tmpdir.name)
        bin_dir = root / "bin"
        calls = root / "herdr-calls"
        bin_dir.mkdir()
        write_executable(
            bin_dir / "herdr",
            "#!/usr/bin/env bash\n"
            f"printf '%s\\t' \"$@\" >> {json.dumps(str(calls))}\n"
            f"printf '\\n' >> {json.dumps(str(calls))}\n"
            'case "$1 $2" in\n'
            '  "tab list") printf \'%s\\n\' \'{"result":{"tabs":[{"label":"helix","tab_id":"t1"}]}}\' ;;\n'
            '  "pane list") printf \'%s\\n\' \'{"result":{"panes":[{"tab_id":"t1","pane_id":"p1"}]}}\' ;;\n'
            '  "pane process-info") printf \'%s\\n\' \'{"result":{"process_info":{"foreground_processes":[{"name":"hx"}],"shell_pid":123}}}\' ;;\n'
            "  *) printf '%s\\n' '{}' ;;\n"
            "esac\n",
        )
        return tmpdir, root, bin_dir, calls

    def _run(
        self,
        bin_dir: Path,
        args: list[str],
        *,
        input_text: str = "",
    ) -> subprocess.CompletedProcess[str]:
        env = {
            **os.environ,
            **uv_env_overrides(),
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "HERDR_HELIX_UV": resolve_uv(),
            "HERDR_ENV": "1",
            "HERDR_WORKSPACE_ID": "fixture",
        }
        return subprocess.run(
            ["/bin/bash", str(LAUNCHER), *args],
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )

    def _call_lines(self, calls: Path) -> list[str]:
        return calls.read_text(encoding="utf-8").rstrip("\n").split("\n") if calls.exists() else []

    def test_stdin_requires_valid_extension_and_nonempty_input_before_herdr_calls(self) -> None:
        for name, args, input_text, expected_code, pattern in (
            ("missing extension", ["-"], "", 2, "stdin requires one file extension"),
            ("invalid extension", ["-", "../md"], "", 2, "invalid file extension"),
            ("empty input", ["-", "md"], "", 1, "standard input was empty; the producing command may have failed"),
        ):
            with self.subTest(case=name):
                tmpdir, _, bin_dir, calls = self._fixture()
                try:
                    result = self._run(bin_dir, args, input_text=input_text)
                    self.assertEqual(result.returncode, expected_code, result.stderr)
                    self.assertIn(pattern, result.stderr)
                    self.assertEqual(self._call_lines(calls), [])
                finally:
                    tmpdir.cleanup()

    def test_stdin_uses_declared_extension_without_inspecting_content(self) -> None:
        tmpdir, _, bin_dir, calls = self._fixture()
        snapshot: Path | None = None
        try:
            result = self._run(bin_dir, ["-", "md"], input_text="ordinary text with no Markdown markers\n")
            self.assertEqual(result.returncode, 0, result.stderr)
            match = re.search(r"^snapshot=(.+)$", result.stdout, re.MULTILINE)
            self.assertIsNotNone(match, result.stdout)
            assert match is not None
            snapshot = Path(match.group(1))
            self.assertTrue(snapshot.name.endswith(".md"), str(snapshot))
            self.assertTrue(snapshot.exists(), str(snapshot))
            self.assertEqual(
                self._call_lines(calls)[-3:],
                [
                    "pane\tsend-keys\tp1\tesc\t",
                    f'pane\tsend-text\tp1\t:open "{snapshot}"\t',
                    "pane\tsend-keys\tp1\tenter\t",
                ],
            )
        finally:
            if snapshot is not None:
                snapshot.unlink(missing_ok=True)
            tmpdir.cleanup()

    def test_command_and_open_normalize_helix_with_escape_before_command_and_enter(self) -> None:
        with self.subTest(case="command"):
            tmpdir, _, bin_dir, calls = self._fixture()
            try:
                result = self._run(bin_dir, ["command", ":write"])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(
                    self._call_lines(calls)[-3:],
                    [
                        "pane\tsend-keys\tp1\tesc\t",
                        "pane\tsend-text\tp1\t:write\t",
                        "pane\tsend-keys\tp1\tenter\t",
                    ],
                )
            finally:
                tmpdir.cleanup()

        with self.subTest(case="open"):
            tmpdir, root, bin_dir, calls = self._fixture()
            try:
                target = root / "named file.md"
                target.write_text("# heading\n", encoding="utf-8")
                result = self._run(bin_dir, ["open", str(target)])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(
                    self._call_lines(calls)[-3:],
                    [
                        "pane\tsend-keys\tp1\tesc\t",
                        f'pane\tsend-text\tp1\t:open "{target}"\t',
                        "pane\tsend-keys\tp1\tenter\t",
                    ],
                )
            finally:
                tmpdir.cleanup()


if __name__ == "__main__":
    unittest.main()
