"""Shared test harness helpers for the dotfiles Python test suite."""

from __future__ import annotations

import atexit
import functools
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
LIB_DIR = REPO_ROOT / "home" / "dot_local" / "lib"
IS_LINUX = sys.platform.startswith("linux")
IS_WINDOWS = sys.platform == "win32"

_CACHED_UV: str | None = None


def load_script(
    rel_path: str | Path,
    module_name: str,
    *,
    extra_sys_path: Path | None = None,
):
    """Load a standalone Python script or library module without writing bytecode."""
    sys.dont_write_bytecode = True
    target = REPO_ROOT / rel_path
    if extra_sys_path is not None:
        path_str = str(extra_sys_path)
        if path_str not in sys.path:
            sys.path.insert(0, path_str)
    spec = importlib.util.spec_from_file_location(module_name, target)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def load_lib(name: str):
    """Load a shared Python core from home/dot_local/lib/."""
    return load_script(Path("home/dot_local/lib") / f"{name}.py", name, extra_sys_path=LIB_DIR)


def resolve_uv() -> str:
    """Resolve and cache the host `uv` executable path."""
    global _CACHED_UV
    if _CACHED_UV is not None:
        return _CACHED_UV

    found = shutil.which("uv")
    if found:
        _CACHED_UV = found
        return found

    if IS_WINDOWS:
        result = run_pwsh(
            [
                "-Command",
                "(Get-Command -Name uv -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source",
            ]
        )
        assert result.returncode == 0, result.stderr
        resolved = result.stdout.strip()
        assert resolved, "uv not found via pwsh Get-Command"
        _CACHED_UV = resolved
        return resolved

    raise AssertionError("uv executable not found on PATH")


def uv_env_overrides(real_home: str | None = None) -> dict[str, str]:
    """Return host uv/XDG env vars needed when tests override HOME to a temp dir."""
    home = os.environ.get("HOME") if real_home is None else real_home
    overrides: dict[str, str] = {}
    if xdg := os.environ.get("XDG_DATA_HOME"):
        overrides["XDG_DATA_HOME"] = xdg
    elif home:
        overrides["XDG_DATA_HOME"] = str(Path(home) / ".local" / "share")

    if cache := os.environ.get("UV_CACHE_DIR"):
        overrides["UV_CACHE_DIR"] = cache
    elif home:
        overrides["UV_CACHE_DIR"] = str(Path(home) / ".cache" / "uv")

    if py_dir := os.environ.get("UV_PYTHON_INSTALL_DIR"):
        overrides["UV_PYTHON_INSTALL_DIR"] = py_dir

    return overrides


def ps_single_quote(value: str) -> str:
    """Quote a string as a PowerShell single-quoted literal."""
    return "'" + value.replace("'", "''") + "'"


def run_pwsh(
    args: Sequence[str],
    *,
    input_text: str | None = None,
    env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run PowerShell 7 non-interactively without profiles."""
    return subprocess.run(
        ["pwsh.exe", "-NoLogo", "-NoProfile", "-NonInteractive", *args],
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=dict(env) if env is not None else None,
        check=False,
    )


def write_executable(path: Path, content: str) -> None:
    """Write a UTF-8 LF file and mark it executable on POSIX."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
    if not IS_WINDOWS:
        path.chmod(0o755)


class ChezmoiFixture:
    """Isolated chezmoi state/destination sandbox for testing templates and applies."""

    def __init__(self, os_name: str = "linux", *, prefix: str = "dotfiles-test-") -> None:
        self.os_name = os_name
        self._tmpdir = tempfile.TemporaryDirectory(prefix=prefix)
        self.root = Path(self._tmpdir.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.config = self.root / "chezmoi.toml"
        self.config.write_text("", encoding="utf-8")
        self.state = self.root / "state.bolt"
        self.cache = self.root / "cache"

    def __enter__(self) -> ChezmoiFixture:
        return self

    def __exit__(self, *_: object) -> None:
        self.cleanup()

    def cleanup(self) -> None:
        self._tmpdir.cleanup()

    def chezmoi(
        self,
        args: Sequence[str | Path],
        *,
        input_text: str | None = None,
        check: bool = True,
        include_home_dir: bool = True,
        kernel_release: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        data: dict[str, object] = {"os": self.os_name}
        if kernel_release is not None:
            data["kernel"] = {"osrelease": kernel_release}
        if include_home_dir:
            data["homeDir"] = str(self.home)
        cmd = [
            "chezmoi",
            "--source",
            str(REPO_ROOT),
            "--destination",
            str(self.home),
            "--config",
            str(self.config),
            "--persistent-state",
            str(self.state),
            "--cache",
            str(self.cache),
            "--no-tty",
            "--override-data",
            json.dumps({"chezmoi": data}),
            *[str(a) for a in args],
        ]
        result = subprocess.run(
            cmd,
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if check and result.returncode != 0:
            raise AssertionError(
                f"chezmoi failed (exit {result.returncode}): {' '.join(cmd)}\n{result.stderr}"
            )
        return result


@functools.cache
def rendered_launcher(name: str) -> Path:
    """Render the deployed launcher beside its cores and command aliases."""
    windows = name.endswith(".ps1")
    fixture = ChezmoiFixture("windows" if windows else "linux")
    atexit.register(fixture.cleanup)
    local = fixture.home / ".local"
    source = REPO_ROOT / "home" / "dot_local"
    shutil.copytree(source / "lib", local / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    target = local / "bin" / name
    template = source / "bin" / (name + ".tmpl" if windows else f"executable_{name}.tmpl")
    write_executable(target, fixture.chezmoi(["execute-template", "--file", template]).stdout)
    if name == "clip1.ps1":
        shutil.copyfile(source / "bin/c1.ps1", target.with_name("c1.ps1"))
    return target


def render_chezmoiignore(os_name: str) -> list[str]:
    """Render home/.chezmoiignore for an OS and return active pattern lines."""
    with ChezmoiFixture(os_name, prefix="chezmoiignore-") as fixture:
        result = fixture.chezmoi(
            [
                "execute-template",
                "--file",
                REPO_ROOT / "home" / ".chezmoiignore",
            ],
            include_home_dir=False,
        )
    return [
        line
        for line in result.stdout.splitlines()
        if line and not line.startswith("#")
    ]
