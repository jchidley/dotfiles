"""Launch pi or jpi with minimal flags and OS-appropriate tool defaults."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Sequence

from _win_exec import resolve_windows_command

BASE_FLAGS: tuple[str, ...] = ("-ne", "-ns", "-np", "-nc", "--no-themes", "--no-approve")
CODEMODE_FLAGS: tuple[str, ...] = ("-e", "builtin:codemode", "--no-mcp")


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

    resolved = resolve_windows_command(command, pwsh_env_var="PIMIN_PWSH")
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
