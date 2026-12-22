"""Tests for home/private_dot_pi/agent/private_settings.json.tmpl rendering."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
import sys
import unittest

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _helpers import ChezmoiFixture, REPO_ROOT  # noqa: E402

TEMPLATE = REPO_ROOT / "home" / "private_dot_pi" / "agent" / "private_settings.json.tmpl"


class PiSettingsTests(unittest.TestCase):
    def test_renders_and_preserves_runtime_state_and_selected_skills(self) -> None:
        for os_name in ("linux", "windows"):
            with self.subTest(os=os_name):
                with ChezmoiFixture(os_name, prefix="pi-settings-") as fixture:

                    def render() -> dict[str, object]:
                        raw = fixture.chezmoi(
                            ["execute-template", "--file", TEMPLATE]
                        ).stdout
                        return json.loads(raw)

                    fresh = render()
                    self.assertEqual(fresh["defaultProvider"], "openai")
                    self.assertEqual(fresh["defaultModel"], "gpt-6.3-astra")
                    self.assertEqual(fresh["modelThinkingLevels"], {"openai/gpt-6.3-astra": "medium"})
                    self.assertEqual(fresh["defaultThinkingLevel"], "high")
                    self.assertNotIn("lastChangelogVersion", fresh)
                    self.assertEqual(fresh["enabledModels"], ["openai/gpt-6.3-astra", "openai/gpt-6.2-sol"])
                    self.assertEqual(
                        fresh["defaultTools"],
                        ["read", "powershell", "edit", "write", "codemode"]
                        if os_name == "windows"
                        else ["+codemode"],
                    )
                    if os_name == "windows":
                        self.assertNotIn("shellCommandPrefix", fresh)
                    elif sys.platform.startswith("linux"):
                        local = fixture.home / ".local" / "bin"
                        private = fixture.home / ".local/share/pi-node/current/bin"
                        for directory in (local, private):
                            directory.mkdir(parents=True, exist_ok=True)
                            (directory / "node").touch(mode=0o755)
                        result = subprocess.run(
                            ["bash", "-c", fresh["shellCommandPrefix"] + "\ncommand -v node"],
                            env={"HOME": str(fixture.home), "PATH": f"{private}:/usr/bin:/bin"},
                            capture_output=True, text=True, check=True,
                        )
                        self.assertEqual(result.stdout.strip(), str(local / "node"))
                    self.assertIs(fresh["compaction"]["enabled"], True)
                    self.assertEqual(fresh["theme"], "system")
                    self.assertIs(fresh["terminal"]["showTerminalProgress"], True)
                    self.assertIs(fresh["hideThinkingBlock"], True)
                    self.assertIs(fresh["fullscreenCopyOnSelect"], True)
                    self.assertNotIn("deviceId", fresh)
                    self.assertNotIn("extensionChangelogVersions", fresh)
                    self.assertEqual(
                        fresh["skills"],
                        ["../../git/agent-skills/.agents/skills/typesafe-ai/SKILL.md"],
                    )
                    self.assertEqual(
                        fresh["packages"][1:],
                        [
                            "git:github.com/giuseppecrj/pi-herdr-agents@main",
                            "npm:pi-copy-message",
                        ],
                    )
                    self.assertEqual(fresh["packages"][0]["source"], "../../git/agent-skills")
                    self.assertEqual(
                        fresh["packages"][0]["skills"],
                        [
                            "!**/*",
                            "+skills/browser-tools",
                            "+skills/github-api",
                            "+skills/project-portfolio",
                            "+skills/sharpen",
                            "+skills/summary",
                            "+skills/test-audit",
                            "+skills/web-search",
                            "+skills/windows-env",
                        ],
                    )
                    self.assertNotIn(
                        "extensions",
                        fresh["packages"][0],
                        "fresh installs need package UV enforcement",
                    )

                    settings = fixture.home / ".pi" / "agent" / "settings.json"
                    settings.parent.mkdir(parents=True, exist_ok=True)
                    device_id = "00000000-0000-4000-8000-000000000001"
                    last_changelog_version = "1.8.0"
                    extension_changelog_versions = {
                        '{"source":"npm:pi-copy-message","scope":"user"}': "4.0.19"
                    }
                    local = [
                        {
                            "source": str(fixture.home / "git" / "mattpocock-skills"),
                            "skills": ["!**/*", "+skills/engineering/tdd"],
                            "extensions": [],
                        },
                        {
                            "source": str(fixture.home / "git" / "pstack"),
                            "skills": ["!**/*", "+skills/architect"],
                            "prompts": [],
                        },
                    ]
                    settings.write_text(
                        json.dumps(
                            {
                                "deviceId": device_id,
                                "lastChangelogVersion": last_changelog_version,
                                "extensionChangelogVersions": extension_changelog_versions,
                                "defaultProvider": "obsolete",
                                "extraRuntimeField": "not-managed",
                                "packages": [
                                    local[0],
                                    "npm:pi-warden",
                                    "npm:pi-typesafe",
                                    local[1],
                                    {
                                        "source": str(fixture.home / "other" / "git" / "pstack"),
                                        "skills": ["+skills/architect"],
                                    },
                                ],
                            }
                        ),
                        encoding="utf-8",
                    )

                    reconciled = render()
                    self.assertEqual(
                        reconciled,
                        {
                            **fresh,
                            "deviceId": device_id,
                            "lastChangelogVersion": last_changelog_version,
                            "extensionChangelogVersions": extension_changelog_versions,
                            "packages": [*fresh["packages"], *local],
                        },
                    )
                    settings.write_text(json.dumps(reconciled), encoding="utf-8")
                    self.assertEqual(render(), reconciled)

                    base = fixture.home / ".pi" / "agent" / "lib" / "base-harness"
                    (base / "extensions" / "uv").mkdir(parents=True)
                    (base / "extensions" / "uv" / "index.ts").write_text("", encoding="utf-8")
                    self.assertNotIn("extensions", render()["packages"][0])

                    (base / "skills" / "codex-status").mkdir(parents=True)
                    (base / "prompts").mkdir(parents=True)
                    (base / "prompts" / "research.md").write_text("", encoding="utf-8")
                    split = render()
                    self.assertEqual(split["packages"][0]["extensions"], [])
                    self.assertIn("lib/base-harness/extensions/uv", split["extensions"])
                    self.assertEqual(split["prompts"], ["lib/base-harness/prompts/research.md"])


if __name__ == "__main__":
    unittest.main()
