"""Manage and send commands to a dedicated Helix tab in Herdr."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Callable, Sequence

EXT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
LINES_RE = re.compile(r"^[1-9][0-9]*$")

USAGE_TEXT = """\
Usage:
  herdr-helix                         Ensure the Helix tab exists
  herdr-helix command ':tutor'       Run a Helix command after sending Escape
  herdr-helix keys esc g g           Send state-dependent logical keys
  herdr-helix text 'literal text'    Send state-dependent literal text
  herdr-helix open FILE              Open an existing file
  herdr-helix recent [LINES]         Open recent output (default: 1000 lines)
  command-producing-output | hh - md Open stdin using the declared extension
  herdr-helix focus                  Focus the Helix tab"""


class CliError(Exception):
    def __init__(self, message: str, *, code: int = 1, show_usage: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.show_usage = show_usage


@dataclass(frozen=True)
class Action:
    kind: str
    args: tuple[str, ...] = ()
    extension: str = ""
    lines: int = 1000


def parse_args(argv: Sequence[str]) -> Action:
    if not argv:
        return Action("ensure")
    action = argv[0]
    rest = tuple(argv[1:])

    if action in ("-h", "--help", "help"):
        return Action("help")
    if action in ("ensure", "focus"):
        if rest:
            raise CliError("", code=2, show_usage=True)
        return Action(action)
    if action == "-":
        if len(rest) != 1:
            raise CliError(
                "herdr-helix: stdin requires one file extension, for example: hh - md",
                code=2,
            )
        extension = rest[0]
        if not EXT_RE.match(extension):
            raise CliError(f"herdr-helix: invalid file extension: {extension}", code=2)
        return Action("stdin", extension=extension)
    if action == "recent":
        if len(rest) > 1:
            raise CliError("", code=2, show_usage=True)
        raw_lines = rest[0] if rest else "1000"
        if not LINES_RE.match(raw_lines):
            raise CliError("herdr-helix: LINES must be a positive integer", code=2)
        return Action("recent", lines=int(raw_lines))
    if action == "command":
        if len(rest) != 1:
            raise CliError("", code=2, show_usage=True)
        if not rest[0].startswith(":"):
            raise CliError("herdr-helix: Helix commands must begin with ':'", code=2)
        return Action("command", args=rest)
    if action in ("open", "text"):
        if len(rest) != 1:
            raise CliError("", code=2, show_usage=True)
        return Action(action, args=rest)
    if action == "keys":
        if not rest:
            raise CliError("", code=2, show_usage=True)
        return Action("keys", args=rest)

    raise CliError(f"herdr-helix: unknown action: {action}", code=2, show_usage=True)


def expand_user_path(raw: str, home: str) -> str:
    if raw == "~":
        return home
    if raw.startswith("~/"):
        return f"{home}/{raw[2:]}"
    return raw


def format_open_command(file_path: str) -> str:
    escaped = file_path.replace("\\", "\\\\").replace('"', '\\"')
    return f':open "{escaped}"'


def _has_foreground_helix(process_info_payload: dict[str, Any]) -> bool:
    processes = (
        process_info_payload.get("result", {})
        .get("process_info", {})
        .get("foreground_processes")
        or []
    )
    return any(isinstance(proc, dict) and proc.get("name") == "hx" for proc in processes)


def select_helix_tab(tabs_payload: dict[str, Any]) -> str | None:
    tabs = tabs_payload.get("result", {}).get("tabs") or []
    matches = [tab["tab_id"] for tab in tabs if isinstance(tab, dict) and tab.get("label") == "helix"]
    if len(matches) == 0:
        return None
    if len(matches) == 1:
        return str(matches[0])
    raise CliError("herdr-helix: multiple tabs are labelled 'helix'", code=1)


def select_helix_pane(
    tab_id: str,
    panes_payload: dict[str, Any],
    get_process_info: Callable[[str], dict[str, Any]],
) -> str:
    panes = panes_payload.get("result", {}).get("panes") or []
    pane_ids = [
        str(pane["pane_id"])
        for pane in panes
        if isinstance(pane, dict) and pane.get("tab_id") == tab_id
    ]
    if len(pane_ids) == 1:
        return pane_ids[0]
    hx_panes = [pid for pid in pane_ids if _has_foreground_helix(get_process_info(pid))]
    if len(hx_panes) != 1:
        raise CliError(
            f"herdr-helix: tab 'helix' has {len(pane_ids)} panes and no unique Helix pane",
            code=1,
        )
    return hx_panes[0]


def pane_needs_helix(process_info_payload: dict[str, Any], pane_id: str) -> bool:
    if _has_foreground_helix(process_info_payload):
        return False
    info = process_info_payload.get("result", {}).get("process_info", {})
    shell_pid = info.get("shell_pid")
    processes = info.get("foreground_processes") or []
    if all(isinstance(proc, dict) and proc.get("pid") == shell_pid for proc in processes):
        return True
    raise CliError(f"herdr-helix: pane {pane_id} is occupied by a non-Helix process", code=1)


def _herdr(*args: str) -> str:
    completed = subprocess.run(
        ["herdr", *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip() or f"exit {completed.returncode}"
        raise CliError(f"herdr-helix: herdr {' '.join(args)} failed: {detail}", code=1)
    return completed.stdout


def _herdr_json(*args: str) -> dict[str, Any]:
    raw = _herdr(*args)
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CliError(f"herdr-helix: invalid JSON from herdr {' '.join(args)}: {exc}", code=1) from exc
    if not isinstance(parsed, dict):
        raise CliError(f"herdr-helix: invalid JSON from herdr {' '.join(args)}: expected object", code=1)
    return parsed


def _run_helix_command(pane_id: str, command: str) -> None:
    _herdr("pane", "send-keys", pane_id, "esc")
    _herdr("pane", "send-text", pane_id, command)
    _herdr("pane", "send-keys", pane_id, "enter")


def _snapshot_dir() -> str:
    return "/tmp" if os.path.isdir("/tmp") else tempfile.gettempdir()


def _write_snapshot(prefix: str, suffix: str, data: bytes) -> str:
    fd, path = tempfile.mkstemp(prefix=prefix, suffix=suffix, dir=_snapshot_dir())
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    return path


def main(argv: Sequence[str] | None = None) -> int:
    raw_argv = sys.argv[1:] if argv is None else argv
    if os.environ.get("HERDR_ENV") != "1":
        print("herdr-helix: not running inside a Herdr-managed pane", file=sys.stderr, flush=True)
        return 1
    if shutil.which("herdr") is None:
        print("herdr-helix: herdr is not available", file=sys.stderr, flush=True)
        return 1
    workspace_id = os.environ.get("HERDR_WORKSPACE_ID", "")
    if not workspace_id:
        print("HERDR_WORKSPACE_ID is not set", file=sys.stderr, flush=True)
        return 1

    try:
        action = parse_args(raw_argv)
        if action.kind == "help":
            print(USAGE_TEXT)
            return 0

        stdin_snapshot = ""
        open_file = ""
        if action.kind == "stdin":
            data = sys.stdin.buffer.read()
            if not data:
                raise CliError(
                    "herdr-helix: standard input was empty; the producing command may have failed",
                    code=1,
                )
            stdin_snapshot = _write_snapshot("herdr-stdin.", f".{action.extension}", data)
        elif action.kind == "open":
            candidate = expand_user_path(action.args[0], os.environ.get("HOME", ""))
            if not os.path.isfile(candidate):
                raise CliError(f"herdr-helix: file not found: {candidate}", code=1)
            open_file = os.path.realpath(candidate)

        tabs_payload = _herdr_json("tab", "list", "--workspace", workspace_id)
        existing_tab_id = select_helix_tab(tabs_payload)
        if existing_tab_id is None:
            created = _herdr_json(
                "tab", "create",
                "--workspace", workspace_id,
                "--cwd", os.getcwd(),
                "--label", "helix",
                "--no-focus",
            )
            tab_id = str(created["result"]["tab"]["tab_id"])
            pane_id = str(created["result"]["root_pane"]["pane_id"])
        else:
            tab_id = existing_tab_id
            panes_payload = _herdr_json("pane", "list", "--workspace", workspace_id)
            pane_id = select_helix_pane(
                tab_id,
                panes_payload,
                lambda pid: _herdr_json("pane", "process-info", "--pane", pid),
            )

        process_info = _herdr_json("pane", "process-info", "--pane", pane_id)
        if pane_needs_helix(process_info, pane_id):
            _herdr("pane", "run", pane_id, "hx")
            _herdr("pane", "wait-output", pane_id, "--match", "NOR", "--source", "visible", "--timeout", "5000")

        if action.kind == "focus":
            _herdr("tab", "focus", tab_id)
        elif action.kind == "command":
            _run_helix_command(pane_id, action.args[0])
        elif action.kind == "open":
            _run_helix_command(pane_id, format_open_command(open_file))
        elif action.kind == "keys":
            _herdr("pane", "send-keys", pane_id, *action.args)
        elif action.kind == "text":
            _herdr("pane", "send-text", pane_id, action.args[0])
        elif action.kind == "recent":
            current = _herdr_json("pane", "current", "--current")
            source_pane = str(current["result"]["pane"]["pane_id"])
            output = _herdr("pane", "read", source_pane, "--source", "recent", "--lines", str(action.lines))
            snapshot = _write_snapshot("herdr-recent.", ".txt", output.encode("utf-8"))
            _run_helix_command(pane_id, format_open_command(snapshot))
            print(f"snapshot={snapshot}")
        elif action.kind == "stdin":
            _run_helix_command(pane_id, format_open_command(stdin_snapshot))
            print(f"snapshot={stdin_snapshot}")

        print(f"tab={tab_id} pane={pane_id}")
        return 0
    except CliError as exc:
        if str(exc):
            print(str(exc), file=sys.stderr, flush=True)
        if exc.show_usage:
            print(USAGE_TEXT, file=sys.stderr, flush=True)
        return exc.code


if __name__ == "__main__":
    raise SystemExit(main())
