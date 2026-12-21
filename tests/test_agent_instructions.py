"""Tests for global agent instructions and chezmoi entrypoint deployment."""

from __future__ import annotations

from pathlib import Path
import re
import sys
import unittest

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _helpers import ChezmoiFixture, IS_WINDOWS, REPO_ROOT  # noqa: E402

HOME_AGENTS_SOURCE = REPO_ROOT / "home" / "AGENTS.md"


class AgentInstructionsTests(unittest.TestCase):
    def test_global_instructions_plain_static_markdown_under_cap(self) -> None:
        home_agents = HOME_AGENTS_SOURCE.read_text(encoding="utf-8")
        # Antigravity enforces a 24,000-byte per-file rule cap.
        self.assertLess(
            len(home_agents.encode("utf-8")),
            24_000,
            "global rules must stay under Antigravity 24 KB limit",
        )
        self.assertNotRegex(
            home_agents,
            r"\{\{|\}\}",
            "home/AGENTS.md must remain plain Markdown without template syntax",
        )

    def test_global_instructions_name_tools_and_credential_entrypoints(self) -> None:
        home_agents = HOME_AGENTS_SOURCE.read_text(encoding="utf-8")
        for reference in (
            r"C:\tools",
            "pwsh.exe",
            "~/.config/ak/vault.conf",
            "~/git/agent-skills/skills/windows-env/ak-get",
            "Get-AkSecret.ps1",
        ):
            self.assertIn(reference, home_agents, f"missing reference: {reference}")

    def test_root_instructions_link_to_wsl_backup_component_instructions(self) -> None:
        root = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        match = re.search(r"\[[^\]]+\]\((scripts/wsl-backup/AGENTS\.md)\)", root)
        self.assertIsNotNone(match, "missing Markdown link to the WSL backup instructions")
        assert match is not None
        target = REPO_ROOT / match.group(1)
        self.assertTrue(target.read_text(encoding="utf-8").strip(), "empty component instructions")

    def test_chezmoi_deploys_home_agents_and_excludes_repo_only_files(self) -> None:
        for os_name in ("linux", "windows"):
            with self.subTest(os=os_name):
                with ChezmoiFixture(os_name, prefix="agent-instructions-") as fixture:
                    managed = [
                        line
                        for line in fixture.chezmoi(
                            ["managed", "--include=files"], include_home_dir=False
                        )
                        .stdout.replace("\\", "/")
                        .splitlines()
                        if line
                    ]
                    self.assertIn("AGENTS.md", managed, "AGENTS.md must be managed via .chezmoiroot")
                    for repo_only in (".chezmoiroot", "README.md", "scripts", "docs", "specs", "tests"):
                        self.assertFalse(
                            any(entry == repo_only or entry.startswith(f"{repo_only}/") for entry in managed),
                            f"repository-only path {repo_only} must not be managed",
                        )

                    deployed = fixture.home / "AGENTS.md"
                    fixture.chezmoi(["apply", "--", deployed], include_home_dir=False)
                    self.assertEqual(
                        deployed.read_text(encoding="utf-8"),
                        HOME_AGENTS_SOURCE.read_text(encoding="utf-8"),
                    )

    def test_chezmoi_migrates_global_agent_entrypoints_to_one_live_agents_md(self) -> None:
        os_name = "windows" if IS_WINDOWS else "linux"
        with ChezmoiFixture(os_name, prefix="agent-instructions-") as fixture:
            canonical = fixture.home / "AGENTS.md"
            claude = fixture.home / ".claude" / "CLAUDE.md"
            link_paths = [
                fixture.home / ".codex" / "AGENTS.md",
                fixture.home / ".gemini" / "AGENTS.md",
                fixture.home / ".pi" / "agent" / "AGENTS.md",
            ]
            targets = [canonical, claude, *link_paths]

            for target in targets:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("Old standalone instructions.\n", encoding="utf-8")

            fixture.chezmoi(["apply", "--", *targets], include_home_dir=False)
            self.assertEqual(
                fixture.chezmoi(["status", "--", *targets], include_home_dir=False).stdout,
                "",
            )
            self.assertTrue(canonical.lstat().st_mode & 0o170000 == 0o100000)
            claude_lines = [
                line for line in claude.read_text(encoding="utf-8").strip().splitlines() if line
            ]
            self.assertEqual(len(claude_lines), 2, "Claude entrypoint must not duplicate the shared rules")
            self.assertRegex(
                claude_lines[0],
                re.compile(r"read and follow `AGENTS\.md` at the repository root", re.IGNORECASE),
            )
            self.assertEqual(claude_lines[1], "@~/AGENTS.md")

            updated = "# Updated canonical instructions\n"
            canonical.write_text(updated, encoding="utf-8")
            for link_path in link_paths:
                self.assertTrue(link_path.is_symlink(), str(link_path))
                self.assertEqual(link_path.resolve(strict=True), canonical.resolve(strict=True), str(link_path))
                self.assertEqual(link_path.read_text(encoding="utf-8"), updated, str(link_path))


if __name__ == "__main__":
    unittest.main()
