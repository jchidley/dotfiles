"""Unit tests for home/dot_local/lib/clip1.py."""

from __future__ import annotations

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
    rendered_launcher,
    render_chezmoiignore,
    resolve_uv,
    run_pwsh,
    uv_env_overrides,
    write_executable,
)

clip1 = load_lib("clip1")
BASH_SCRIPT = rendered_launcher("clip1")
C1_SYMLINK = REPO_ROOT / "home" / "dot_local" / "bin" / "symlink_c1"
PS_CLIP1_SCRIPT = rendered_launcher("clip1.ps1")
PS_C1_SCRIPT = PS_CLIP1_SCRIPT.with_name("c1.ps1")
PYTHON_CORE = REPO_ROOT / "home" / "dot_local" / "lib" / "clip1.py"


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


class Clip1LauncherTests(unittest.TestCase):
    def _create_bash_fixture(
        self,
        *,
        wsl: bool = False,
        clipboard_initial: str = "",
    ) -> tuple[tempfile.TemporaryDirectory[str], Path, Path, Path, Path]:
        tmpdir = tempfile.TemporaryDirectory(prefix="clip1-test-")
        home = Path(tmpdir.name)
        bin_dir = home / "bin"
        clip_file = home / "clipboard.txt"
        write_count_file = home / "write-count.txt"
        bin_dir.mkdir()
        clip_file.write_text(clipboard_initial, encoding="utf-8")
        write_count_file.write_text("0", encoding="utf-8")

        if wsl:
            win_clip = home / "git/agent-skills/skills/windows-env/win-clipboard"
            write_executable(
                win_clip,
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                'case "${1:-get}" in\n'
                '  get) cat "$CLIP_FILE" ;;\n'
                "  set)\n"
                '    cat > "$CLIP_FILE"\n'
                '    count=$(cat "$WRITE_COUNT_FILE")\n'
                '    printf \'%s\' "$((count + 1))" > "$WRITE_COUNT_FILE"\n'
                "    ;;\n"
                "  *) exit 1 ;;\n"
                "esac\n",
            )
        else:
            write_executable(
                bin_dir / "xclip",
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                'for arg in "$@"; do\n'
                "  if [[ $arg == -o ]]; then\n"
                '    cat "$CLIP_FILE"\n'
                "    exit 0\n"
                "  fi\n"
                "  if [[ $arg == -i ]]; then\n"
                '    cat > "$CLIP_FILE"\n'
                '    count=$(cat "$WRITE_COUNT_FILE")\n'
                '    printf \'%s\' "$((count + 1))" > "$WRITE_COUNT_FILE"\n'
                "    exit 0\n"
                "  fi\n"
                "done\n"
                "exit 1\n",
            )
        return tmpdir, home, bin_dir, clip_file, write_count_file

    def _run_bash(
        self,
        home: Path,
        bin_dir: Path,
        clip_file: Path,
        write_count_file: Path,
        args: list[str],
        *,
        input_text: str | None = None,
        env_overrides: dict[str, str] | None = None,
        cwd: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        env = {
            **uv_env_overrides(),
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "HOME": str(home),
            "CLIP1_UV": resolve_uv(),
            "CLIP_FILE": str(clip_file),
            "WRITE_COUNT_FILE": str(write_count_file),
            "WSL_DISTRO_NAME": "",
            "WSL_INTEROP": "",
            "WAYLAND_DISPLAY": "",
        }
        if env_overrides:
            env.update(env_overrides)
        return subprocess.run(
            ["/bin/bash", str(BASH_SCRIPT), *args],
            cwd=cwd,
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )

    def test_symlink_lf_and_chezmoiignore_gating(self) -> None:
        self.assertEqual(C1_SYMLINK.read_text(encoding="utf-8").strip(), "clip1")
        raw_bash = BASH_SCRIPT.read_bytes().decode("utf-8")
        self.assertTrue(raw_bash.startswith("#!/usr/bin/env bash\n"))
        self.assertNotIn("\r", raw_bash, "executable_clip1 must not contain CR bytes")
        self.assertNotIn("\r", PYTHON_CORE.read_bytes().decode("utf-8"), "clip1.py must not contain CR bytes")
        expected_flags = "--no-project --no-config --offline --python 3 -- python"
        self.assertEqual(raw_bash.count(expected_flags), 1)
        raw_ps = PS_CLIP1_SCRIPT.read_bytes().decode("utf-8")
        self.assertEqual(raw_ps.count(expected_flags), 2)

        linux = render_chezmoiignore("linux")
        windows = render_chezmoiignore("windows")
        targets = {
            ".local/bin/clip1",
            ".local/bin/c1",
            ".local/bin/clip1.ps1",
            ".local/bin/c1.ps1",
            ".local/lib/clip1.py",
        }
        self.assertEqual(
            [line for line in linux if line in targets],
            [".local/bin/clip1.ps1", ".local/bin/c1.ps1"],
        )
        self.assertEqual(
            [line for line in windows if line in targets],
            [".local/bin/clip1", ".local/bin/c1"],
        )

    @unittest.skipUnless(IS_LINUX, "Bash clip1 tests run on Linux")
    def test_bash_flattens_continuations_and_preserves_internal_spaces(self) -> None:
        tmpdir, home, bin_dir, clip_file, write_count = self._create_bash_fixture()
        try:
            raw = '  chezmoi apply \\\r\n    --verbose \\\n    --message "hello   world" `\n    --dry-run  \n'
            result = self._run_bash(home, bin_dir, clip_file, write_count, [], input_text=raw)
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = 'chezmoi apply --verbose --message "hello   world" --dry-run'
            self.assertEqual(result.stdout, expected + "\n")
            # Clipboard must NOT receive a trailing newline.
            self.assertEqual(clip_file.read_text(encoding="utf-8"), expected)
            self.assertEqual(write_count.read_text(encoding="utf-8"), "1")
        finally:
            tmpdir.cleanup()

    @unittest.skipUnless(IS_LINUX, "Bash clip1 tests run on Linux")
    def test_bash_no_space_joins_urls_and_windows_paths(self) -> None:
        tmpdir, home, bin_dir, clip_file, write_count = self._create_bash_fixture()
        try:
            url_result = self._run_bash(
                home,
                bin_dir,
                clip_file,
                write_count,
                ["-n", "--no-copy"],
                input_text="  https://github.com/jchidley/dot\n  files/blob/main/README.md\n",
            )
            self.assertEqual(url_result.returncode, 0, url_result.stderr)
            self.assertEqual(url_result.stdout, "https://github.com/jchidley/dotfiles/blob/main/README.md\n")
            self.assertEqual(write_count.read_text(encoding="utf-8"), "0")

            path_result = self._run_bash(
                home,
                bin_dir,
                clip_file,
                write_count,
                ["--no-space", "--no-copy"],
                input_text="  C:\\Users\\\n  jackc\\git\\dotfiles\n",
            )
            self.assertEqual(path_result.returncode, 0, path_result.stderr)
            self.assertEqual(path_result.stdout, "C:\\Users\\jackc\\git\\dotfiles\n")
        finally:
            tmpdir.cleanup()

    @unittest.skipUnless(IS_LINUX, "Bash clip1 tests run on Linux")
    def test_bash_clipboard_reads_wsl_win_clipboard_when_stdin_redirected(self) -> None:
        tmpdir, home, bin_dir, clip_file, write_count = self._create_bash_fixture(
            wsl=True,
            clipboard_initial="  git status\r\n    --short\r\n",
        )
        try:
            result = self._run_bash(
                home,
                bin_dir,
                clip_file,
                write_count,
                ["--clipboard", "--no-copy"],
                input_text="ignored stdin\n",
                env_overrides={"WSL_DISTRO_NAME": "Debian4"},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "git status --short\n")
            self.assertEqual(write_count.read_text(encoding="utf-8"), "0")
        finally:
            tmpdir.cleanup()

    @unittest.skipUnless(IS_LINUX, "Bash clip1 tests run on Linux")
    def test_bash_rejects_empty_input_without_clobbering_clipboard(self) -> None:
        tmpdir, home, bin_dir, clip_file, write_count = self._create_bash_fixture(
            clipboard_initial="keep-me"
        )
        try:
            result = self._run_bash(
                home, bin_dir, clip_file, write_count, [], input_text="   \n\t\r\n  "
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("input is empty", result.stderr)
            self.assertEqual(clip_file.read_text(encoding="utf-8"), "keep-me")
            self.assertEqual(write_count.read_text(encoding="utf-8"), "0")
        finally:
            tmpdir.cleanup()

    @unittest.skipUnless(IS_LINUX, "Bash clip1 tests run on Linux")
    def test_bash_ignores_cwd_python_version_uv_toml_and_uv_python_env(self) -> None:
        tmpdir, home, bin_dir, clip_file, write_count = self._create_bash_fixture()
        try:
            workdir = home / "pinned-repo"
            workdir.mkdir()
            (workdir / ".python-version").write_text("3.99\n", encoding="utf-8")
            (workdir / "uv.toml").write_text('python-preference = "only-system"\n', encoding="utf-8")
            result = self._run_bash(
                home,
                bin_dir,
                clip_file,
                write_count,
                ["--no-copy"],
                input_text="hello\nworld\n",
                env_overrides={"UV_PYTHON": "3.99"},
                cwd=workdir,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "hello world\n")
        finally:
            tmpdir.cleanup()

    @unittest.skipUnless(IS_WINDOWS, "PowerShell 7 clip1 tests run on Windows")
    def test_powershell_ignores_cwd_python_version_uv_toml_and_uv_python_env(self) -> None:
        import os

        ps_check = run_pwsh(["-Command", "$PSVersionTable.PSVersion.Major"])
        if ps_check.returncode != 0:
            self.skipTest("pwsh.exe unavailable")
        with tempfile.TemporaryDirectory(prefix="clip1-ps-pyver-") as tmpdir:
            workdir = Path(tmpdir)
            (workdir / ".python-version").write_text("3.99\n", encoding="utf-8")
            (workdir / "uv.toml").write_text('python-preference = "only-system"\n', encoding="utf-8")
            env = {**os.environ, "CLIP1_UV": resolve_uv(), "UV_PYTHON": "3.99"}
            clip1_win = str(PS_CLIP1_SCRIPT)
            workdir_win = str(workdir)
            result = run_pwsh(
                [
                    "-Command",
                    "$ErrorActionPreference = 'Stop'\n"
                    f"Set-Location -LiteralPath '{workdir_win}'\n"
                    f'"hello`nworld" | & \'{clip1_win}\' --no-copy',
                ],
                env=env,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "hello world")

    @unittest.skipUnless(IS_WINDOWS, "PowerShell 7 clip1 tests run on Windows")
    def test_powershell_clip1_and_c1_parse_and_flatten_identically(self) -> None:
        import os

        ps_check = run_pwsh(["-Command", "$PSVersionTable.PSVersion.Major"])
        if ps_check.returncode != 0:
            self.skipTest("pwsh.exe unavailable")
        env = {**os.environ, "CLIP1_UV": resolve_uv()}
        clip1_win = str(PS_CLIP1_SCRIPT)
        c1_win = str(PS_C1_SCRIPT)

        parse_result = run_pwsh(
            [
                "-Command",
                f"$ErrorActionPreference = 'Stop'\n"
                f"$files = @('{clip1_win}', '{c1_win}');\n"
                f"foreach ($f in $files) {{\n"
                f"  $tokens = $null; $errors = $null\n"
                f"  $null = [System.Management.Automation.Language.Parser]::ParseFile($f, [ref]$tokens, [ref]$errors)\n"
                f'  if ($errors.Count -gt 0) {{ throw "Parse error in $($f): $($errors[0].Message)" }}\n'
                f"}}\n"
                f"Write-Output 'PARSE_OK'",
            ],
            env=env,
        )
        self.assertEqual(parse_result.returncode, 0, parse_result.stderr)
        self.assertEqual(parse_result.stdout.strip(), "PARSE_OK")

        cmd_result = run_pwsh(
            [
                "-Command",
                "$ErrorActionPreference = 'Stop'\n"
                '$text = "  chezmoi apply \\`r`n    --verbose \\`n    --message `"hello   world`" ```n    --dry-run  "\n'
                f"$text | & '{c1_win}' --no-copy",
            ],
            env=env,
        )
        self.assertEqual(cmd_result.returncode, 0, cmd_result.stderr)
        self.assertEqual(cmd_result.stdout.strip(), 'chezmoi apply --verbose --message "hello   world" --dry-run')

        url_result = run_pwsh(
            [
                "-Command",
                "$ErrorActionPreference = 'Stop'\n"
                f'"  https://github.com/jchidley/dot`n  files/blob/main/README.md" | & \'{clip1_win}\' -n --no-copy',
            ],
            env=env,
        )
        self.assertEqual(url_result.returncode, 0, url_result.stderr)
        self.assertEqual(url_result.stdout.strip(), "https://github.com/jchidley/dotfiles/blob/main/README.md")

        path_result = run_pwsh(
            [
                "-Command",
                "$ErrorActionPreference = 'Stop'\n"
                f'"  C:\\Users\\`n  jackc\\git\\dotfiles" | & \'{clip1_win}\' --no-space --no-copy',
            ],
            env=env,
        )
        self.assertEqual(path_result.returncode, 0, path_result.stderr)
        self.assertEqual(path_result.stdout.strip(), r"C:\Users\jackc\git\dotfiles")

        empty_result = run_pwsh(
            [
                "-Command",
                "$ErrorActionPreference = 'Stop'\n"
                f'"   `n  " | & \'{clip1_win}\' --no-copy',
            ],
            env=env,
        )
        self.assertEqual(empty_result.returncode, 1)
        self.assertIn("input is empty", empty_result.stderr)


if __name__ == "__main__":
    unittest.main()
