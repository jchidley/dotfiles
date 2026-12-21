"""Open a Windows application from WSL, optionally with a file or directory."""

from __future__ import annotations

from dataclasses import dataclass
import os
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Callable, Sequence

APP_NAME_RE = re.compile(r"^[a-z][a-z0-9-]*$")
WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:[/\\]")

USAGE_TEXT = """\
Usage: winapp [--foreground|-f|-fg] [PROGRAM] [PATH]
       winapp --list|-l
       winapp --add|-a APP EXE
       winapp --change|-c APP EXE
       winapp --help|-h

Launch a registered app or Windows program (for example, notepad.exe).
A single path opens in explorer.exe; no arguments opens Explorer.
With only a program, launch it without a path. Return immediately by default.
PATH must be an existing file or directory; Linux paths are converted with wslpath.
Use ./name for a bare relative path that could be mistaken for a program.
Registered APP and EXE paths are listed with --list.
EXE may be a Windows or WSL path to an existing .exe."""

DETACH_POWERSHELL = """\
$ErrorActionPreference = 'Stop'
$exe = $env:WINAPP_EXE
$file = $env:WINAPP_TARGET
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw "Executable not reachable: $exe" }
if ($file) {
    if (-not (Test-Path -LiteralPath $file)) { throw "Path not reachable from Windows: $file" }
    $p = Start-Process -FilePath $exe -ArgumentList ('"' + $file + '"') -PassThru
} else {
    $p = Start-Process -FilePath $exe -PassThru
}
Write-Output "Launched $($p.ProcessName) (Windows PID $($p.Id))"
"""


class UsageError(Exception):
    """Raised when CLI arguments are invalid."""


@dataclass(frozen=True)
class ParsedArgs:
    mode: str
    args: tuple[str, ...]


def parse_args(argv: Sequence[str]) -> ParsedArgs:
    mode = "detach"
    rest = list(argv)
    if rest:
        first = rest[0]
        if first in ("--help", "-h"):
            return ParsedArgs("help", ())
        if first in ("--list", "-l"):
            mode = "list"
            rest = rest[1:]
        elif first in ("--add", "-a"):
            mode = "add"
            rest = rest[1:]
        elif first in ("--change", "-c"):
            mode = "change"
            rest = rest[1:]
        elif first in ("--foreground", "-f", "-fg"):
            mode = "foreground"
            rest = rest[1:]
        elif first == "--detach":
            rest = rest[1:]
        elif first.startswith("-"):
            raise UsageError()

    if mode == "list" and len(rest) != 0:
        raise UsageError()
    if mode in ("add", "change") and len(rest) != 2:
        raise UsageError()
    if mode in ("detach", "foreground") and len(rest) > 2:
        raise UsageError()
    return ParsedArgs(mode, tuple(rest))


def validate_app_name(name: str) -> None:
    if not APP_NAME_RE.match(name):
        raise ValueError(
            "App name must start with a lowercase letter and contain only lowercase letters, digits, or hyphens"
        )


def parse_registry(text: str) -> list[tuple[str, str]]:
    if not text:
        return []
    entries: list[tuple[str, str]] = []
    seen: set[str] = set()
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    for line in lines:
        if "\t" not in line:
            raise ValueError(f"Malformed registry entry: {line}")
        key, value = line.split("\t", 1)
        if not APP_NAME_RE.match(key) or not value or "\t" in value or "\r" in value:
            raise ValueError(f"Malformed registry entry: {line}")
        if key in seen:
            raise ValueError(f"Duplicate app in registry: {key}")
        seen.add(key)
        entries.append((key, value))
    return entries


def apply_registry_edit(
    entries: Sequence[tuple[str, str]],
    mode: str,
    name: str,
    new_exe: str,
) -> list[tuple[str, str]]:
    keys = {key for key, _ in entries}
    if mode == "add":
        if name in keys:
            raise ValueError(f"App already exists: {name} (use --change)")
        return [*entries, (name, new_exe)]
    if mode == "change":
        if name not in keys:
            raise ValueError(f"Unknown app: {name} (use --add)")
        return [(key, new_exe if key == name else value) for key, value in entries]
    raise ValueError(f"Unsupported edit mode: {mode}")


def serialize_registry(entries: Sequence[tuple[str, str]]) -> str:
    return "".join(f"{key}\t{value}\n" for key, value in entries)


def format_registry_list(entries: Sequence[tuple[str, str]]) -> str:
    lines = [f"{'APP':<12} WINDOWS_EXECUTABLE"]
    lines.extend(f"{key:<12} {value}" for key, value in entries)
    return "\n".join(lines)


def is_windows_path(raw: str) -> bool:
    return bool(WINDOWS_DRIVE_RE.match(raw) or raw.startswith("\\"))


def select_launch_target(
    args: Sequence[str],
    *,
    path_exists: Callable[[str], bool],
) -> tuple[str, str]:
    if len(args) == 2:
        return (args[0] or "explorer.exe", args[1])
    if len(args) == 1:
        arg = args[0]
        if path_exists(arg) or "/" in arg or "\\" in arg:
            return ("explorer.exe", arg)
        return (arg, "")
    return ("explorer.exe", "")


