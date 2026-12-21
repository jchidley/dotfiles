"""Tests for home/dot_local/bin/executable_jpi."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _helpers import IS_LINUX, REPO_ROOT, resolve_uv, uv_env_overrides  # noqa: E402

LAUNCHER = REPO_ROOT / "home" / "dot_local" / "bin" / "executable_jpi"

_STUB_BODY = (
    "#!/usr/bin/env bash\n"
    "set -euo pipefail\n"
    'exec "$TEST_UV" run --no-project --offline -- python -c '
    "'import json, os, sys; print(json.dumps({"
    '"args": sys.argv[1:], "cwd": os.getcwd(), '
    '"openai": os.environ.get("OPENAI_API_KEY"), '
    '"unrelated": os.environ.get("PI_TEST_UNRELATED")'
    "})); raise SystemExit(int(os.environ.get(\"PI_TEST_EXIT\") or 0))' \"$@\"\n"
)


@unittest.skipUnless(IS_LINUX, "jpi launcher is Linux-only")
class JpiLauncherTests(unittest.TestCase):
    def _make_fixture(self) -> tuple[Path, Path]:
        tmpdir = tempfile.TemporaryDirectory(prefix="jpi-")
        self.addCleanup(tmpdir.cleanup)
        root = Path(tmpdir.name)
        home = root / "home #?% spaces"
        checkout = home / "git" / "pi-mono"
        checkout.mkdir(parents=True)
        # Deliberately non-executable: jpi must invoke the maintained launcher via Bash.
        stub = checkout / "pi-test.sh"
        with stub.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(_STUB_BODY)
        stub.chmod(0o644)
        return root, home

    def _run(
        self,
        root: Path,
        home: Path,
        args: list[str] | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        env = {
            **os.environ,
            **uv_env_overrides(),
            "HOME": str(home),
            "TEST_UV": resolve_uv(),
            "OPENAI_API_KEY": "fake-openai",
            "PI_TEST_UNRELATED": "keep",
        }
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            ["bash", str(LAUNCHER), *(args or [])],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )

    def _output(self, result: subprocess.CompletedProcess[str]) -> dict[str, object]:
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_delegates_literal_arguments_and_preserves_cwd_and_env(self) -> None:
        root, home = self._make_fixture()
        for args in ([], ["--print", "a b", "", "*", 'quote"', "--help"]):
            self.assertEqual(
                self._output(self._run(root, home, args)),
                {
                    "args": args,
                    "cwd": str(root),
                    "openai": "fake-openai",
                    "unrelated": "keep",
                },
            )

    def test_no_env_forwarded_untouched(self) -> None:
        root, home = self._make_fixture()
        args = ["--print", "--no-env", "hello world", "--no-env"]
        data = self._output(self._run(root, home, args))
        self.assertEqual(data["args"], args)
        self.assertEqual(data["openai"], "fake-openai")

    def test_propagates_development_launcher_exit_status(self) -> None:
        root, home = self._make_fixture()
        self.assertEqual(self._run(root, home, extra_env={"PI_TEST_EXIT": "23"}).returncode, 23)

    def test_missing_launcher_fails_with_actionable_error(self) -> None:
        root, _ = self._make_fixture()
        missing_home = root / "missing"
        result = self._run(root, missing_home)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stderr,
            f"jpi: missing development launcher: {missing_home}/git/pi-mono/pi-test.sh; restore the Pi development checkout.\n",
        )
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
