"""Read-only PATH audit for the installed workspace, not a bootstrap dependency."""
import csv
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).parent
WINDOWS = os.name == "nt"


def candidates(command, directories):
    """Find distinct launch locations; don't count aliases of the same directory."""
    suffixes = (".ps1", ".exe", ".cmd", ".bat") if WINDOWS else ("",)
    seen = set()
    for directory in directories:
        for suffix in suffixes:
            path = directory / (command + suffix)
            if path.is_file() and os.access(path, os.X_OK):
                actual = path.resolve()
                if actual not in seen:
                    seen.add(actual)
                    yield path
                break


def main():
    platform = "windows" if WINDOWS else "debian"
    # Empty Unix PATH entries search the current directory in place.
    directories = [Path(p) if p else Path.cwd() for p in os.get_exec_path() if p or not WINDOWS]
    failed = False
    with (ROOT / "tools.tsv").open(encoding="utf-8") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            command, source = row["command"], row[platform]
            if source == "-":
                continue
            expected = Path(os.path.expandvars(source)).expanduser()
            paths = list(candidates(command, directories))
            matched = bool(paths) and paths[0].parent.match(str(expected))
            if not matched:
                print(f"DRIFT {command}: {paths[0] if paths else 'missing'}; expected {expected}")
                failed = True
            else:
                print(f"{command}: {paths[0]}")
            if matched and command == "node":
                lock = (ROOT / "bootstrap-versions.env").read_text(encoding="utf-8")
                major = next(line.split("=")[1].split(".")[0] for line in lock.splitlines()
                             if line.startswith("NODE_VERSION="))
                version = subprocess.check_output([paths[0], "--version"], text=True).strip()
                print(f"  {version} (expected v{major}.x)")
                failed |= not version.startswith(f"v{major}.")
            for shadow in paths[1:]:
                print(f"  also on PATH: {shadow}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
