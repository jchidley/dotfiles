"""Launch pi or jpi with minimal flags and OS-appropriate tool defaults."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import Sequence

BASE_FLAGS: tuple[str, ...] = ("-ne", "-ns", "-np", "-nc", "--no-themes", "--no-approve")
CODEMODE_FLAGS: tuple[str, ...] = ("-e", "builtin:codemode", "--no-mcp")
WINDOWS_EXTENSIONS: tuple[str, ...] = (".exe", ".ps1", ".cmd", ".bat", ".com")


def build_command(
    invoked_name: str,
    user_args: Sequence[str],
    *,
    is_windows: bool,
) -> tuple[str, list[str]]:
    shell_tool = "powershell" if is_windows else "bash"
    if invoked_name == "jpimin":
        return (
            "jpi",
            [*BASE_FLAGS, "--tools", f"read,{shell_tool},edit,write", *user_args],
        )
    return (
        "pi",
        [
            *BASE_FLAGS,
            *CODEMODE_FLAGS,
            "--tools",
            f"read,{shell_tool},edit,write,codemode",
            *user_args,
        ],
    )


def resolve_windows_command(
    command: str,
    *,
    path: str | None = None,
    pwsh: str | None = None,
) -> list[str] | None:
    search_path = os.environ.get("PATH", "") if path is None else path
    for entry in search_path.split(os.pathsep):
        directory = entry.strip()
        if not directory:
            continue
        for ext in WINDOWS_EXTENSIONS:
            candidate = os.path.join(directory, f"{command}{ext}")
            if os.path.isfile(candidate):
                if ext == ".ps1":
                    pwsh_exe = (
                        pwsh
                        or os.environ.get("PIMIN_PWSH")
                        or shutil.which("pwsh.exe")
                        or "pwsh.exe"
                    )
                    return [pwsh_exe, "-NoLogo", "-NoProfile", "-File", candidate]
                return [candidate]
    return None


def main(argv: Sequence[str] | None = None) -> int:
    user_args = sys.argv[1:] if argv is None else argv
    invoked_name = os.environ.get("PIMIN_INVOKED_AS", "pimin")
    is_windows = os.name == "nt"
    command, fixed_args = build_command(invoked_name, user_args, is_windows=is_windows)

    if not is_windows:
        try:
            os.execvp(command, [command, *fixed_args])
        except FileNotFoundError:
            print(f"{invoked_name}: command not found: {command}", file=sys.stderr, flush=True)
            return 127
        except OSError as exc:
            print(f"{invoked_name}: failed to execute {command}: {exc}", file=sys.stderr, flush=True)
            return 1

    resolved = resolve_windows_command(command)
    if resolved is None:
        print(f"{invoked_name}: command not found: {command}", file=sys.stderr, flush=True)
        return 127

    try:
        completed = subprocess.run([*resolved, *fixed_args], check=False)
    except OSError as exc:
        print(f"{invoked_name}: failed to execute {command}: {exc}", file=sys.stderr, flush=True)
        return 1
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
