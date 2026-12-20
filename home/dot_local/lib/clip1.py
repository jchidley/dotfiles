"""Flatten multi-line text into a single line and optionally update the clipboard."""

from __future__ import annotations

from dataclasses import dataclass
import os
import re
import shutil
import subprocess
import sys
import time
from typing import Callable, Sequence, TypeVar

T = TypeVar("T")

_NO_SPACE_FLAGS = frozenset({"-n", "--no-space", "-NoSpace", "-nospace"})
_CLIPBOARD_FLAGS = frozenset({"-c", "--clipboard", "-Clipboard", "-clipboard"})
_NO_COPY_FLAGS = frozenset({"--no-copy", "-NoCopy", "-nocopy"})
_HELP_FLAGS = frozenset({"-h", "--help", "-Help", "-help"})
_CONTINUATION_RE = re.compile(r"[ \t]+[\\`]$")


@dataclass(frozen=True)
class Config:
    no_space: bool
    force_clipboard: bool
    no_copy: bool
    show_help: bool
    positional: tuple[str, ...]


def format_usage() -> str:
    return (
        "Usage: clip1 [OPTIONS] [TEXT...]\n"
        "\n"
        "Flatten multi-line text (clipboard by default, or piped stdin / arguments)\n"
        "into a single line, print it, and update the clipboard.\n"
        "\n"
        "Options:\n"
        "  -n, --no-space    Join broken lines with no space (for hard-wrapped URLs/paths)\n"
        "  -c, --clipboard   Force reading from the clipboard even when stdin is redirected\n"
        "      --no-copy     Print the cleaned line without updating the clipboard\n"
        "  -h, --help        Show this help message"
    )


def parse_args(argv: Sequence[str]) -> Config:
    no_space = False
    force_clipboard = False
    no_copy = False
    show_help = False
    positional: list[str] = []
    parsing_options = True

    for arg in argv:
        if parsing_options:
            if arg in _NO_SPACE_FLAGS:
                no_space = True
                continue
            if arg in _CLIPBOARD_FLAGS:
                force_clipboard = True
                continue
            if arg in _NO_COPY_FLAGS:
                no_copy = True
                continue
            if arg in _HELP_FLAGS:
                show_help = True
                continue
            if arg == "--":
                parsing_options = False
                continue
            if arg.startswith("-"):
                raise ValueError(f"unknown option: {arg} (see --help)")
            parsing_options = False
        positional.append(arg)

    if force_clipboard and positional and not show_help:
        raise ValueError("--clipboard cannot be combined with positional text")

    return Config(
        no_space=no_space,
        force_clipboard=force_clipboard,
        no_copy=no_copy,
        show_help=show_help,
        positional=tuple(positional),
    )


def flatten_text(text: str, *, no_space: bool) -> str:
    if not text:
        return ""
    lines = [
        trimmed
        for raw_line in re.split(r"\r\n|\r|\n", text)
        if (trimmed := raw_line.strip(" \t\r"))
    ]
    parts: list[str] = []
    last_index = len(lines) - 1
    for index, line in enumerate(lines):
        if index < last_index:
            line = _CONTINUATION_RE.sub("", line)
        if line:
            parts.append(line)
    separator = "" if no_space else " "
    return separator.join(parts)


def run_clip1(
    config: Config,
    *,
    read_clipboard: Callable[[], str],
    write_clipboard: Callable[[str], None],
    read_stdin: Callable[[], str],
    stdin_is_tty: bool,
) -> str:
    if config.force_clipboard:
        raw = read_clipboard()
    elif config.positional:
        raw = " ".join(config.positional)
    elif not stdin_is_tty:
        raw = read_stdin()
    else:
        raw = read_clipboard()

    cleaned = flatten_text(raw, no_space=config.no_space)
    if not cleaned:
        raise ValueError("input is empty")

    if not config.no_copy:
        write_clipboard(cleaned)

    return cleaned


def _retry(operation: Callable[[], T], *, attempts: int = 10, delay_s: float = 0.1) -> T:
    for attempt in range(attempts):
        try:
            return operation()
        except OSError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay_s)
    raise AssertionError("unreachable")


def _windows_clipboard_apis():
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = ctypes.c_void_p
    user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p

    return ctypes, user32, kernel32


def _win32_read_clipboard() -> str:
    cf_unicodetext = 13
    ctypes, user32, kernel32 = _windows_clipboard_apis()

    def read_once() -> str:
        if not user32.OpenClipboard(None):
            raise OSError(ctypes.get_last_error(), "OpenClipboard failed")
        try:
            if not user32.IsClipboardFormatAvailable(cf_unicodetext):
                return ""
            handle = user32.GetClipboardData(cf_unicodetext)
            if not handle:
                return ""
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                raise OSError(ctypes.get_last_error(), "GlobalLock failed")
            try:
                return ctypes.wstring_at(ptr)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()

    return _retry(read_once)


