"""Tests for home/dot_codex/private_config.toml.tmpl rendering."""

from __future__ import annotations

from pathlib import Path
import sys
import tomllib
import unittest

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _helpers import ChezmoiFixture, REPO_ROOT  # noqa: E402

TEMPLATE = REPO_ROOT / "home" / "dot_codex" / "private_config.toml.tmpl"


class CodexConfigTests(unittest.TestCase):
    def test_renders_and_preserves_machine_local_state(self) -> None:
        for os_name in ("linux", "windows"):
            with self.subTest(os=os_name):
                with ChezmoiFixture(os_name, prefix="codex-config-") as fixture:

                    def render_raw() -> str:
                        return fixture.chezmoi(
                            ["execute-template", "--file", TEMPLATE]
                        ).stdout

                    fresh = tomllib.loads(render_raw())
                    self.assertEqual(
                        fresh,
                        {
                            "model": "gpt-6.2-sol",
                            "model_reasoning_effort": "high",
                            "features": {"hooks": True},
                        },
                    )

                    config_path = fixture.home / ".codex" / "config.toml"
                    config_path.parent.mkdir(parents=True, exist_ok=True)
                    lines = [
                        'model = "obsolete-model"',
                        'model_reasoning_effort = "low"',
                        'unmanaged_extra = "drop-me"',
                        "",
                        '[projects."/home/jack/git/dotfiles"]',
                        'trust_level = "trusted"',
                        "",
                        "[tui]",
                        "screen_reader_detection_done = true",
                        "",
                        "[tui.model_availability_nux]",
                        "gpt-6-astra = 4",
                        "",
                        "[features]",
                        "hooks = false",
                        "custom_flag = true",
                        "",
                        '[hooks.state."/home/jack/.codex/hooks.json:session_start:0:0"]',
                        'trusted_hash = "sha256:abc"',
                        "enabled = false",
                    ]
                    if os_name == "windows":
                        lines.extend(
                            [
                                "",
                                "[windows]",
                                'sandbox = "elevated"',
                                "",
                                "[mcp_servers.solidcraft]",
                                r"command = 'C:\Local Tools\solidcraft-cli.exe'",
                                'args = ["mcp"]',
                            ]
                        )
                    lines.append("")
                    config_path.write_text("\n".join(lines), encoding="utf-8")

                    reconciled_raw = render_raw()
                    reconciled = tomllib.loads(reconciled_raw)
                    expected: dict[str, object] = {
                        "model": "gpt-6.2-sol",
                        "model_reasoning_effort": "high",
                        "features": {"hooks": True, "custom_flag": True},
                        "projects": {"/home/jack/git/dotfiles": {"trust_level": "trusted"}},
                        "tui": {
                            "screen_reader_detection_done": True,
                            "model_availability_nux": {"gpt-6-astra": 4},
                        },
                        "hooks": {
                            "state": {
                                "/home/jack/.codex/hooks.json:session_start:0:0": {
                                    "trusted_hash": "sha256:abc",
                                    "enabled": False,
                                }
                            }
                        },
                    }
                    if os_name == "windows":
                        expected["windows"] = {"sandbox": "elevated"}
                        expected["mcp_servers"] = {
                            "solidcraft": {
                                "command": r"C:\Local Tools\solidcraft-cli.exe",
                                "args": ["mcp"],
                            }
                        }
                    self.assertEqual(reconciled, expected)

                    # Idempotence: rendering after writing the reconciled file produces identical output.
                    config_path.write_text(reconciled_raw, encoding="utf-8")
                    self.assertEqual(render_raw(), reconciled_raw)


if __name__ == "__main__":
    unittest.main()
