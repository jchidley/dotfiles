"""Unit tests for home/dot_local/lib/herdr_helix.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

MODULE_PATH = Path(__file__).resolve().parents[1] / "home" / "dot_local" / "lib" / "herdr_helix.py"


def load_module():
    spec = importlib.util.spec_from_file_location("herdr_helix", MODULE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


hh = load_module()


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


if __name__ == "__main__":
    unittest.main()
