"""Tests for native Windows Herdr config and chezmoi OS gating."""

from __future__ import annotations

from pathlib import Path
import sys
import tomllib
import unittest

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _helpers import ChezmoiFixture  # noqa: E402

RELATIVE_TARGET = Path("AppData/Roaming/herdr/config.toml")


class HerdrConfigTests(unittest.TestCase):
    def _write_target(self, fixture: ChezmoiFixture, contents: str) -> Path:
        target = fixture.home / RELATIVE_TARGET
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8", newline="") as handle:
            handle.write(contents)
        return target

    def _read_target(self, target: Path) -> str:
        with target.open("r", encoding="utf-8", newline="") as handle:
            return handle.read()

    def test_windows_apply_creates_herdr_config_on_fresh_home(self) -> None:
        with ChezmoiFixture("windows", prefix="herdr-config-") as fixture:
            target = fixture.home / RELATIVE_TARGET
            result = fixture.chezmoi(["apply", "--parent-dirs", target], include_home_dir=False, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(tomllib.loads(self._read_target(target)), {"terminal": {"kitty_graphics": False}})

    def test_windows_apply_overrides_enabled_value_and_preserves_others(self) -> None:
        with ChezmoiFixture("windows", prefix="herdr-config-") as fixture:
            target = self._write_target(
                fixture,
                'onboarding = false\n[terminal]\nkitty_graphics = true\nother_setting = 42\n'
                '\n[theme]\nname = "gruvbox"\n',
            )
            result = fixture.chezmoi(["apply", "--parent-dirs", target], include_home_dir=False, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                tomllib.loads(self._read_target(target)),
                {
                    "onboarding": False,
                    "terminal": {"kitty_graphics": False, "other_setting": 42},
                    "theme": {"name": "gruvbox"},
                },
            )

    def test_windows_apply_leaves_compliant_config_byte_for_byte_unchanged(self) -> None:
        with ChezmoiFixture("windows", prefix="herdr-config-") as fixture:
            original = "# Local settings\r\n[terminal]\r\nkitty_graphics=false # workaround\r\n"
            target = self._write_target(fixture, original)
            result = fixture.chezmoi(["apply", "--parent-dirs", target], include_home_dir=False, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self._read_target(target), original)

    def test_windows_apply_fails_rather_than_overwriting_malformed_toml(self) -> None:
        with ChezmoiFixture("windows", prefix="herdr-config-") as fixture:
            original = "[terminal\nkitty_graphics = true\n"
            target = self._write_target(fixture, original)
            result = fixture.chezmoi(["apply", "--parent-dirs", target], include_home_dir=False, check=False)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertRegex(result.stderr, r"fromToml")
            self.assertEqual(self._read_target(target), original)

    def test_linux_does_not_manage_native_windows_herdr_config(self) -> None:
        with ChezmoiFixture("linux", prefix="herdr-config-") as fixture:
            result = fixture.chezmoi(["managed", "--include=files"], include_home_dir=False)
            files = result.stdout.replace("\\", "/").splitlines()
            self.assertIn(".config/herdr/config.toml", files)
            self.assertNotIn(RELATIVE_TARGET.as_posix(), files)

    def test_windows_excludes_linux_only_dotfiles_and_source_only_icons(self) -> None:
        with ChezmoiFixture("windows", prefix="herdr-config-") as fixture:
            result = fixture.chezmoi(["managed", "--include=files"], include_home_dir=False)
            files = result.stdout.replace("\\", "/").splitlines()
            for expected in (
                "AppData/Roaming/herdr/config.toml",
                "AppData/Local/dotfiles/icons/debian-official-swirl.png",
                "AppData/Local/dotfiles/icons/herdr-logo.png",
                "AppData/Roaming/helix/languages.toml",
            ):
                self.assertIn(expected, files, f"expected Windows to manage {expected}")
            for excluded in (
                ".bashrc",
                ".bashrc_custom",
                ".bashrc_debian",
                ".tmux.conf",
                ".config/herdr/config.toml",
                ".gnupg/gpg-agent.conf",
                ".local/lib/credential-login.sh",
                ".local/bin/winapp",
                "AppData/Local/dotfiles/icons/README.md",
                "AppData/Local/dotfiles/icons/openlogo-nd.svg",
            ):
                self.assertNotIn(excluded, files, f"expected Windows to ignore {excluded}")


if __name__ == "__main__":
    unittest.main()
