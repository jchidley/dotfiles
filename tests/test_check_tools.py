"""Exercise the PATH audit with an isolated inventory and search path."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(os.name == "posix", "Unix PATH semantics")
class ToolAuditTests(unittest.TestCase):
    def test_empty_entry_shadows_expected_tool_only_when_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            expected = root / "bin"
            expected.mkdir()
            audit = Path(__file__).resolve().parents[1] / "scripts/bootstrap/check-tools.py"
            shutil.copy(audit, root)
            (root / "tools.tsv").write_text(f"command\tdebian\nprobe\t{expected}\n")
            for directory in (root, expected):
                tool = directory / "probe"
                tool.touch(mode=0o755)
            for path, status, shadow in [
                (f":{expected}", 1, expected / "probe"),
                (f"{expected}:", 0, root / "probe"),
            ]:
                with self.subTest(path=path):
                    result = subprocess.run(
                        [sys.executable, audit.name], cwd=root, env={**os.environ, "PATH": path},
                        capture_output=True, text=True,
                    )
                    self.assertEqual(result.returncode, status, result.stderr)
                    self.assertEqual("DRIFT probe:" in result.stdout, bool(status))
                    self.assertIn(f"also on PATH: {shadow}", result.stdout)
