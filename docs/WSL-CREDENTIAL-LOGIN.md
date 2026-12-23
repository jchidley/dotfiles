# Windows and WSL credential login

## Normal use

Visible local Linux Bash and Windows PowerShell 7 profiles reuse the same GPG and SSH window when they use the same Linux vault. The first shell prompts for the passphrase. Opening another shell, including non-login Bash or a Herdr `pwsh -NoExit -Command` pane, loads the approved secrets without prompting or extending the 20-hour deadline. The next shell prompts again after expiry, an agent restart or early loss of the cached passphrase.

Set `AK_PROFILE_REFRESH=0` in the launching environment for cached-only startup. SSH sessions are also cached-only by default. Hidden shells, redirected sessions and one-shot PowerShell commands do not initiate a prompt. Only the Linux credential coordinator requests pinentry.

- Bash runs direnv immediately after selecting the startup directory, then on prompts. The reviewed `~/.envrc` applies within its normal direnv scope and must be allowed. After cancellation, retry with `credential-unlock`; `credential-reset` always requests a fresh window.
- PowerShell uses the distro named in `~/.config/ak/vault.conf` for both the interactive unlock check and the separate cached import of the Windows `~/.envrc` allowlist. Directory changes refresh exports without prompting. Managed exports clear at the session deadline or on failed refresh. Retry with `Import-AkExportProfile -RefreshGpg` or use `Import-AkExportProfile` for cached access.

## GitHub access for agents

Windows is the trusted host. Windows Git uses Git Credential Manager for HTTPS, and Windows `gh` uses its native keyring. WSL does not borrow either credential. `github` is not listed in `~/.envrc`, so PowerShell does not shadow Windows `gh` with the AK token. On Linux/WSL, Git for `github.com` and `gist.github.com` calls `~/.local/bin/ak-git-credential`, and `~/.local/bin/gh` wraps `/usr/bin/gh`; both retrieve `github` on demand from cached-only AK within the 20-hour GPG window without exporting `GITHUB_TOKEN` into the ambient shell. Linux Git sets `[credential] interactive = never`, and `ak-git-credential` emits `quit=1` when locked or disabled (`AK_GITHUB_DISABLED=1`), so headless operations fail fast instead of hanging. Keep `~/.config/gh/hosts.yml` absent or free of tokens; do not use `gh auth login` to create a second, persistent WSL login. The vault window does not disable a GitHub token already passed directly to a process. Use a provider-expiring token in AK.

Choose isolation at launch. A local-only agent can edit, diff and commit without GitHub credentials. Do not start an isolated agent with the whole trusted direnv environment or expose Windows drives/interop, AK/GPG/SSH agent sockets, or the trusted home directory. Give a run that needs GitHub only the repository access and lifetime its work requires; a trusted host process can push its reviewed commits instead. A token already passed to a process remains usable until GitHub expires or revokes it, even after the local unlock window closes.

## GitHub HTTPS on a Linux machine without a local SSH identity

After AK initialization, run `ak set github` in the target terminal and enter the
machine's GitHub token at the hidden prompt. The service name is `github`, not
`git`. The encrypted file belongs to that machine's vault. Other AK services
can be provisioned separately with `ak set <service>` as needed.

```bash
credential-unlock && git -C ~/git/agent-skills ls-remote --exit-code origin HEAD
```

With no usable SSH identity and AK passphrase pair, login unlocks the GitHub
entry instead, without loading an SSH key. An empty vault returns an error.
`bash scripts/bootstrap/check-credentials.sh` reports file presence and GPG
cache metadata without decrypting credentials. It does not test GitHub access.

## Recover a stale Linux AK checkout

Bootstrap clones AK separately and skips existing checkouts. If Git reports a
missing `ak-git-credential`, update the public AK repository without invoking
the missing helper, then rerun chezmoi to restore the link:

```bash
git -C ~/git/ak -c credential.helper= pull --ff-only https://github.com/jchidley/ak.git main &&
  chezmoi apply
```

The helper override lasts for that command only. A full Linux `chezmoi apply`
checks the executable and creates a missing link before installing Git config.

## Ownership

