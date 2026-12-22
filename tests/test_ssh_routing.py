"""Tests for home/private_dot_ssh/private_config NUC SSH routing."""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _helpers import IS_WINDOWS, REPO_ROOT, ps_single_quote, run_pwsh  # noqa: E402

SOURCE_PATH = REPO_ROOT / "home" / "private_dot_ssh" / "private_config"

CASES = [
    ("wykh32j", "wykh32j.chidley.home", "wykh32j.chidley.home"),
    ("wykh32j.chidley.home", "wykh32j.chidley.home", "wykh32j.chidley.home"),
    ("wykh32j-wifi", "wykh32j-wifi.chidley.home", "wykh32j.chidley.home"),
    ("wykh32j-wifi.chidley.home", "wykh32j-wifi.chidley.home", "wykh32j.chidley.home"),
    ("wykh32j-eth", "wykh32j-eth.chidley.home", "wykh32j.chidley.home"),
    ("wykh32j-eth.chidley.home", "wykh32j-eth.chidley.home", "wykh32j.chidley.home"),
    ("wykh32j-deb", "wykh32j-deb.chidley.home", "wykh32j-deb.chidley.home"),
    ("wykh32j-deb.chidley.home", "wykh32j-deb.chidley.home", "wykh32j-deb.chidley.home"),
    ("wykh32j-deb.local", "wykh32j-deb.chidley.home", "wykh32j-deb.chidley.home"),
    ("wykh32j-deb-wifi", "wykh32j-deb-wifi.chidley.home", "wykh32j-deb.chidley.home"),
    ("wykh32j-deb-wifi.chidley.home", "wykh32j-deb-wifi.chidley.home", "wykh32j-deb.chidley.home"),
    ("wykh32j-deb-eth", "wykh32j-deb-eth.chidley.home", "wykh32j-deb.chidley.home"),
    ("wykh32j-deb-eth.chidley.home", "wykh32j-deb-eth.chidley.home", "wykh32j-deb.chidley.home"),
    ("wykh32j-win", "wykh32j-win.chidley.home", "wykh32j-win.chidley.home"),
    ("wykh32j-win.chidley.home", "wykh32j-win.chidley.home", "wykh32j-win.chidley.home"),
    ("wykh32j-win-wifi", "wykh32j-win-wifi.chidley.home", "wykh32j-win.chidley.home"),
    ("wykh32j-win-wifi.chidley.home", "wykh32j-win-wifi.chidley.home", "wykh32j-win.chidley.home"),
    ("wykh32j-win-eth", "wykh32j-win-eth.chidley.home", "wykh32j-win.chidley.home"),
    ("wykh32j-win-eth.chidley.home", "wykh32j-win-eth.chidley.home", "wykh32j-win.chidley.home"),
    ("wykh32j-alp", "wykh32j-alp.chidley.home", "wykh32j-alp.chidley.home"),
    ("wykh32j-alp.chidley.home", "wykh32j-alp.chidley.home", "wykh32j-alp.chidley.home"),
    ("wykh32j-alp-wifi", "wykh32j-alp-wifi.chidley.home", "wykh32j-alp.chidley.home"),
    ("wykh32j-alp-wifi.chidley.home", "wykh32j-alp-wifi.chidley.home", "wykh32j-alp.chidley.home"),
    ("wykh32j-alp-eth", "wykh32j-alp-eth.chidley.home", "wykh32j-alp.chidley.home"),
    ("wykh32j-alp-eth.chidley.home", "wykh32j-alp-eth.chidley.home", "wykh32j-alp.chidley.home"),
]


class SshRoutingTests(unittest.TestCase):
    def _ssh_config(self, config_path: Path, host: str) -> dict[str, str]:
        result = subprocess.run(
            ["ssh", "-G", "-F", str(config_path), host],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        parsed: dict[str, str] = {}
        for line in result.stdout.rstrip("\r\n").splitlines():
            key, _, value = line.partition(" ")
            parsed[key] = value
        return parsed

    def test_wykh32j_aliases_use_router_dns_strict_trust_and_ipqos_none(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ssh-routing-") as tmp:
            config_path = Path(tmp) / "config"
            # Exercise managed rules without reading the operator's optional includes.
            content = re.sub(
                r"^Include .*$",
                "",
                SOURCE_PATH.read_text(encoding="utf-8"),
                flags=re.MULTILINE,
            )
            config_path.write_text(content, encoding="utf-8")

            for host, expected_hostname, expected_key_alias in CASES:
                settings = self._ssh_config(config_path, host)
                self.assertEqual(settings.get("hostname"), expected_hostname, host)
                self.assertEqual(settings.get("hostkeyalias"), expected_key_alias, host)
                self.assertEqual(settings.get("user"), "jack", host)
                self.assertNotIn("proxycommand", settings, host)
                self.assertNotIn("proxyjump", settings, host)
                self.assertEqual(settings.get("stricthostkeychecking"), "true", host)
                self.assertRegex(settings.get("userknownhostsfile", ""), r"[\\/]\.ssh[\\/]nuc-known_hosts$", host)
                self.assertEqual(settings.get("checkhostip"), "no", host)
                self.assertEqual(settings.get("updatehostkeys"), "false", host)
                self.assertEqual(settings.get("verifyhostkeydns"), "false", host)
                self.assertEqual(settings.get("identitiesonly"), "yes", host)
                self.assertEqual(settings.get("connecttimeout"), "3", host)
                self.assertEqual(settings.get("ipqos"), "none none", host)

            unrelated = self._ssh_config(config_path, "debian-nuc")
            self.assertEqual(unrelated.get("hostname"), "debian-nuc")
            self.assertNotIn("proxycommand", unrelated)
            self.assertNotIn("hostkeyalias", unrelated)
            self.assertNotEqual(unrelated.get("ipqos"), "none none")

    def test_include_nuc_names_conf_evaluated_unconditionally(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ssh-routing-inc-") as tmp:
            base = Path(tmp)
            included = base / "nuc-names.conf"
            included.write_text(
                "Host other-nuc\n  HostName other-nuc.chidley.home\n  StrictHostKeyChecking yes\n",
                encoding="utf-8",
            )
            if IS_WINDOWS:
                # Windows OpenSSH rejects the inherited OWNER RIGHTS entry on includes.
                result = run_pwsh(["-Command",
                    "$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value; "
                    f"icacls.exe {ps_single_quote(str(included))} /inheritance:r /grant:r \"*${{sid}}:(F)\""
                ])
                self.assertEqual(result.returncode, 0, result.stderr)
            config_path = base / "config"
            text = SOURCE_PATH.read_text(encoding="utf-8")
            text = re.sub(r"^Include ~/\.ssh/local\.conf$", "", text, flags=re.MULTILINE)
            text = re.sub(
                r"^Include ~/\.ssh/nuc-names\.conf$",
                lambda _: f'Include "{included.as_posix()}"',
                text,
                flags=re.MULTILINE,
            )
            config_path.write_text(text, encoding="utf-8")

            settings = self._ssh_config(config_path, "other-nuc")
            self.assertEqual(settings.get("hostname"), "other-nuc.chidley.home")
            self.assertEqual(settings.get("stricthostkeychecking"), "true")


if __name__ == "__main__":
    unittest.main()
