"""Shared Windows executable resolution with extension priority and pwsh wrapping."""

from __future__ import annotations

import os
import shutil

WINDOWS_EXTENSIONS: tuple[str, ...] = (".exe", ".ps1", ".cmd", ".bat", ".com")


def resolve_windows_command(
    command: str,
    *,
    path: str | None = None,
    pwsh: str | None = None,
    pwsh_env_var: str | None = None,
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
                    env_pwsh = os.environ.get(pwsh_env_var) if pwsh_env_var else None
                    pwsh_exe = pwsh or env_pwsh or shutil.which("pwsh.exe") or "pwsh.exe"
                    return [pwsh_exe, "-NoLogo", "-NoProfile", "-File", candidate]
                return [candidate]
    return None
