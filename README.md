# Personal dotfiles

[chezmoi](https://www.chezmoi.io/) configuration for Debian (including WSL2)
and Windows (PowerShell 7, not Windows PowerShell 5.1).

## Quick start

Update an existing installation from Bash or PowerShell 7:

```sh
chezmoi update
chezmoi status
```

On a fresh Debian machine, install from Bash:

```bash
sudo apt update && sudo apt install -y curl git
sh -c "$(curl -fsLS get.chezmoi.io)" -- init --apply jchidley
chezmoi status
```

An empty `chezmoi status` means the managed files match their targets.
For optional workspace setup, see [Debian bootstrap](scripts/bootstrap/README.md).

## Managed configuration

[home/](home/) supplies shell and terminal settings, editor and Git configuration,
SSH routing, credential helpers, coding agent settings and Herdr launchers.
Pi, Codex, Antigravity and native Windows Herdr merge managed settings with
selected local state. Run `chezmoi managed` for the current platform's file list.

Preview with `chezmoi diff` and apply with `chezmoi apply`. Ordinary applies
work offline without changing Windows/WSL host settings. Host integration is
opt-in:

```bash
# WSL and Windows Terminal integration from WSL
DOTFILES_APPLY_WSL_INTEGRATION=1 chezmoi apply -v
```

```powershell
# Windows Terminal integration from PowerShell 7
pwsh.exe -NoProfile -Command '$env:DOTFILES_APPLY_WSL_INTEGRATION = 1; chezmoi apply -v'
```

## Unmanaged per-client state

- Secrets, GPG private keys, and agent auth files (`~/.ssh/id_ed25519`, `~/.pi/agent/auth.json`, `~/.codex/auth.json`, `~/.gemini/antigravity-cli/antigravity-oauth-token`).
- Verified host trust (`~/.ssh/nuc-known_hosts`) and optional host overrides (`~/.ssh/local.conf`, `~/.ssh/nuc-names.conf`).
- Herdr saved machines (`~/.local/state/herdr/client/endpoints.json`) — configure explicitly per client with `herdr machine add wykh32j --remote-session default` (see [docs/ssh-routing.md](docs/ssh-routing.md)).
- Agent runtime state (sessions, SQLite DBs, logs, caches).

## Engineering provenance

Jack established the [global engineering guidance](home/AGENTS.md) with
OpenAI GPT-6.3 Astra (`openai/gpt-6.3-astra`).

## Project map

- [Repository checks and deployment](AGENTS.md)
- [SSH routing and remote access](docs/ssh-routing.md)
- [WSL credential login](docs/WSL-CREDENTIAL-LOGIN.md)
- [Windows Terminal](docs/windows-terminal.md)
- [Workspace layout](docs/workspace-layout.md)
- [WSL backups and distro exports](scripts/wsl-backup/README.md)

## Licence

[LICENSE](LICENSE) · [NOTICE](NOTICE)
