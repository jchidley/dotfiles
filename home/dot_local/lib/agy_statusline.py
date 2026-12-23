"""Render the Antigravity CLI status line from JSON on stdin."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
import re
import sys
import time
from typing import Any

RESET = "\x1b[0m"
DIM = "\x1b[2m"
YELLOW = "\x1b[33m"
RED = "\x1b[31m"
WEEK_SECS = 7 * 86400

_WINDOW_5H_RE = re.compile(r"5h|five[_-]?hour", re.IGNORECASE)
_WINDOW_7D_RE = re.compile(r"7d|seven[_-]?day|week", re.IGNORECASE)
_CLAUDE_HINT_RE = re.compile(r"claude|sonnet|opus|haiku", re.IGNORECASE)
_CLAUDE_KEY_RE = re.compile(r"claude|sonnet|opus|haiku|anthropic", re.IGNORECASE)
_GEMINI_KEY_RE = re.compile(r"gemini", re.IGNORECASE)
_WIN_DRIVE_ABS_RE = re.compile(r"^[A-Za-z]:[\\/]")
_WIN_DRIVE_ROOT_RE = re.compile(r"^[A-Za-z]:[\\/]+$")


def _strip_trailing_seps(path: str) -> str:
    if not path:
        return ""
    if set(path) == {"/"}:
        return "/"
    if _WIN_DRIVE_ROOT_RE.match(path):
        return path[:3]
    stripped = path.rstrip("/\\")
    return stripped if stripped else path


def _is_windows_path(path: str) -> bool:
    return bool(_WIN_DRIVE_ABS_RE.match(path)) or path.startswith("\\\\")


def _split_windows_path(path: str) -> tuple[str, list[str]]:
    if path.startswith("\\\\"):
        return ("\\\\", [p for p in re.split(r"[\\/]+", path[2:]) if p])
    return (path[:2].casefold(), [p for p in re.split(r"[\\/]+", path[2:]) if p])


def extract_workspace_dir(payload: Any) -> str | None:
    if not isinstance(payload, dict):
        return None
    workspace = payload.get("workspace")
    candidates = (
        workspace.get("current_dir") if isinstance(workspace, dict) else None,
        payload.get("cwd"),
    )
    for candidate in candidates:
        if isinstance(candidate, str):
            cleaned = candidate.replace("\r", "").replace("\n", "").strip()
            if cleaned:
                return cleaned
    return None


def format_directory(raw_path: Any, *, home: str | None = None) -> str | None:
    if not isinstance(raw_path, str):
        return None
    text = raw_path.replace("\r", "").replace("\n", "").strip()
    if not text:
        return None
    display_path = _strip_trailing_seps(text)
    home_str = os.path.expanduser("~") if home is None else (home if isinstance(home, str) else "")
    home_clean = _strip_trailing_seps(home_str.replace("\r", "").replace("\n", "").strip())
    if not home_clean or home_clean == "~":
        return display_path

    if _is_windows_path(display_path) and _is_windows_path(home_clean):
        path_prefix, path_parts = _split_windows_path(display_path)
        home_prefix, home_parts = _split_windows_path(home_clean)
        min_home_parts = 2 if home_prefix == "\\\\" else 1
        if (
            path_prefix == home_prefix
            and len(home_parts) >= min_home_parts
            and len(path_parts) >= len(home_parts)
            and [p.casefold() for p in path_parts[: len(home_parts)]]
            == [p.casefold() for p in home_parts]
        ):
            rel_parts = path_parts[len(home_parts) :]
            if not rel_parts:
                return "~"
            sep = "\\" if "\\" in display_path else "/"
            return f"~{sep}{sep.join(rel_parts)}"
        return display_path

    if (
        display_path.startswith("/")
        and home_clean.startswith("/")
        and not display_path.startswith("//")
        and not home_clean.startswith("//")
    ):
        home_parts = [p for p in home_clean.split("/") if p]
        if not home_parts:
            return display_path
        path_parts = [p for p in display_path.split("/") if p]
        if len(path_parts) >= len(home_parts) and path_parts[: len(home_parts)] == home_parts:
            rel_parts = path_parts[len(home_parts) :]
            if not rel_parts:
                return "~"
            return "~/" + "/".join(rel_parts)
        return display_path

    return display_path


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _clamp_raw_pct(value: float) -> float:
    return max(0.0, min(100.0, value))


def _round_half_up(value: float) -> int:
    return int(math.floor(value + 0.5))


def _clamp_pct(value: float) -> int:
    return _round_half_up(_clamp_raw_pct(value))


def _parse_iso_ms(text: str) -> float | None:
    try:
        normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp() * 1000.0


def raw_remaining_pct(bucket: Any) -> float | None:
    if not isinstance(bucket, dict):
        return None
    if _is_finite_number(bucket.get("remaining_fraction")):
        return _clamp_raw_pct(float(bucket["remaining_fraction"]) * 100.0)
    if _is_finite_number(bucket.get("remaining_percentage")):
        return _clamp_raw_pct(float(bucket["remaining_percentage"]))
    if _is_finite_number(bucket.get("remaining_percent")):
        return _clamp_raw_pct(float(bucket["remaining_percent"]))
    if _is_finite_number(bucket.get("used_percentage")):
        return _clamp_raw_pct(100.0 - float(bucket["used_percentage"]))
    if _is_finite_number(bucket.get("used_percent")):
        return _clamp_raw_pct(100.0 - float(bucket["used_percent"]))
    if _is_finite_number(bucket.get("used_fraction")):
        return _clamp_raw_pct((1.0 - float(bucket["used_fraction"])) * 100.0)
    return None


def reset_seconds(bucket: Any, now_ms: float) -> int | None:
    if not isinstance(bucket, dict):
        return None
    secs: float | None = None
    reset_in = bucket.get("reset_in_seconds")
    if reset_in is None:
        reset_in = bucket.get("resetInSeconds")
    reset_time = bucket.get("reset_time")
    if reset_time is None:
        reset_time = bucket.get("resetTime")
    resets_at = bucket.get("resets_at")
    if resets_at is None:
        resets_at = bucket.get("resetsAt")

    if _is_finite_number(reset_in):
        secs = float(reset_in)
    elif isinstance(reset_time, str):
        parsed_ms = _parse_iso_ms(reset_time)
        if parsed_ms is not None:
            secs = (parsed_ms - now_ms) / 1000.0
    elif _is_finite_number(resets_at):
        raw_epoch = float(resets_at)
        epoch_secs = raw_epoch / 1000.0 if raw_epoch > 1e12 else raw_epoch
        secs = epoch_secs - now_ms / 1000.0
    elif isinstance(resets_at, str):
        parsed_ms = _parse_iso_ms(resets_at)
        if parsed_ms is not None:
            secs = (parsed_ms - now_ms) / 1000.0

    if secs is None:
        return None
    return max(0, math.floor(secs))


def format_duration(secs: int) -> str:
    days = secs // 86400
    hours = (secs % 86400) // 3600
    minutes = (secs % 3600) // 60
    if days > 0:
        return f"{days}d{hours}h"
    if hours > 0:
        return f"{hours}h{minutes}m"
    return f"{minutes}m"


def format_weekly_pace(raw_remaining: float | None, secs: int | None) -> str:
    if raw_remaining is None or secs is None or secs <= 0 or secs >= WEEK_SECS:
        return ""
    remaining_days = secs / 86400.0
    elapsed_days = (WEEK_SECS - secs) / 86400.0
    if elapsed_days < 0.125 or remaining_days < 0.25:
        return ""
    pace = _round_half_up((100.0 - raw_remaining) / elapsed_days)
    budget = _round_half_up(raw_remaining / remaining_days)
    return f"{pace}%/d vs {budget}%/d"


def pick_bucket(payload: Any, window_re: re.Pattern[str], model_hint: str) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    matches: list[tuple[str, dict[str, Any]]] = []

    for src in (payload.get("quota"), payload.get("rate_limits")):
        if not isinstance(src, dict):
            continue
        for key, value in src.items():
            if isinstance(value, dict) and window_re.search(str(key)):
                matches.append((str(key), value))

    quotas = payload.get("quotas")
    if isinstance(quotas, list):
        for item in quotas:
            if not isinstance(item, dict):
                continue
            raw_key = item.get("id")
            if raw_key is None:
                raw_key = item.get("bucket")
            if raw_key is None:
                raw_key = item.get("label")
            key = "" if raw_key is None else str(raw_key)
            if key and window_re.search(key):
                matches.append((key, item))

    if not matches:
        return None
    if model_hint:
        family_re = _CLAUDE_KEY_RE if _CLAUDE_HINT_RE.search(model_hint) else _GEMINI_KEY_RE
        for key, value in matches:
            if family_re.search(key):
                return value
    return matches[0][1]


def _colorize(text: str, level: str | None, enabled: bool) -> str:
    if not enabled or not level:
        return text
    code = RED if level == "red" else YELLOW
    return f"{code}{text}{RESET}"


def format_quota(
    label: str,
    bucket: dict[str, Any] | None,
    *,
    now_ms: float,
    color: bool,
    show_reset: bool,
    show_weekly_pace: bool = False,
) -> str:
    raw_pct = raw_remaining_pct(bucket)
    if raw_pct is None:
        return f"{label} --"
    pct = _round_half_up(raw_pct)
    level = "red" if pct <= 10 else "yellow" if pct <= 30 else None
    pct_text = _colorize(f"{pct}%", level, color)
    reset_text = ""
    if show_reset:
        secs = reset_seconds(bucket, now_ms)
        if secs is not None:
            dur = format_duration(secs)
            pace_text = format_weekly_pace(raw_pct, secs) if show_weekly_pace else ""
            reset_text = f" ({dur}, {pace_text})" if pace_text else f" ({dur})"
    return f"{label} {pct_text}{reset_text}"


def format_status_line(
    data: Any,
    *,
    now_ms: float | None = None,
    color: bool | None = None,
    home: str | None = None,
) -> str:
    current_ms = time.time() * 1000.0 if now_ms is None else now_ms
    use_color = (not os.environ.get("NO_COLOR")) if color is None else color

    payload = data if isinstance(data, dict) else {}
    dir_text = format_directory(extract_workspace_dir(payload), home=home)

    model_obj = payload.get("model") if isinstance(payload.get("model"), dict) else {}
    model = model_obj.get("display_name")
    if model is None:
        model = model_obj.get("id")
    if model is None:
        model = "unknown"
    model_text = str(model)

    ctx_obj = payload.get("context_window") if isinstance(payload.get("context_window"), dict) else {}
    raw_ctx_used = ctx_obj.get("used_percentage")
    if raw_ctx_used is None:
        raw_ctx_used = ctx_obj.get("used_percent")
    ctx_pct = _clamp_pct(float(raw_ctx_used)) if _is_finite_number(raw_ctx_used) else None
    ctx_level = None if ctx_pct is None else ("red" if ctx_pct >= 90 else "yellow" if ctx_pct >= 75 else None)
    ctx_text = "ctx --" if ctx_pct is None else f"ctx {_colorize(f'{ctx_pct}%', ctx_level, use_color)}"

    state = payload.get("agent_state")
    state_text = "idle" if state is None else str(state)

    term_width = payload.get("terminal_width")
    show_reset = not (_is_finite_number(term_width) and float(term_width) < 80)

    model_id = model_obj.get("id")
    model_hint = f"{'' if model_id is None else model_id} {model_text}"
    b5h = pick_bucket(payload, _WINDOW_5H_RE, model_hint)
    b7d = pick_bucket(payload, _WINDOW_7D_RE, model_hint)

    sep = f" {DIM}|{RESET} " if use_color else " | "
    top_parts = [model_text, state_text]
    if dir_text is not None:
        top_parts.insert(0, dir_text)
    bottom_parts = [
        ctx_text,
        format_quota("5h", b5h, now_ms=current_ms, color=use_color, show_reset=show_reset),
        format_quota("7d", b7d, now_ms=current_ms, color=use_color, show_reset=show_reset, show_weekly_pace=True),
    ]
    return f"{sep.join(top_parts)}\n{sep.join(bottom_parts)}"


def main() -> int:
    try:
        raw = sys.stdin.read()
        dump_path = os.environ.get("AGY_STATUSLINE_DUMP")
        if dump_path:
            try:
                with open(dump_path, "w", encoding="utf-8") as handle:
                    handle.write(raw)
            except OSError:
                pass
        try:
            data = json.loads(raw or "{}")
        except (json.JSONDecodeError, ValueError):
            data = {}
        sys.stdout.write(format_status_line(data) + "\n")
    except Exception:
        try:
            sys.stdout.write(format_status_line({}) + "\n")
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
