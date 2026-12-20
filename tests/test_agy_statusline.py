"""Unit tests for home/dot_local/lib/agy_statusline.py."""

from __future__ import annotations

from datetime import datetime, timezone
import importlib.util
from pathlib import Path
import sys
import unittest

MODULE_PATH = Path(__file__).resolve().parents[1] / "home" / "dot_local" / "lib" / "agy_statusline.py"


def load_module():
    spec = importlib.util.spec_from_file_location("agy_statusline", MODULE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


sl = load_module()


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
        self.assertEqual(line, "Gemini 4 Neon (High) | ctx 18% | 5h 82% (1h30m) | 7d 64% (2d1h, 7%/d vs 31%/d) | thinking")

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
        self.assertEqual(line, "Claude Sonnet 4.6 | ctx 42% | 5h 50% (30m) | 7d 25% (3d0h, 19%/d vs 8%/d) | running")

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
        self.assertEqual(line, "Gemini 4 Flash | ctx 5% | 5h 80% (1h15m) | 7d 30% (1d1h, 12%/d vs 29%/d) | idle")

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
        self.assertEqual(narrow, "Gemini | ctx 92% | 5h 25% | 7d 8% | idle")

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
        self.assertEqual(line, "Orchestrator (Neon) | ctx 34% | 5h 49% (2h59m) | 7d 78% (6d4h, 27%/d vs 13%/d) | idle")

        early = sl.format_status_line(
            {
                "model": {"display_name": "Gemini"},
                "quota": {"gemini-7d": {"remaining_fraction": 0.99, "reset_in_seconds": 7 * 86400 - 3600}},
            },
            color=False,
        )
        self.assertEqual(early, "Gemini | ctx -- | 5h -- | 7d 99% (6d23h) | idle")

        near_reset = sl.format_status_line(
            {
                "model": {"display_name": "Gemini"},
                "quota": {"gemini-7d": {"remaining_fraction": 0.1, "reset_in_seconds": 3 * 3600}},
            },
            color=False,
        )
        self.assertEqual(near_reset, "Gemini | ctx -- | 5h -- | 7d 10% (3h0m) | idle")

    def test_booleans_are_not_treated_as_numbers(self) -> None:
        line = sl.format_status_line(
            {
                "context_window": {"used_percentage": True},
                "quota": {"gemini-5h": {"remaining_fraction": True, "reset_in_seconds": False}},
            },
            color=False,
        )
        self.assertEqual(line, "unknown | ctx -- | 5h -- | 7d -- | idle")


if __name__ == "__main__":
    unittest.main()
