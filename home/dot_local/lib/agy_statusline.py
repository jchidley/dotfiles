"""Render the Antigravity CLI status line from JSON on stdin."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable, Literal, Sequence

from _win_exec import resolve_windows_command

RESET = "\x1b[0m"
DIM = "\x1b[2m"
YELLOW = "\x1b[33m"
RED = "\x1b[31m"
WEEK_SECS = 7 * 86400

HERDR_SOURCE = "herdr:antigravity_cli"
HERDR_AGENT = "agy"
HERDR_REPORT_TTL_SECS = 10.0
HERDR_SOCKET_TIMEOUT_SECS = 0.5
HERDR_CLI_TIMEOUT_SECS = 1.0
HERDR_MAX_RESPONSE_BYTES = 65536

ReportStatus = Literal["skipped", "deduplicated", "reported"]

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


class HerdrReportError(RuntimeError):
    """Raised when reporting an agy session to Herdr fails operationally."""


def _require_nonempty_stripped(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"{name} must be a non-empty stripped string")
    return value


def _require_seq(seq: Any) -> int:
    if not isinstance(seq, int) or isinstance(seq, bool) or seq < 0:
        raise ValueError("seq must be a non-negative integer")
    return seq


def _require_finite_float(name: str, value: Any) -> float:
    if not _is_finite_number(value):
        raise ValueError(f"{name} must be a finite number")
    return float(value)


@dataclass(frozen=True)
class HerdrSessionReport:
    endpoint: str
    pane_id: str
    session_id: str
    transcript_path: str | None = None

    def __post_init__(self) -> None:
        _require_nonempty_stripped("endpoint", self.endpoint)
        _require_nonempty_stripped("pane_id", self.pane_id)
        _require_nonempty_stripped("session_id", self.session_id)
        if self.transcript_path is not None:
            _require_nonempty_stripped("transcript_path", self.transcript_path)


@dataclass(frozen=True)
class HerdrCacheEntry:
    endpoint: str
    pane_id: str
    session_id: str
    transcript_path: str | None
    reported_at: float

    def __post_init__(self) -> None:
        _require_nonempty_stripped("endpoint", self.endpoint)
        _require_nonempty_stripped("pane_id", self.pane_id)
        _require_nonempty_stripped("session_id", self.session_id)
        if self.transcript_path is not None:
            _require_nonempty_stripped("transcript_path", self.transcript_path)
        _require_finite_float("reported_at", self.reported_at)


@dataclass(frozen=True)
class UnixSocketTransport:
    socket_path: str

    def __post_init__(self) -> None:
        _require_nonempty_stripped("socket_path", self.socket_path)


@dataclass(frozen=True)
class CliTransport:
    command: tuple[str, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.command, tuple) or not self.command:
            raise ValueError("command must be a non-empty tuple of strings")
        for part in self.command:
            _require_nonempty_stripped("command element", part)


HerdrTransport = UnixSocketTransport | CliTransport


def _nonempty_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


def parse_herdr_session_report(payload: Any, env: Mapping[str, str]) -> HerdrSessionReport | None:
    if env.get("HERDR_ENV") != "1" or not isinstance(payload, dict):
        return None
    pane_id = _nonempty_str(env.get("HERDR_PANE_ID"))
    endpoint = _nonempty_str(env.get("HERDR_SOCKET_PATH"))
    session_id = _nonempty_str(payload.get("conversation_id")) or _nonempty_str(payload.get("session_id"))
    if pane_id is None or endpoint is None or session_id is None:
        return None
    transcript_path = _nonempty_str(payload.get("transcript_path"))
    return HerdrSessionReport(
        endpoint=endpoint,
        pane_id=pane_id,
        session_id=session_id,
        transcript_path=transcript_path,
    )


def build_herdr_rpc_request(report: HerdrSessionReport, *, seq: int) -> dict[str, Any]:
    report_seq = _require_seq(seq)
    params: dict[str, Any] = {
        "pane_id": report.pane_id,
        "source": HERDR_SOURCE,
        "agent": HERDR_AGENT,
        "seq": report_seq,
        "agent_session_id": report.session_id,
    }
    if report.transcript_path is not None:
        params["agent_session_path"] = report.transcript_path
    return {
        "id": f"{HERDR_SOURCE}:{report_seq}",
        "method": "pane.report_agent_session",
        "params": params,
    }


def build_herdr_cli_args(
    report: HerdrSessionReport,
    *,
    seq: int,
    command: Sequence[str],
) -> list[str]:
    report_seq = _require_seq(seq)
    if not command:
        raise ValueError("command must be non-empty")
    cmd_parts = [_require_nonempty_stripped("command element", part) for part in command]
    args = [
        *cmd_parts,
        "pane",
        "report-agent-session",
        report.pane_id,
        "--source",
        HERDR_SOURCE,
        "--agent",
        HERDR_AGENT,
        "--seq",
        str(report_seq),
        "--agent-session-id",
        report.session_id,
    ]
    if report.transcript_path is not None:
        args.extend(["--agent-session-path", report.transcript_path])
    return args


def parse_herdr_response(raw: bytes) -> dict[str, Any]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HerdrReportError(f"herdr response is not valid UTF-8: {exc}") from exc
    first_line = next((line for line in text.splitlines() if line.strip()), "")
    if not first_line:
        raise HerdrReportError("herdr returned an empty response")
    try:
        obj = json.loads(first_line)
    except (json.JSONDecodeError, ValueError) as exc:
        raise HerdrReportError(f"herdr returned invalid JSON: {exc}") from exc
    if not isinstance(obj, dict):
        raise HerdrReportError("herdr response must be a JSON object")
    if obj.get("error") is not None:
        raise HerdrReportError(f"herdr reported error: {obj['error']!r}")
    if "result" not in obj:
        raise HerdrReportError("herdr response is missing 'result'")
    return obj


def herdr_cache_filename(endpoint: str, pane_id: str) -> str:
    clean_endpoint = _require_nonempty_stripped("endpoint", endpoint)
    clean_pane = _require_nonempty_stripped("pane_id", pane_id)
    digest = hashlib.sha256(f"{clean_endpoint}\0{clean_pane}".encode("utf-8")).hexdigest()[:16]
    return f"agy-herdr-session-{digest}.json"


def parse_cache_entry(raw: str) -> HerdrCacheEntry:
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise ValueError("cache entry must be a JSON object")
    reported_at = _require_finite_float("reported_at", obj.get("reported_at"))
    return HerdrCacheEntry(
        endpoint=obj.get("endpoint"),  # type: ignore[arg-type]
        pane_id=obj.get("pane_id"),  # type: ignore[arg-type]
        session_id=obj.get("session_id"),  # type: ignore[arg-type]
        transcript_path=obj.get("transcript_path"),
        reported_at=reported_at,
    )


def serialize_cache_entry(entry: HerdrCacheEntry) -> str:
    return json.dumps(
        {
            "endpoint": entry.endpoint,
            "pane_id": entry.pane_id,
            "session_id": entry.session_id,
            "transcript_path": entry.transcript_path,
            "reported_at": entry.reported_at,
        }
    )


def is_cache_fresh(
    cached: HerdrCacheEntry | None,
    report: HerdrSessionReport,
    *,
    now: float,
    ttl_secs: float,
) -> bool:
    current_now = _require_finite_float("now", now)
    ttl = _require_finite_float("ttl_secs", ttl_secs)
    if ttl < 0:
        raise ValueError("ttl_secs must be non-negative")
    if cached is None:
        return False
    return (
        cached.endpoint == report.endpoint
        and cached.pane_id == report.pane_id
        and cached.session_id == report.session_id
        and cached.transcript_path == report.transcript_path
        and 0.0 <= (current_now - float(cached.reported_at)) < ttl
    )


def sync_herdr_session(
    report: HerdrSessionReport,
    *,
    now: float,
    seq: int,
    ttl_secs: float,
    read_cache: Callable[[], HerdrCacheEntry | None],
    write_cache: Callable[[HerdrCacheEntry], None],
    send: Callable[[HerdrSessionReport, int], None],
) -> Literal["deduplicated", "reported"]:
    current_now = _require_finite_float("now", now)
    ttl = _require_finite_float("ttl_secs", ttl_secs)
    if ttl < 0:
        raise ValueError("ttl_secs must be non-negative")
    report_seq = _require_seq(seq)
    if is_cache_fresh(read_cache(), report, now=current_now, ttl_secs=ttl):
        return "deduplicated"
    send(report, report_seq)
    write_cache(
        HerdrCacheEntry(
            endpoint=report.endpoint,
            pane_id=report.pane_id,
            session_id=report.session_id,
            transcript_path=report.transcript_path,
            reported_at=current_now,
        )
    )
    return "reported"


def _resolve_pwsh(env: Mapping[str, str], *, pwsh: str | None = None) -> str:
    explicit = _nonempty_str(pwsh)
    if explicit is not None:
        return explicit
    return shutil.which("pwsh.exe", path=env.get("PATH", "")) or "pwsh.exe"


def resolve_herdr_command(
    env: Mapping[str, str],
    *,
    is_windows: bool | None = None,
    pwsh: str | None = None,
) -> tuple[str, ...] | None:
    windows = (os.name == "nt") if is_windows is None else is_windows
    explicit = _nonempty_str(env.get("HERDR_BIN_PATH"))
    if explicit is not None:
        if windows and explicit.casefold().endswith(".ps1"):
            return (_resolve_pwsh(env, pwsh=pwsh), "-NoLogo", "-NoProfile", "-File", explicit)
        return (explicit,)
    search_path = env.get("PATH", "")
    if windows:
        resolved = resolve_windows_command("herdr", path=search_path, pwsh=_resolve_pwsh(env, pwsh=pwsh))
        return tuple(resolved) if resolved is not None else None
    found = shutil.which("herdr", path=search_path)
    return (found,) if found is not None else None


def resolve_herdr_transport(
    report: HerdrSessionReport,
    env: Mapping[str, str],
    *,
    is_windows: bool | None = None,
    has_af_unix: bool | None = None,
    use_unix_socket: bool | None = None,
    pwsh: str | None = None,
) -> HerdrTransport:
    windows = (os.name == "nt") if is_windows is None else is_windows
    af_unix = hasattr(socket, "AF_UNIX") if has_af_unix is None else has_af_unix
    can_unix = (not windows and af_unix) if use_unix_socket is None else use_unix_socket
    if can_unix:
        return UnixSocketTransport(report.endpoint)
    command = resolve_herdr_command(env, is_windows=windows, pwsh=pwsh)
    if command is None:
        raise HerdrReportError("herdr executable not found via HERDR_BIN_PATH or PATH")
    return CliTransport(command)


def _read_cache_file(cache_path: Path) -> HerdrCacheEntry | None:
    try:
        raw = cache_path.read_text(encoding="utf-8")
        return parse_cache_entry(raw)
    except (OSError, ValueError):
        return None


def _write_cache_file(cache_path: Path, entry: HerdrCacheEntry) -> None:
    tmp_path: str | None = None
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix=".agy-herdr-", suffix=".tmp", dir=cache_path.parent)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialize_cache_entry(entry))
        os.replace(tmp_path, cache_path)
        tmp_path = None
    except OSError:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise


def _recv_response_line(
    client: socket.socket,
    *,
    max_bytes: int = HERDR_MAX_RESPONSE_BYTES,
) -> bytes:
    buf = bytearray()
    while True:
        remaining = max_bytes - len(buf)
        if remaining <= 0:
            raise HerdrReportError(f"herdr response exceeded {max_bytes} bytes without newline")
        chunk = client.recv(min(4096, remaining))
        if not chunk:
            return bytes(buf)
        buf.extend(chunk)
        start = 0
        while True:
            nl = buf.find(b"\n", start)
            if nl == -1:
                break
            if buf[start:nl].strip():
                return bytes(buf[start:nl])
            start = nl + 1


def _send_via_unix_socket(
    transport: UnixSocketTransport,
    request: Mapping[str, Any],
    *,
    timeout: float,
) -> dict[str, Any]:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(timeout)
            client.connect(transport.socket_path)
            client.sendall((json.dumps(request) + "\n").encode("utf-8"))
            raw = _recv_response_line(client)
    except OSError as exc:
        raise HerdrReportError(f"herdr unix socket error ({transport.socket_path}): {exc}") from exc
    return parse_herdr_response(raw)


def _send_via_cli(
    transport: CliTransport,
    report: HerdrSessionReport,
    *,
    seq: int,
    timeout: float,
    env: Mapping[str, str],
) -> None:
    kwargs: dict[str, Any] = {}
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    argv = build_herdr_cli_args(report, seq=seq, command=transport.command)
    try:
        completed = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=dict(env),
            check=False,
            **kwargs,
        )
    except subprocess.TimeoutExpired as exc:
        raise HerdrReportError(f"herdr CLI timed out after {timeout}s ({argv[0]})") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise HerdrReportError(f"herdr CLI invocation failed ({argv[0]}): {exc}") from exc
    if completed.returncode != 0:
        detail = (completed.stderr or "").strip()
        if detail:
            raise HerdrReportError(f"herdr CLI exited {completed.returncode}: {detail}")
        raise HerdrReportError(f"herdr CLI exited {completed.returncode}")


def report_herdr_session(
    payload: Any,
    *,
    env: Mapping[str, str] | None = None,
    now: float | None = None,
    seq: int | None = None,
    ttl_secs: float = HERDR_REPORT_TTL_SECS,
    cache_dir: str | Path | None = None,
    use_unix_socket: bool | None = None,
    is_windows: bool | None = None,
    pwsh: str | None = None,
) -> ReportStatus:
    env_map = os.environ if env is None else env
    report = parse_herdr_session_report(payload, env_map)
    if report is None:
        return "skipped"
    transport = resolve_herdr_transport(
        report,
        env_map,
        is_windows=is_windows,
        use_unix_socket=use_unix_socket,
        pwsh=pwsh,
    )
    current_now = time.time() if now is None else now
    report_seq = time.time_ns() if seq is None else seq
    base_dir = Path(tempfile.gettempdir()) if cache_dir is None else Path(cache_dir)
    cache_path = base_dir / herdr_cache_filename(report.endpoint, report.pane_id)

    def send(target: HerdrSessionReport, target_seq: int) -> None:
        if isinstance(transport, UnixSocketTransport):
            request = build_herdr_rpc_request(target, seq=target_seq)
            _send_via_unix_socket(transport, request, timeout=HERDR_SOCKET_TIMEOUT_SECS)
        else:
            _send_via_cli(
                transport,
                target,
                seq=target_seq,
                timeout=HERDR_CLI_TIMEOUT_SECS,
                env=env_map,
            )

    return sync_herdr_session(
        report,
        now=current_now,
        seq=report_seq,
        ttl_secs=ttl_secs,
        read_cache=lambda: _read_cache_file(cache_path),
        write_cache=lambda entry: _write_cache_file(cache_path, entry),
        send=send,
    )


def main() -> int:
    data: Any = {}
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
        sys.stdout.flush()
    except Exception:
        try:
            sys.stdout.write(format_status_line({}) + "\n")
            sys.stdout.flush()
        except Exception:
            pass
    try:
        report_herdr_session(data)
    except (HerdrReportError, OSError):
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
