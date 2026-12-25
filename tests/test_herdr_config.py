"""Tests for native Windows Herdr config and chezmoi OS gating."""

from __future__ import annotations

from pathlib import Path
import re
import sys
import tomllib
import unittest

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _helpers import ChezmoiFixture, REPO_ROOT  # noqa: E402

RELATIVE_TARGET = Path("AppData/Roaming/herdr/config.toml")
RELATIVE_LINUX_MANIFEST = Path(".config/herdr/agent-detection/agy.toml")
RELATIVE_WINDOWS_MANIFEST = Path("AppData/Roaming/herdr/agent-detection/agy.toml")
MANIFEST_TEMPLATE = REPO_ROOT / "home" / ".chezmoitemplates" / "herdr" / "agy.toml"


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
            self.assertIn(RELATIVE_LINUX_MANIFEST.as_posix(), files)
            self.assertNotIn(RELATIVE_TARGET.as_posix(), files)
            self.assertNotIn(RELATIVE_WINDOWS_MANIFEST.as_posix(), files)

    def test_windows_excludes_linux_only_dotfiles_and_source_only_icons(self) -> None:
        with ChezmoiFixture("windows", prefix="herdr-config-") as fixture:
            result = fixture.chezmoi(["managed", "--include=files"], include_home_dir=False)
            files = result.stdout.replace("\\", "/").splitlines()
            for expected in (
                "AppData/Roaming/herdr/config.toml",
                RELATIVE_WINDOWS_MANIFEST.as_posix(),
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
                RELATIVE_LINUX_MANIFEST.as_posix(),
                ".gnupg/gpg-agent.conf",
                ".local/lib/credential-login.sh",
                ".local/bin/winapp",
                "AppData/Local/dotfiles/icons/README.md",
                "AppData/Local/dotfiles/icons/openlogo-nd.svg",
            ):
                self.assertNotIn(excluded, files, f"expected Windows to ignore {excluded}")

    def test_shared_agy_manifest_parses_and_widens_statusline_windows(self) -> None:
        raw = MANIFEST_TEMPLATE.read_bytes().decode("utf-8")
        self.assertNotIn("\r", raw)
        parsed = tomllib.loads(raw)
        self.assertEqual(parsed["id"], "agy")
        self.assertEqual(parsed["version"], "2026.10.05.2")
        rules = {rule["id"]: rule for rule in parsed["rules"]}
        self.assertEqual(rules["permission_prompt"]["state"], "blocked")
        self.assertEqual(rules["permission_prompt"]["region"], "bottom_non_empty_lines(5)")
        self.assertEqual(rules["question_prompt"]["state"], "blocked")
        self.assertEqual(rules["question_prompt"]["region"], "bottom_non_empty_lines(5)")
        self.assertEqual(rules["trust_prompt"]["state"], "blocked")
        self.assertEqual(rules["trust_prompt"]["region"], "bottom_non_empty_lines(12)")
        self.assertEqual(rules["statusline_tool_confirmation_blocked"]["state"], "blocked")
        self.assertEqual(rules["statusline_tool_confirmation_blocked"]["priority"], 265)
        self.assertEqual(rules["statusline_tool_confirmation_blocked"]["region"], "bottom_non_empty_lines(2)")
        self.assertIs(rules["statusline_tool_confirmation_blocked"]["visible_blocker"], True)
        self.assertEqual(rules["statusline_tool_confirmation_blocked"]["line_regex"], [r"\|\s+tool_use\s*$"])
        self.assertEqual(rules["esc_cancel_footer_working"]["state"], "working")
        self.assertEqual(rules["esc_cancel_footer_working"]["region"], "bottom_non_empty_lines(5)")
        self.assertEqual(rules["statusline_working"]["state"], "working")
        self.assertEqual(rules["statusline_working"]["priority"], 95)
        self.assertEqual(rules["statusline_working"]["region"], "bottom_non_empty_lines(2)")
        self.assertIs(rules["statusline_working"]["visible_working"], True)
        self.assertEqual(rules["statusline_working"]["line_regex"], [r"\|\s+working\s*$"])

        working_re = re.compile(rules["statusline_working"]["line_regex"][0])
        self.assertIsNotNone(working_re.search("~/git/repo | Orchestrator (Neon) | working"))
        self.assertIsNone(working_re.search("~/git/repo | Orchestrator (Neon) | tool_use"))
        self.assertIsNone(working_re.search("~/git/repo | Orchestrator (Neon) | initializing"))
        self.assertIsNone(working_re.search("~/git/repo | Orchestrator (Neon) | idle"))

        tool_use_re = re.compile(rules["statusline_tool_confirmation_blocked"]["line_regex"][0])
        self.assertIsNotNone(tool_use_re.search("~/git/repo | Orchestrator (Neon) | tool_use"))
        self.assertIsNone(tool_use_re.search("~/git/repo | Orchestrator (Neon) | working"))
        self.assertIsNone(tool_use_re.search("~/git/repo | Orchestrator (Neon) | initializing"))
        self.assertIsNone(tool_use_re.search("~/git/repo | Orchestrator (Neon) | idle"))

    def test_agy_manifest_structural_and_phase_classification_invariants(self) -> None:
        parsed = tomllib.loads(MANIFEST_TEMPLATE.read_bytes().decode("utf-8"))
        rules = parsed["rules"]
        ids = [rule["id"] for rule in rules]
        self.assertEqual(len(ids), len(set(ids)), "rule ids must be unique")

        priorities = [rule["priority"] for rule in rules]
        self.assertTrue(all(isinstance(p, int) and not isinstance(p, bool) for p in priorities))
        self.assertEqual(len(priorities), len(set(priorities)), "rule priorities must be unique")

        region_re = re.compile(r"^bottom_non_empty_lines\(([1-9][0-9]*)\)$")
        blocked_priorities: list[int] = []
        working_priorities: list[int] = []
        for rule in rules:
            region = rule["region"]
            self.assertTrue(
                region == "whole_recent" or region_re.match(region) is not None,
                f"invalid region in {rule['id']}: {region!r}",
            )
            if rule["state"] == "blocked":
                blocked_priorities.append(rule["priority"])
                self.assertIs(rule.get("visible_blocker"), True, rule["id"])
                self.assertNotIn("visible_working", rule, rule["id"])
            elif rule["state"] == "working":
                working_priorities.append(rule["priority"])
                self.assertIs(rule.get("visible_working"), True, rule["id"])
                self.assertNotIn("visible_blocker", rule, rule["id"])
            else:
                self.fail(f"unexpected state in {rule['id']}: {rule['state']!r}")

        self.assertTrue(blocked_priorities and working_priorities)
        self.assertGreater(min(blocked_priorities), max(working_priorities))

        statusline_rules = [
            (rule["id"], rule["state"], [re.compile(p) for p in rule["line_regex"]])
            for rule in rules
            if rule["id"].startswith("statusline_")
        ]
        phase_expectations = {
            "working": ("statusline_working", "working"),
            "tool_use": ("statusline_tool_confirmation_blocked", "blocked"),
            "initializing": None,
            "idle": None,
            "unknown": None,
        }
        for phase, expected in phase_expectations.items():
            line = f"~/git/repo | Orchestrator (Neon) | {phase}"
            matches = [
                (rule_id, state)
                for rule_id, state, patterns in statusline_rules
                if any(pat.search(line) for pat in patterns)
            ]
            if expected is None:
                self.assertEqual(matches, [], f"phase {phase!r} should not match statusline rules")
            else:
                self.assertEqual(matches, [expected], f"phase {phase!r} matched {matches!r}")

    def test_agy_manifest_applies_identically_on_linux_and_windows(self) -> None:
        expected = MANIFEST_TEMPLATE.read_bytes().decode("utf-8")
        with ChezmoiFixture("linux", prefix="herdr-manifest-linux-") as linux_fixture:
            linux_target = linux_fixture.home / RELATIVE_LINUX_MANIFEST
            linux_fixture.chezmoi(["apply", "--parent-dirs", linux_target], include_home_dir=False)
            linux_rendered = self._read_target(linux_target)
        with ChezmoiFixture("windows", prefix="herdr-manifest-win-") as win_fixture:
            win_target = win_fixture.home / RELATIVE_WINDOWS_MANIFEST
            win_fixture.chezmoi(["apply", "--parent-dirs", win_target], include_home_dir=False)
            win_rendered = self._read_target(win_target)
        self.assertEqual(linux_rendered, expected)
        self.assertEqual(win_rendered, expected)
        self.assertEqual(linux_rendered, win_rendered)


if __name__ == "__main__":
    unittest.main()
