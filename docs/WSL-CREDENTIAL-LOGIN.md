# Windows and WSL credential login

## Normal use

Visible local Linux Bash and Windows PowerShell 7 profiles reuse the same GPG and SSH window when they use the same Linux vault. The first shell prompts for the passphrase. Opening another shell, including non-login Bash or a Herdr `pwsh -NoExit -Command` pane, loads the approved secrets without prompting or extending the 20-hour deadline. The next shell prompts again after expiry, an agent restart or early loss of the cached passphrase.

Set `AK_PROFILE_REFRESH=0` in the launching environment for cached-only startup. SSH sessions are also cached-only by default. Hidden shells, redirected sessions and one-shot PowerShell commands do not initiate a prompt. Only the Linux credential coordinator requests pinentry.

- Bash runs direnv immediately after selecting the startup directory, then on prompts. The reviewed `~/.envrc` applies within its normal direnv scope and must be allowed. After cancellation, retry with `credential-unlock`; `credential-reset` always requests a fresh window.
- PowerShell uses the distro named in `~/.config/ak/vault.conf` for both the interactive unlock check and the separate cached import of the Windows `~/.envrc` allowlist. Directory changes refresh exports without prompting. Managed exports clear at the session deadline or on failed refresh. Retry with `Import-AkExportProfile -RefreshGpg` or use `Import-AkExportProfile` for cached access.

## GitHub access for agents

Windows is the trusted host. Windows Git uses Git Credential Manager for HTTPS, and Windows `gh` uses its native keyring. WSL does not borrow either credential. In a trusted WSL login, the managed direnv profile requests the GitHub token from AK; Git for github.com and gist.github.com delegates HTTPS authentication to `gh`. The vault window does not disable a GitHub token still present in a shell or tool environment. Use a provider-expiring token in AK. Do not use `gh auth login` to create a second, persistent WSL login. Without the token, authenticated operations should fail rather than fall back to a plaintext `hosts.yml` credential.

Choose isolation at launch. A local-only agent can edit, diff and commit without GitHub credentials. Do not start an isolated agent with the whole trusted direnv environment or expose Windows drives/interop, AK/GPG/SSH agent sockets, or the trusted home directory. Give a run that needs GitHub only the repository access and lifetime its work requires; a trusted host process can push its reviewed commits instead. A token already passed to a process remains usable until GitHub expires or revokes it, even after the local unlock window closes.

## Ownership

- `dot_bashrc.tmpl` supplies the standard Bash entrypoint and loads `~/.bashrc_custom`; it no longer embeds a duplicate custom configuration.
- `dot_bashrc_custom` checks the shared credential window and initializes cached-only direnv exports.
- `scripts/configure-windows-terminal.ps1` manages Debian4's explicit login-Bash launch without imposing Bash on other distros such as Alpine.
- `dot_local/lib/credential-login.sh` owns prompt eligibility, serialization and the fixed deadline.
- `dot_local/lib/credential-agent.sh` owns the persistent OpenSSH agent and key loading.
- AK's `bin/ak` permits pinentry only for the coordinator's explicit `AK_INTERACTIVE_UNLOCK=1` opt-in with a usable terminal. Other `get` calls fail promptly if locked.
- `Documents/PowerShell/ak-profile.ps1` runs the unlock check directly on the console with `wsl.exe` and uses `windows-env` only for buffered, noninteractive reads.

The existing GPG key, SSH identity and encrypted AK store are unchanged. No password is written into the session record.

## Timing and restart behavior

The GPG configuration retains 72,000-second default and maximum cache limits. A reset removes the managed SSH identity, restarts the user's GPG agent and unlocks the vault before loading SSH. This clears old cached passphrases, not keys or encrypted files. It can interrupt GPG operations in other terminals. Concurrent startups share the Linux login lock so only the first needs to prompt.

The deadline is measured from before the prompt, using monotonic uptime and boot identity. Time spent answering the prompt consumes part of the window, so SSH cannot receive an extra 20 hours after a long prompt. It is a maximum shared window, not a claim that the two independent agents expire in the same millisecond.

