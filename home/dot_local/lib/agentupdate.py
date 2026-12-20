"""Update installed agent CLIs (default: pi, agy, codex, claude)."""

from __future__ import annotations

from dataclasses import dataclass
import os
import shutil
import subprocess
import sys
from typing import Callable, Sequence

DEFAULT_AGENTS: tuple[str, ...] = ("pi", "agy", "codex", "claude")
WINDOWS_EXTENSIONS: tuple[str, ...] = (".exe", ".ps1", ".cmd", ".bat", ".com")
_NO_EXTENSIONS_FLAGS = frozenset({"--no-extensions", "-NoExtensions", "-noextensions"})
_FAIL_FAST_FLAGS = frozenset({"--fail-fast", "-FailFast", "-failfast"})
_HELP_FLAGS = frozenset({"-h", "--help", "-Help", "-help"})


@dataclass(frozen=True)
class Config:
    targets: tuple[str, ...]
    explicit_mode: bool
    include_extensions: bool
    fail_fast: bool
    show_help: bool


@dataclass(frozen=True)
class AgentResult:
    agent: str
    status: str
    failed: bool


def format_usage() -> str:
    return (
        "Usage: agentupdate [OPTIONS] [AGENT...]\n"
        "\n"
        "Update installed agent CLIs (default: pi, agy, codex, claude).\n"
        "\n"
        "Options:\n"
        "      --no-extensions  Skip pi extensions (default runs `pi update --all`)\n"
        "      --fail-fast      Stop after the first failed agent\n"
        "  -h, --help           Show this help message"
    )


def parse_args(argv: Sequence[str]) -> Config:
    include_extensions = True
    fail_fast = False
    show_help = False
    requested: list[str] = []
    parsing_options = True

    for arg in argv:
        if parsing_options:
            if arg in _NO_EXTENSIONS_FLAGS:
                include_extensions = False
                continue
            if arg in _FAIL_FAST_FLAGS:
                fail_fast = True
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
        requested.append(arg)

    if show_help:
        return Config(
            targets=DEFAULT_AGENTS,
            explicit_mode=False,
            include_extensions=include_extensions,
            fail_fast=fail_fast,
            show_help=True,
        )

    explicit_mode = bool(requested)
    if explicit_mode:
        targets: list[str] = []
        for agent in requested:
            if agent not in DEFAULT_AGENTS:
                expected = ", ".join(DEFAULT_AGENTS)
                raise ValueError(f"unknown agent: {agent} (expected one of: {expected})")
            if agent not in targets:
                targets.append(agent)
        resolved_targets = tuple(targets)
    else:
        resolved_targets = DEFAULT_AGENTS

    return Config(
        targets=resolved_targets,
        explicit_mode=explicit_mode,
        include_extensions=include_extensions,
        fail_fast=fail_fast,
        show_help=False,
    )


def command_args(agent: str, *, include_extensions: bool) -> tuple[str, ...]:
    if agent == "pi" and include_extensions:
        return ("update", "--all")
    return ("update",)


def format_summary(results: Sequence[AgentResult]) -> str:
    lines = ["Summary:"]
    lines.extend(f"  {result.agent:<8}{result.status}" for result in results)
    return "\n".join(lines)


def run_updates(
    config: Config,
    *,
    resolve: Callable[[str], list[str] | None],
    execute: Callable[[Sequence[str]], int],
    on_header: Callable[[str, bool], None],
    on_error: Callable[[str], None],
) -> tuple[list[AgentResult], int]:
    results: list[AgentResult] = []
    printed_header = False

    for index, agent in enumerate(config.targets):
        resolved = resolve(agent)
        if resolved is None:
            if config.explicit_mode:
                on_error(f"agentupdate: {agent} not found on PATH")
                results.append(AgentResult(agent, "missing (not found)", True))
                if config.fail_fast:
                    for remaining in config.targets[index + 1 :]:
                        results.append(AgentResult(remaining, "not run", False))
                    break
            else:
                on_error(f"agentupdate: {agent} not found on PATH (skipping)")
                results.append(AgentResult(agent, "skipped (not found)", False))
            continue

        args = command_args(agent, include_extensions=config.include_extensions)
        on_header(f"==> {agent} {' '.join(args)}", printed_header)
        printed_header = True

        exit_code = execute([*resolved, *args])
        if exit_code == 0:
            results.append(AgentResult(agent, "ok", False))
        else:
            results.append(AgentResult(agent, f"failed (exit {exit_code})", True))
            if config.fail_fast:
                for remaining in config.targets[index + 1 :]:
                    results.append(AgentResult(remaining, "not run", False))
                break

    overall_exit = 1 if any(result.failed for result in results) else 0
    return results, overall_exit


def resolve_command(
    agent: str,
    *,
    is_windows: bool | None = None,
    path: str | None = None,
    pwsh: str | None = None,
) -> list[str] | None:
    windows = (os.name == "nt") if is_windows is None else is_windows
    if not windows:
        found = shutil.which(agent, path=path)
        return [found] if found is not None else None

    search_path = os.environ.get("PATH", "") if path is None else path
    for entry in search_path.split(os.pathsep):
        directory = entry.strip()
        if not directory:
            continue
        for ext in WINDOWS_EXTENSIONS:
            candidate = os.path.join(directory, f"{agent}{ext}")
            if os.path.isfile(candidate):
                if ext == ".ps1":
                    pwsh_exe = (
                        pwsh
                        or os.environ.get("AGENTUPDATE_PWSH")
                        or shutil.which("pwsh.exe")
                        or "pwsh.exe"
                    )
                    return [pwsh_exe, "-NoLogo", "-NoProfile", "-File", candidate]
                return [candidate]
    return None


def execute_command(argv: Sequence[str]) -> int:
    try:
        completed = subprocess.run(list(argv), check=False)
    except OSError as exc:
        print(f"agentupdate: {argv[0]} failed: {exc}", file=sys.stderr, flush=True)
        return 1
    return completed.returncode


def main(argv: Sequence[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        config = parse_args(args)
    except ValueError as exc:
        print(f"agentupdate: {exc}", file=sys.stderr, flush=True)
        return 1

    if config.show_help:
        print(format_usage())
        return 0

    printed_header = False

    def on_header(header: str, needs_blank_line: bool) -> None:
        nonlocal printed_header
        if needs_blank_line:
            print()
        print(header, flush=True)
        printed_header = True

    def on_error(message: str) -> None:
        print(message, file=sys.stderr, flush=True)

    try:
        results, exit_code = run_updates(
            config,
            resolve=resolve_command,
            execute=execute_command,
            on_header=on_header,
            on_error=on_error,
        )
    except KeyboardInterrupt:
        return 130

    if printed_header:
        print()
    print(format_summary(results))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
