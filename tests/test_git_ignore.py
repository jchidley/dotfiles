"""Tests for global and repository Git ignore layers."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _helpers import REPO_ROOT  # noqa: E402

GENERATED = [
    "tests/__pycache__/helper.cpython-313.pyc",
    "pkg/helper.pyc",
    ".venv/bin/activate",
    ".ruff_cache/data",
    "crate/target/debug/tool",
    "node_modules/pkg/index.js",
    "app/tsconfig.tsbuildinfo",
    ".lake/packages/lib/file",
]
VISIBLE = [
    "src/main.rs",
    "tests/helper.py",
    "Cargo.lock",
    "uv.lock",
    "package-lock.json",
    "pnpm-lock.yaml",
    "lake-manifest.json",
    "lean-toolchain",
    "rust-toolchain.toml",
    ".python-version",
    ".envrc",
    ".env.example",
    ".env.sample",
    ".env.template",
    "AGENTS.md",
    ".vscode/settings.json",
    "home/dot_config/git/ignore",
    "home/private_dot_pi/agent/private_settings.json.tmpl",
    "scripts/bootstrap/bootstrap-versions.env",
]
LAYER_EXTRA = {
    "global": ["Desktop.ini", "src/file.swp", ".DS_Store", "pkg/.tox/log", "src/main.rs.bk"],
    "repository": [".env", "app/.env.local", "local.key", "coverage/index.html", "run.log"],
}


class GitIgnoreTests(unittest.TestCase):
    def test_ignores_generated_files_and_keeps_project_inputs_visible(self) -> None:
        for layer, extra in LAYER_EXTRA.items():
            with self.subTest(layer=layer):
                with tempfile.TemporaryDirectory(prefix="dotfiles-ignore-") as tmp:
                    cwd = Path(tmp)
                    excludes = cwd / "excludes"
                    # Use a fresh index and an explicit excludes file so neither layer can mask the other.
                    if layer == "global":
                        shutil.copyfile(REPO_ROOT / "home" / "dot_config" / "git" / "ignore", excludes)
                    else:
                        excludes.write_text("", encoding="utf-8")
                        shutil.copyfile(REPO_ROOT / ".gitignore", cwd / ".gitignore")

                    init = subprocess.run(
                        ["git", "init", "--quiet"],
                        cwd=cwd,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(init.returncode, 0, init.stderr)

                    ignored = [*GENERATED, *extra]
                    payload = "\0".join([*ignored, *VISIBLE]) + "\0"
                    check = subprocess.run(
                        ["git", "-c", f"core.excludesFile={excludes}", "check-ignore", "--stdin", "-z"],
                        cwd=cwd,
                        input=payload,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(check.returncode, 0, check.stderr)
                    self.assertEqual([item for item in check.stdout.split("\0") if item], ignored)


if __name__ == "__main__":
    unittest.main()