Before reusing a window, `credential-unlock` checks that AK can still decrypt the SSH credential without prompting. It discards the result. If GPG has lost the passphrase, a live agent and a loaded SSH identity are not enough: the coordinator starts a new window. Otherwise, it leaves the loaded SSH key and deadline alone. If the key needs reloading within the window, it receives only the remaining lifetime. The session record also identifies the GPG agent process and start time; a detected restart causes a fresh window at the next visible login. This is not a background monitor: manually killing GPG mid-session does not immediately remove a key from the separate SSH agent. Its original deadline still applies.

## Why the old startup hung

WSL's systemd integration starts an internal `login -f <user>` session. An internal shell can be interactive and have a pseudo-terminal while its terminal type is `dumb`. Those two checks alone did not distinguish it from a real user terminal.

The observed hidden chain was `init-systemd -> login -> bash -> direnv -> ak -> gpg -> pinentry`, while a visible terminal waited behind it during SSH loading. Hidden/headless shells now do not start credential login or direnv. AK's cached-only default additionally protects background consumers and already-running old shells.

Reference: https://github.com/microsoft/WSL/blob/master/doc/docs/technical-documentation/systemd.md#user-sessions

## Validation

From WSL, with the reviewed AK source path and PowerShell 7 available:

```bash
bash tests/credential-agent/run.sh /path/to/ak/bin/ak
bash tests/powershell-ak/run.sh
bash scripts/bootstrap/test-bootstrap.sh
```

The suite checks PTY visibility, fixed/remaining SSH lifetime, expiry, failed unlock and concurrent logins. A real-agent fixture uses its own GPG keyring, SSH key, synthetic pinentry and five-second cache. It never clears the operator's agent. Production cold-start and visible passphrase entry still require owner observation; the tests do not shut down WSL.

Apply only the reviewed Bash, credential helper and PowerShell profile targets through chezmoi. A source-file edit is not evidence of deployment. Do not run a blanket apply to pick up unrelated pending backup work.

## Historical deployment evidence — 8 September 2026 (before non-login shell support)

Login-only follow-up: Debian4's Windows Terminal command is now `wsl.exe -d Debian4 -u jack --exec bash --login`. Automatic entry excludes SSH sessions and non-login shells; `credential-unlock` remains available there explicitly. Targeted chezmoi apply updated only the custom settings and login helper. The current agents/session deadline were not reset. Rollback is under `~/.local/state/credential-login-fix/login-only.V5T4Bv`; the Windows settings backup is under `%LOCALAPPDATA%/CredentialLoginFix`. Windows and Debian4 chezmoi sources were synchronized for the startup change.

The expanded credential suite, real-agent expiry fixture, bootstrap suite and Windows Terminal tests passed. ShellCheck and `git diff --check` passed. PSScriptAnalyzer reported the same nine pre-existing warnings on both the committed Terminal helper/tests and the changed versions; no clean-lint claim is made for those files.

The targeted startup files and AK cached-only policy were applied in Debian4. Deployed custom settings, login helper and AK executable were independently hashed; `.bashrc` matches its current chezmoi rendering. Rollback files are retained at `/home/jack/.local/state/credential-login-fix/rollback.S7d3H2`.

The previously identified hidden direnv chain was cancelled after ancestry checks, without stopping WSL or disabling SSH loading. Running the deployed `.bashrc` under a hidden-style `TERM=dumb` PTY returned successfully; no pending GPG/pinentry processes remained at that check.

The complete credential-agent suite, bootstrap suite, focused ShellCheck and both repository diff checks passed. The canonical backup fast gate also passed, with log `/var/tmp/credential-login-fast.V7Bwxt.log`. Real owner passphrase entry in a new visible terminal and a full WSL cold start have not been observed after deployment. No backup credential deployment, plaintext-password removal or backup capture was performed as part of this startup fix.
