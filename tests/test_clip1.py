"""Unit tests for home/dot_local/lib/clip1.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

MODULE_PATH = Path(__file__).resolve().parents[1] / "home" / "dot_local" / "lib" / "clip1.py"


def load_module():
    spec = importlib.util.spec_from_file_location("clip1", MODULE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


clip1 = load_module()


class ParseArgsTests(unittest.TestCase):
    def test_defaults(self) -> None:
        cfg = clip1.parse_args([])
        self.assertFalse(cfg.no_space)
        self.assertFalse(cfg.force_clipboard)
        self.assertFalse(cfg.no_copy)
        self.assertFalse(cfg.show_help)
        self.assertEqual(cfg.positional, ())

    def test_aliases(self) -> None:
        for flag in ("-n", "--no-space", "-NoSpace", "-nospace"):
            self.assertTrue(clip1.parse_args([flag]).no_space, flag)
        for flag in ("-c", "--clipboard", "-Clipboard", "-clipboard"):
            self.assertTrue(clip1.parse_args([flag]).force_clipboard, flag)
        for flag in ("--no-copy", "-NoCopy", "-nocopy"):
            self.assertTrue(clip1.parse_args([flag]).no_copy, flag)
        for flag in ("-h", "--help", "-Help", "-help"):
            self.assertTrue(clip1.parse_args([flag]).show_help, flag)

    def test_double_dash_and_positional_stop_option_parsing(self) -> None:
        self.assertEqual(clip1.parse_args(["--", "-n", "text"]).positional, ("-n", "text"))
        cfg = clip1.parse_args(["hello", "--no-copy"])
        self.assertFalse(cfg.no_copy)
        self.assertEqual(cfg.positional, ("hello", "--no-copy"))

    def test_unknown_option_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown option: --wat"):
            clip1.parse_args(["--wat"])

    def test_clipboard_conflict_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "--clipboard cannot be combined with positional text"):
            clip1.parse_args(["--clipboard", "hello"])


class FlattenTextTests(unittest.TestCase):
    def test_flattens_continuations_and_preserves_internal_spaces(self) -> None:
        raw = '  chezmoi apply \\\r\n    --verbose \\\n    --message "hello   world" `\n    --dry-run  \n'
        self.assertEqual(
            clip1.flatten_text(raw, no_space=False),
            'chezmoi apply --verbose --message "hello   world" --dry-run',
        )

    def test_no_space_joins_urls_and_windows_paths(self) -> None:
        self.assertEqual(
            clip1.flatten_text("  https://github.com/jchidley/dot\n  files/blob/main/README.md\n", no_space=True),
            "https://github.com/jchidley/dotfiles/blob/main/README.md",
        )
        self.assertEqual(
            clip1.flatten_text("  C:\\Users\\\n  jackc\\git\\dotfiles\n", no_space=True),
            "C:\\Users\\jackc\\git\\dotfiles",
        )

    def test_empty_and_whitespace_only(self) -> None:
        self.assertEqual(clip1.flatten_text("", no_space=False), "")
        self.assertEqual(clip1.flatten_text("  \r\n\t\n ", no_space=False), "")


class RunClip1Tests(unittest.TestCase):
    def test_source_precedence(self) -> None:
        writes: list[str] = []

        # --clipboard overrides positional/stdin
        out = clip1.run_clip1(
            clip1.parse_args(["--clipboard"]),
            read_clipboard=lambda: "from\nclip",
            write_clipboard=writes.append,
            read_stdin=lambda: "from stdin",
            stdin_is_tty=False,
        )
        self.assertEqual(out, "from clip")
        self.assertEqual(writes, ["from clip"])

        # positional overrides stdin and clipboard
        out = clip1.run_clip1(
            clip1.parse_args(["from", "args"]),
            read_clipboard=lambda: "from clip",
            write_clipboard=writes.append,
            read_stdin=lambda: "from stdin",
            stdin_is_tty=False,
        )
        self.assertEqual(out, "from args")

        # redirected stdin overrides clipboard
        out = clip1.run_clip1(
            clip1.parse_args(["--no-copy"]),
            read_clipboard=lambda: "from clip",
            write_clipboard=writes.append,
            read_stdin=lambda: "from\nstdin",
            stdin_is_tty=False,
        )
        self.assertEqual(out, "from stdin")
        self.assertEqual(writes, ["from clip", "from args"])

        # tty with no args reads clipboard
        out = clip1.run_clip1(
            clip1.parse_args(["--no-copy"]),
            read_clipboard=lambda: "tty\nclip",
            write_clipboard=writes.append,
            read_stdin=lambda: "unused",
            stdin_is_tty=True,
        )
        self.assertEqual(out, "tty clip")

    def test_empty_input_does_not_overwrite_clipboard(self) -> None:
        writes: list[str] = []
        with self.assertRaisesRegex(ValueError, "input is empty"):
            clip1.run_clip1(
                clip1.parse_args([]),
                read_clipboard=lambda: "keep",
                write_clipboard=writes.append,
                read_stdin=lambda: "   \n\t\r\n  ",
                stdin_is_tty=False,
            )
        self.assertEqual(writes, [])


if __name__ == "__main__":
    unittest.main()
