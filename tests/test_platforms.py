"""Platform boundaries and login PATH contracts."""
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _helpers import ChezmoiFixture, IS_LINUX


class PlatformTests(unittest.TestCase):
    def test_managed_paths(self):
        for system, kernel, wsl in [
            ("windows", "", False),
            ("linux", "6.12.0-amd64", False),
            ("linux", "6.18.0-microsoft-standard-WSL2", True),
        ]:
            with self.subTest(kernel=kernel), ChezmoiFixture(system) as f:
                result = f.chezmoi(["managed"], kernel_release=kernel)
                paths = set(result.stdout.replace("\\", "/").splitlines())
                for path in (".profile", ".config/direnv", ".config/environment.d",
                             ".config/systemd/user/ssh-agent.socket",
                             ".local/lib/credential-login.sh", ".local/bin/pimin"):
                    self.assertEqual(path in paths, system == "linux", path)
                for path in (
                    ".local/bin/winapp",
                    ".local/lib/winapp.py",
                    ".config/environment.d/20-wsl-interop.conf",
                ):
                    self.assertEqual(path in paths, wsl, path)
                self.assertEqual(".local/bin/pimin.ps1" in paths, system == "windows")
                for name in ("mcfly-import", "mcfly-export"):
                    self.assertNotIn(".local/bin/" + name, paths)

    @unittest.skipUnless(IS_LINUX, "Debian shell startup")
    def test_repeated_login_and_noninteractive_bash(self):
        with ChezmoiFixture() as f:
            local = f.home / ".local/bin"
            local.mkdir(parents=True)
            (f.home / "bin").mkdir()
            f.chezmoi(["apply", "--exclude=scripts", f.home / ".profile", f.home / ".bashrc"])
            for shell, startup in [("sh", ".profile"), ("bash", ".profile"), ("bash", ".bashrc")]:
                with self.subTest(shell=shell, startup=startup):
                    result = subprocess.run(
                        [shell, "-c", f'. ~/{startup}; . ~/{startup}; printf %s "$PATH"'],
                        env={"HOME": str(f.home), "PATH": f"{os.defpath}:{local}:{local}"}, text=True,
                        capture_output=True, check=True,
                    )
                    entries = result.stdout.split(":")
                    self.assertEqual(entries[0], str(local))
                    self.assertEqual(entries.count(str(local)), 1)
                    self.assertEqual(entries.count(str(f.home / "bin")), int(startup == ".profile"))

    @unittest.skipUnless(IS_LINUX, "Linux systemd user mask")
    def test_ssh_agent_socket_masked(self):
        with ChezmoiFixture("linux") as f:
            socket_path = f.home / ".config/systemd/user/ssh-agent.socket"
            f.chezmoi(["apply", "--exclude=scripts", "--parent-dirs", socket_path])
            self.assertTrue(socket_path.is_symlink())
            self.assertEqual(os.readlink(socket_path), "/dev/null")

    @unittest.skipUnless(IS_LINUX, "Linux systemd environment.d")
    def test_wsl_interop_environment_d(self):
        generator = Path(
            "/usr/lib/systemd/user-environment-generators/30-systemd-environment-d-generator"
        )
        with ChezmoiFixture("linux") as f:
            local_bin_conf = f.home / ".config/environment.d/10-local-bin.conf"
            wsl_conf = f.home / ".config/environment.d/20-wsl-interop.conf"
            f.chezmoi(
                ["apply", "--exclude=scripts", "--parent-dirs", local_bin_conf, wsl_conf],
                kernel_release="6.18.0-microsoft-standard-WSL2",
            )
            rendered = wsl_conf.read_text(encoding="utf-8")
            self.assertIn("WSL_INTEROP=${WSL_INTEROP:-/run/WSL/1_interop}", rendered)
            if not generator.exists():
                return

            def run_generator(extra_env: dict[str, str]) -> dict[str, str]:
                env = {
                    "HOME": str(f.home),
                    "PATH": "/usr/local/bin:/usr/bin",
                    "XDG_CONFIG_HOME": str(f.home / ".config"),
                    **extra_env,
                }
                result = subprocess.run(
                    [str(generator)],
                    env=env,
                    text=True,
                    capture_output=True,
                    check=True,
                )
                parsed: dict[str, str] = {}
                for line in result.stdout.splitlines():
                    if "=" not in line:
                        continue
                    key, val = line.split("=", 1)
                    if len(val) >= 2 and val[0] == val[-1] == '"':
                        val = val[1:-1]
                    parsed[key] = val
                return parsed

            fresh = run_generator({})
            self.assertEqual(fresh["WSL_INTEROP"], "/run/WSL/1_interop")
            self.assertTrue(
                fresh["PATH"].startswith(f"{f.home}/.local/bin:/usr/local/bin:/usr/bin"),
                fresh["PATH"],
            )
            if Path("/mnt/c/Windows/System32").is_dir():
                self.assertIn("/mnt/c/Windows/System32", fresh["PATH"].split(":"))
            self.assertNotIn("/mnt/c/Windows/System32/Wbem", fresh["PATH"].split(":"))
            self.assertNotIn("/mnt/c/Program Files/WSL", fresh["PATH"].split(":"))

            preserved = run_generator(
                {"WSL_INTEROP": "/run/WSL/999_interop", "WSL_DISTRO_NAME": "CustomDistro"}
            )
            self.assertEqual(preserved["WSL_INTEROP"], "/run/WSL/999_interop")
            self.assertEqual(preserved["WSL_DISTRO_NAME"], "CustomDistro")

    @unittest.skipUnless(IS_LINUX, "Linux systemd environment.d")
    def test_wsl_interop_respects_wsl_conf(self):
        generator = Path(
            "/usr/lib/systemd/user-environment-generators/30-systemd-environment-d-generator"
        )

        def run_generator(home: Path) -> dict[str, str]:
            result = subprocess.run(
                [str(generator)],
                env={
                    "HOME": str(home),
                    "PATH": "/usr/local/bin:/usr/bin",
                    "XDG_CONFIG_HOME": str(home / ".config"),
                },
                text=True,
                capture_output=True,
                check=True,
            )
            parsed: dict[str, str] = {}
            for line in result.stdout.splitlines():
                if "=" not in line:
                    continue
                key, val = line.split("=", 1)
                if len(val) >= 2 and val[0] == val[-1] == '"':
                    val = val[1:-1]
                parsed[key] = val
            return parsed

        with ChezmoiFixture("linux") as f:
            local_bin_conf = f.home / ".config/environment.d/10-local-bin.conf"
            target = f.home / ".config/environment.d/20-wsl-interop.conf"
            wsl_conf = f.root / "wsl.conf"

            with mock.patch.dict(os.environ, {"DOTFILES_WSL_CONF": str(wsl_conf)}):
                wsl_conf.write_text("[interop]\nenabled=false\n", encoding="utf-8")
                f.chezmoi(
                    ["apply", "--exclude=scripts", "--parent-dirs", local_bin_conf, target],
                    kernel_release="6.18.0-microsoft-standard-WSL2",
                )
                disabled = target.read_text(encoding="utf-8")
                self.assertNotIn("WSL_INTEROP=", disabled)
                self.assertNotIn("WSL_DISTRO_NAME=", disabled)
                self.assertNotIn("PATH=", disabled)
                if generator.exists():
                    env_disabled = run_generator(f.home)
                    self.assertNotIn("WSL_INTEROP", env_disabled)
                    self.assertFalse(
                        any(p.startswith("/mnt/c/") for p in env_disabled["PATH"].split(":")),
                        env_disabled["PATH"],
                    )

                wsl_conf.write_text(
                    "[interop]\nenabled=true\nappendWindowsPath=false\n", encoding="utf-8"
                )
                f.chezmoi(
                    ["apply", "--exclude=scripts", "--parent-dirs", target],
                    kernel_release="6.18.0-microsoft-standard-WSL2",
                )
                no_path = target.read_text(encoding="utf-8")
                self.assertIn("WSL_INTEROP=${WSL_INTEROP:-/run/WSL/1_interop}", no_path)
                self.assertNotIn("PATH=", no_path)
                if generator.exists():
                    env_no_path = run_generator(f.home)
                    self.assertEqual(env_no_path["WSL_INTEROP"], "/run/WSL/1_interop")
                    self.assertFalse(
                        any(p.startswith("/mnt/c/") for p in env_no_path["PATH"].split(":")),
                        env_no_path["PATH"],
                    )

                wsl_conf.write_text("[interop]\nenabled=maybe\n", encoding="utf-8")
                bad = f.chezmoi(
                    ["execute-template", "--file", f"{Path(__file__).resolve().parents[1]}/home/dot_config/environment.d/20-wsl-interop.conf.tmpl"],
                    check=False,
                    kernel_release="6.18.0-microsoft-standard-WSL2",
                )
                self.assertNotEqual(bad.returncode, 0)