def _to_linux(raw: str) -> str | None:
    path = raw
    if is_windows_path(raw):
        completed = subprocess.run(
            ["wslpath", "-u", "--", raw],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            return None
        path = completed.stdout.rstrip("\n")
    try:
        return os.path.realpath(path, strict=True)
    except OSError:
        return None


def _to_windows(linux_path: str) -> str:
    completed = subprocess.run(
        ["wslpath", "-w", "--", linux_path],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip() or f"exit {completed.returncode}"
        raise RuntimeError(f"wslpath failed for {linux_path}: {detail}")
    return completed.stdout.rstrip("\n")


def _is_executable_exe(linux_path: str | None) -> bool:
    return bool(
        linux_path
        and os.path.isfile(linux_path)
        and os.access(linux_path, os.X_OK)
        and linux_path.lower().endswith(".exe")
    )


def _write_registry_atomic(registry: str, content: str) -> None:
    registry_dir = os.path.dirname(registry)
    fd, tmp_path = tempfile.mkstemp(prefix=f"{os.path.basename(registry)}.", dir=registry_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, registry)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _load_registry(registry: str) -> list[tuple[str, str]]:
    if not os.path.isfile(registry):
        return []
    with open(registry, encoding="utf-8") as handle:
        return parse_registry(handle.read())


def _fail(message: str) -> int:
    print(message, file=sys.stderr, flush=True)
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    raw_argv = sys.argv[1:] if argv is None else argv
    try:
        parsed = parse_args(raw_argv)
    except UsageError:
        print(USAGE_TEXT, file=sys.stderr, flush=True)
        return 2

    if parsed.mode == "help":
        print(USAGE_TEXT)
        return 0

    home = os.environ.get("HOME", "")
    registry = os.path.join(home, ".config", "winapp", "apps.tsv")

    if parsed.mode in ("add", "change"):
        import fcntl

        name, raw_exe = parsed.args
        try:
            validate_app_name(name)
        except ValueError as exc:
            return _fail(str(exc))

        exe_linux = _to_linux(raw_exe)
        if not _is_executable_exe(exe_linux):
            return _fail(f"Windows .exe not found or not executable: {raw_exe}")
        assert exe_linux is not None
        try:
            new_exe = _to_windows(exe_linux)
        except RuntimeError as exc:
            return _fail(str(exc))
        if any(ch in new_exe for ch in ("\t", "\n", "\r")):
            return _fail("Executable path cannot contain tabs or line breaks")

        lock_path = f"{registry}.lock"
        with open(lock_path, "a+", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                if not os.path.isfile(registry):
                    return _fail(f"Registry missing: {registry}")
                entries = _load_registry(registry)
                updated = apply_registry_edit(entries, parsed.mode, name, new_exe)
                _write_registry_atomic(registry, serialize_registry(updated))
            except (ValueError, OSError) as exc:
                return _fail(str(exc))
        print(f"{parsed.mode.capitalize()}: {name} -> {new_exe}")
        return 0

    if parsed.mode == "list":
        if not os.path.isfile(registry):
            return _fail(f"Registry missing: {registry}")
        try:
            entries = _load_registry(registry)
        except (ValueError, OSError) as exc:
            return _fail(str(exc))
        print(format_registry_list(entries))
        return 0

    try:
        entries = _load_registry(registry)
    except (ValueError, OSError) as exc:
        return _fail(str(exc))
    apps = dict(entries)

    app, target_arg = select_launch_target(parsed.args, path_exists=os.path.exists)
    if app in apps:
        exe_linux = _to_linux(apps[app])
        if exe_linux is None:
            return _fail(f"Executable not found: {apps[app]}")
    elif "/" in app or "\\" in app:
        exe_linux = _to_linux(app)
        if exe_linux is None:
            return _fail(f"Executable not found: {app}")
    else:
        exe_linux = shutil.which(app) or shutil.which(f"{app}.exe")
        if exe_linux is None:
            return _fail(f"Windows program not found: {app}")

    if not _is_executable_exe(exe_linux):
        return _fail(f"Windows executable not found or not executable: {app}")

    target = ""
    if target_arg:
        linux_path = _to_linux(target_arg)
        if not (linux_path and (os.path.isfile(linux_path) or os.path.isdir(linux_path))):
            return _fail(f"Path not found: {target_arg}")
        try:
            target = _to_windows(linux_path)
        except RuntimeError as exc:
            return _fail(str(exc))

    if parsed.mode == "detach":
        if '"' in target:
            return _fail(f"Cannot pass a path with a double quote to Start-Process: {target_arg}")
        env = os.environ.copy()
        wslenv = env.get("WSLENV", "")
        env["WSLENV"] = f"{wslenv}:WINAPP_EXE:WINAPP_TARGET" if wslenv else "WINAPP_EXE:WINAPP_TARGET"
        try:
            env["WINAPP_EXE"] = _to_windows(exe_linux)
        except RuntimeError as exc:
            return _fail(str(exc))
        env["WINAPP_TARGET"] = target
        ps_exec = os.path.join(home, "git", "agent-skills", "skills", "windows-env", "ps-exec")
        completed = subprocess.run(
            ["bash", ps_exec, "--stdin"],
            input=DETACH_POWERSHELL,
            text=True,
            env=env,
            check=False,
        )
        return completed.returncode

    cmd = [exe_linux, target] if target else [exe_linux]
    completed = subprocess.run(cmd, check=False)
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