- `home/dot_bashrc.tmpl` supplies the standard Bash entrypoint and loads `~/.bashrc_custom`; it no longer embeds a duplicate custom configuration.
- `home/dot_bashrc_custom` checks the shared credential window and initializes cached-only direnv exports.
- `scripts/configure-windows-terminal.ps1` manages the configured Debian WSL distro's explicit login-Bash launch without imposing Bash on other distros such as Alpine.
- `home/dot_local/lib/credential-login.sh` owns prompt eligibility, serialization and the fixed deadline.
- `home/dot_local/lib/credential-agent.sh` owns the persistent OpenSSH agent and key loading.
- `home/dot_config/systemd/user/symlink_ssh-agent.socket` masks Debian's user `ssh-agent.socket` so `credential-agent.sh` owns the sole OpenSSH agent on Linux/WSL.
- `home/dot_local/bin/executable_gh` wraps `/usr/bin/gh` on Linux/WSL to supply `GITHUB_TOKEN` on demand from cached-only AK.
- `home/dot_gitconfig.tmpl` configures Git Credential Manager on Windows and `[credential] interactive = never` plus `ak-git-credential` for `github.com` and `gist.github.com` on Linux.
- AK's `bin/ak-git-credential` supplies cached-only GitHub HTTPS credentials to Git and emits `quit=1` when locked or disabled.
- AK's `bin/ak` permits pinentry only for the coordinator's explicit `AK_INTERACTIVE_UNLOCK=1` opt-in with a usable terminal. Other `get` calls fail promptly if locked.
- `home/Documents/PowerShell/ak-profile.ps1` runs the unlock check directly on the console with `wsl.exe` and uses `windows-env` only for buffered, noninteractive reads.

The existing GPG key, SSH identity and encrypted AK store are unchanged. No password is written into the session record.

## Timing and restart behavior

The GPG configuration retains 72,000-second default and maximum cache limits. A reset removes the managed SSH identity, restarts the user's GPG agent and unlocks the vault before loading SSH. This clears old cached passphrases, not keys or encrypted files. It can interrupt GPG operations in other terminals. Concurrent startups share the Linux login lock so only the first needs to prompt.

The deadline is measured from before the prompt, using monotonic uptime and boot identity. Time spent answering the prompt consumes part of the window, so SSH cannot receive an extra 20 hours after a long prompt. It is a maximum shared window, not a claim that the two independent agents expire in the same millisecond.

Before reusing a window, `credential-unlock` checks that AK can still decrypt the selected SSH or GitHub credential without prompting. It discards the result. If GPG has lost the passphrase, a live agent and a loaded SSH identity are not enough: the coordinator starts a new window. Otherwise, it leaves the loaded SSH key and deadline alone. If the key needs reloading within the window, it receives only the remaining lifetime. The session record also identifies the GPG agent process and start time; a detected restart causes a fresh window at the next visible login. This is not a background monitor: manually killing GPG mid-session does not immediately remove a key from the separate SSH agent. Its original deadline still applies.

## Why the old startup hung

WSL's systemd integration starts an internal `login -f <user>` session. An internal shell can be interactive and have a pseudo-terminal while its terminal type is `dumb`. Those two checks alone did not distinguish it from a real user terminal.

The observed hidden chain was `init-systemd -> login -> bash -> direnv -> ak -> gpg -> pinentry`, while a visible terminal waited behind it during SSH loading. Hidden/headless shells now do not start credential login or direnv. AK's cached-only default additionally protects background consumers and already-running old shells.

Reference: https://github.com/microsoft/WSL/blob/master/doc/docs/technical-documentation/systemd.md#user-sessions

## Validation

From WSL, with AK on `PATH` (or at `~/git/ak/bin/ak`; pass an optional `[path/to/ak/bin/ak]` argument to override):

```bash
bash tests/credential-agent/run.sh
bash scripts/bootstrap/test-bootstrap.sh
```

From Windows (PowerShell 7):

```powershell
pwsh.exe -NoProfile -File tests/powershell-ak/test-ak-profile.ps1
```

The suite checks PTY visibility, fixed/remaining SSH lifetime, expiry, failed unlock and concurrent logins. A real-agent fixture uses its own GPG keyring, SSH key, synthetic pinentry and five-second cache. It never clears the operator's agent. Production cold-start and visible passphrase entry still require owner observation; the tests do not shut down WSL.

Apply only the reviewed Bash, credential helper and PowerShell profile targets through chezmoi. A source-file edit is not evidence of deployment. Do not run a blanket apply to pick up unrelated pending backup work.