def _win32_write_clipboard(text: str) -> None:
    cf_unicodetext = 13
    gmem_moveable = 0x0002
    encoded = (text + "\0").encode("utf-16-le")
    ctypes, user32, kernel32 = _windows_clipboard_apis()

    def write_once() -> None:
        if not user32.OpenClipboard(None):
            raise OSError(ctypes.get_last_error(), "OpenClipboard failed")
        try:
            if not user32.EmptyClipboard():
                raise OSError(ctypes.get_last_error(), "EmptyClipboard failed")
            handle = kernel32.GlobalAlloc(gmem_moveable, len(encoded))
            if not handle:
                raise OSError(ctypes.get_last_error(), "GlobalAlloc failed")
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                err = ctypes.get_last_error()
                kernel32.GlobalFree(handle)
                raise OSError(err, "GlobalLock failed")
            try:
                ctypes.memmove(ptr, encoded, len(encoded))
            finally:
                kernel32.GlobalUnlock(handle)
            if not user32.SetClipboardData(cf_unicodetext, handle):
                err = ctypes.get_last_error()
                kernel32.GlobalFree(handle)
                raise OSError(err, "SetClipboardData failed")
        finally:
            user32.CloseClipboard()

    _retry(write_once)


def _is_wsl() -> bool:
    return bool(os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP"))


def _wsl_win_clip_path() -> str:
    home = os.environ.get("HOME", "")
    return os.path.join(home, "git", "agent-skills", "skills", "windows-env", "win-clipboard")


def _run_subprocess(argv: Sequence[str], *, input_text: str | None = None) -> str:
    completed = subprocess.run(
        list(argv),
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip() or f"exit {completed.returncode}"
        raise RuntimeError(f"clipboard command failed ({argv[0]}): {detail}")
    return completed.stdout


def read_clipboard() -> str:
    if os.name == "nt":
        return _win32_read_clipboard()

    if _is_wsl():
        win_clip = _wsl_win_clip_path()
        if os.path.isfile(win_clip) and os.access(win_clip, os.X_OK):
            return _run_subprocess([win_clip, "get"])
        if pwsh := shutil.which("pwsh.exe"):
            ps_cmd = (
                "for ($i = 0; $i -lt 10; $i++) {"
                " try {"
                " $v = Get-Clipboard -Raw -ErrorAction Stop;"
                " if ($null -ne $v) { [Console]::Out.Write([string]$v) };"
                " exit 0"
                " } catch {"
                " if ($i -eq 9) { throw };"
                " Start-Sleep -Milliseconds 100"
                " }"
                " }"
            )
            return _run_subprocess(
                [pwsh, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", ps_cmd]
            ).replace("\r", "")
        raise RuntimeError("no WSL clipboard reader found (expected win-clipboard or pwsh.exe)")

    if os.environ.get("WAYLAND_DISPLAY") and (wl_paste := shutil.which("wl-paste")):
        return _run_subprocess([wl_paste, "--no-newline"])
    if xclip := shutil.which("xclip"):
        return _run_subprocess([xclip, "-selection", "clipboard", "-o"])
    if xsel := shutil.which("xsel"):
        return _run_subprocess([xsel, "--clipboard", "--output"])
    if pbpaste := shutil.which("pbpaste"):
        return _run_subprocess([pbpaste])
    raise RuntimeError("no supported clipboard reader found (expected wl-paste, xclip, xsel, or pbpaste)")


def write_clipboard(text: str) -> None:
    if os.name == "nt":
        _win32_write_clipboard(text)
        return

    if _is_wsl():
        win_clip = _wsl_win_clip_path()
        if os.path.isfile(win_clip) and os.access(win_clip, os.X_OK):
            _run_subprocess([win_clip, "set"], input_text=text)
            return
        if pwsh := shutil.which("pwsh.exe"):
            ps_cmd = (
                "$text = [Console]::In.ReadToEnd();"
                " for ($i = 0; $i -lt 10; $i++) {"
                " try {"
                " Set-Clipboard -Value $text -ErrorAction Stop;"
                " exit 0"
                " } catch {"
                " if ($i -eq 9) { throw };"
                " Start-Sleep -Milliseconds 100"
                " }"
                " }"
            )
            _run_subprocess(
                [pwsh, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
                input_text=text,
            )
            return
        if clip_exe := shutil.which("clip.exe"):
            _run_subprocess([clip_exe], input_text=text)
            return
        raise RuntimeError("no WSL clipboard writer found (expected win-clipboard, pwsh.exe, or clip.exe)")

    if os.environ.get("WAYLAND_DISPLAY") and (wl_copy := shutil.which("wl-copy")):
        _run_subprocess([wl_copy], input_text=text)
        return
    if xclip := shutil.which("xclip"):
        _run_subprocess([xclip, "-selection", "clipboard", "-i"], input_text=text)
        return
    if xsel := shutil.which("xsel"):
        _run_subprocess([xsel, "--clipboard", "--input"], input_text=text)
        return
    if pbcopy := shutil.which("pbcopy"):
        _run_subprocess([pbcopy], input_text=text)
        return
    raise RuntimeError("no supported clipboard writer found (expected wl-copy, xclip, xsel, or pbcopy)")


def main(argv: Sequence[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        config = parse_args(args)
        if config.show_help:
            print(format_usage())
            return 0
        cleaned = run_clip1(
            config,
            read_clipboard=read_clipboard,
            write_clipboard=write_clipboard,
            read_stdin=sys.stdin.read,
            stdin_is_tty=sys.stdin.isatty(),
        )
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"clip1: {exc}", file=sys.stderr, flush=True)
        return 1

    print(cleaned)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
