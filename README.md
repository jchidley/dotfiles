# Personal Dotfiles

Cross-platform personal dotfiles managed with [chezmoi](https://www.chezmoi.io/) for Debian Linux (including WSL2) and Windows (PowerShell 7), covering Bash, Helix, Git, SSH/NUC routing, GPG/`ak` credential login, Pi, and Herdr.

## Quick Start

### Existing installation

In Bash (Debian/WSL) or PowerShell 7 (`pwsh.exe` on Windows):

```bash
chezmoi update
chezmoi status
```

Success: `chezmoi status` prints no output (zero drift between source and deployed dotfiles).

### Fresh Debian machine

Requires `curl` and `git`. In Bash:

```bash
sudo apt update && sudo apt install -y curl git
sh -c "$(curl -fsLS get.chezmoi.io)" -- init --apply jchidley
chezmoi status
```

Success: chezmoi installs managed dotfiles into `~/` and `chezmoi status` prints no drift. Ordinary `chezmoi apply` is offline-safe and does not modify Windows/WSL host settings or require LAN hosts to be reachable.

### Optional Debian workspace bootstrap

After chezmoi is initialized, run the repository-only bootstrap from the chezmoi source checkout in Bash:

```bash
# Foundation repositories declared in scripts/bootstrap/workspace-repos.tsv
BOOTSTRAP_MODE=core bash ~/.local/share/chezmoi/scripts/bootstrap/debian-bootstrap-safe.sh

# Every explicitly declared group for the selected profile
BOOTSTRAP_MODE=full bash ~/.local/share/chezmoi/scripts/bootstrap/debian-bootstrap-safe.sh
```

`full` installs only the groups declared in `scripts/bootstrap/workspace-repos.tsv`, never every repository in GitHub. See [scripts/bootstrap/README.md](scripts/bootstrap/README.md) for prerequisites and details.

## Common Commands

```bash
# Preview and apply managed changes
chezmoi diff
chezmoi apply -v

# Edit a managed file in the source tree
chezmoi edit ~/.bashrc_custom

# Opt into host-wide WSL and Windows Terminal integration hooks (Bash on WSL)
DOTFILES_APPLY_WSL_INTEGRATION=1 chezmoi apply -v

# Opt into Windows Terminal integration hook (PowerShell 7 on Windows)
$env:DOTFILES_APPLY_WSL_INTEGRATION = '1'; chezmoi apply -v
```

Use `pimin [args...]` in PowerShell 7 or Bash to launch Pi with only its built-in codemode extension and a small tool set. MCP is disabled. The shell tool is `powershell` on Windows PowerShell and `bash` on Bash.

## Configuration, Effects, and Limitations

- **Managed by chezmoi** (from `home/` via `.chezmoiroot`):
  - **Shell & tools**: `~/.bashrc`, `~/.bashrc_custom`, `~/.envrc`, `~/.ripgreprc`, `~/bash_shell_hints`, `~/.tmux.conf`, clipboard helpers `clip1`/`c1` (`~/.local/bin/clip1`, `c1` on Linux; `clip1.ps1`, `c1.ps1` on Windows), Windows `~/.config/starship.toml`, `~/ps_shell_hints`, Windows PowerShell 7 profiles under `Documents/PowerShell/`, and the Windows PowerShell 5.1 guard under `Documents/WindowsPowerShell/`.
  - **Editor & Git**: Helix (`~/.config/helix/`, Windows `AppData/Roaming/helix/`) and Git (`~/.gitconfig`, `~/.config/git/attributes`).
  - **SSH & credentials**: `~/.ssh/config`, `~/.gnupg/gpg-agent.conf`, `~/.config/ak/vault.conf`, and WSL credential-login helpers under `~/.local/lib/`.
  - **Agents & Herdr**: `~/AGENTS.md`, `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, `~/.gemini/AGENTS.md`, `~/.pi/agent/AGENTS.md`, `~/.gemini/antigravity-cli/settings.json` (merge template), `~/.local/bin/agy-statusline.mjs`, `~/.pi/agent/settings.json` (template merges machine-local runtime fields), `~/.pi/agent/keybindings.json`, `~/.codex/config.toml` (template preserves local trust/TUI/hook state), `~/.config/herdr/config.toml`, Windows native Herdr config `%APPDATA%\herdr\config.toml` (merge template), and launchers in `~/.local/bin/` (`jpi`, `jpimin`, `pimin`, `hh`/`herdr-helix`, `web-search`, `winapp`).
- **Intentionally unmanaged (per-client setup)**:
  - Secrets, GPG private keys, and agent auth files (`~/.ssh/id_ed25519`, `~/.pi/agent/auth.json`, `~/.codex/auth.json`, `~/.gemini/antigravity-cli/antigravity-oauth-token`).
  - Verified host trust (`~/.ssh/nuc-known_hosts`) and optional host overrides (`~/.ssh/local.conf`, `~/.ssh/nuc-names.conf`).
  - Herdr saved machines (`~/.local/state/herdr/client/endpoints.json`) — configure explicitly per client with `herdr machine add wykh32j --remote-session default` (see [docs/ssh-routing.md](docs/ssh-routing.md)).
  - Agent runtime state (sessions, SQLite DBs, logs, caches).
- **Platform boundaries**:
  - Windows requires PowerShell 7 (`pwsh.exe`); Windows PowerShell 5.1 is unsupported.
  - WSL/Windows Terminal `run_onchange_after_*` scripts stay skipped unless `DOTFILES_APPLY_WSL_INTEGRATION=1` is set.

## Documentation and Project Map

- [AGENTS.md](AGENTS.md) — repository validation gates and component boundaries
- [docs/ssh-routing.md](docs/ssh-routing.md) — router DNS (`10.0.0.1`), `wykh32j` multi-interface/multi-OS SSH config, and per-client Herdr setup
- [docs/WSL-CREDENTIAL-LOGIN.md](docs/WSL-CREDENTIAL-LOGIN.md) — WSL GPG/`ak`/SSH 20-hour credential-login design
- [docs/windows-terminal.md](docs/windows-terminal.md) — managed Windows Terminal profile and settings rules
- [docs/workspace-layout.md](docs/workspace-layout.md) — Linux/Windows chezmoi source layout and `chezmoi.toml` rationale
- [scripts/bootstrap/README.md](scripts/bootstrap/README.md) — Debian/WSL bootstrap scripts and tests
- [scripts/wsl-backup/README.md](scripts/wsl-backup/README.md) — WSL Restic and distro export backups ([STATUS.md](scripts/wsl-backup/STATUS.md), [TASKS.md](scripts/wsl-backup/TASKS.md))

### Validation

Run the checks that cover your change (see [AGENTS.md](AGENTS.md) for component boundaries):

```bash
# Cross-platform templates and JS config checks
node --test tests/*.test.mjs

# From WSL: bootstrap & managed dotfiles (do not run WSL backup tests for bootstrap edits)
bash scripts/bootstrap/test-bootstrap.sh

# From WSL: individual subsystem checks
bash tests/winapp/test.sh
bash tests/credential-agent/run.sh
bash tests/powershell-ak/run.sh
bash tests/windows-terminal/run.sh

# From WSL: WSL home backup fast lane
bash scripts/wsl-backup/test-all fast
```

## Status and Licence

Actively maintained personal configuration for Debian/WSL2 and Windows 11. Licensed under [LICENSE](LICENSE) (see also [NOTICE](NOTICE)).
