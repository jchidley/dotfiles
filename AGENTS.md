# Dotfiles

## Checks

Run the relevant checks from the repository root.

| Scope | Command |
|---|---|
| Global instructions and agent entrypoints | `node --test tests/agent-instructions.test.mjs` |
| Python unit tests | `uv run -m unittest discover -s tests -p 'test_*.py'` |
| Instruction invariant runner tests | `uv run -m unittest tests/test_check_agent_instructions_jev.py` |
| Instruction invariants (live Jev, needs `TYPESAFE_API_KEY`) | `uv run tests/check-agent-instructions-jev.py` |
| Template and JS config checks | `node --test tests/*.test.mjs` |
| WSL credential login | `bash tests/credential-agent/run.sh` (from WSL) |
| PowerShell `ak` profile | `pwsh.exe -NoProfile -File tests/powershell-ak/test-ak-profile.ps1` (from Windows) |
| Windows Terminal settings | `pwsh.exe -NoProfile -File tests/windows-terminal/test-configure-windows-terminal.ps1` (from Windows) |
| `winapp` launcher | `bash tests/winapp/test.sh` (from WSL) |

For `scripts/bootstrap/` or its managed dotfile inputs, run
`bash scripts/bootstrap/test-bootstrap.sh` from WSL, not the WSL backup tests.

For WSL backup work, follow the
[component instructions](scripts/wsl-backup/AGENTS.md) for checks, OS ownership,
and production boundaries.

## Deployment

- `.chezmoiroot` selects `home/`. Edit `home/AGENTS.md` for global guidance;
  this root `AGENTS.md` is repository-only.
- Preview with `chezmoi diff` and target changed files with `chezmoi apply`.
- Windows (`~/git/dotfiles`) and WSL (`~/git/dotfiles` -> `~/.local/share/chezmoi`)
  are separate checkouts ([workspace layout](docs/workspace-layout.md)). For
  changes affecting both OSes, sync through Git and run relevant checks and
  targeted `chezmoi apply` on each affected OS.
- Host-wide WSL and Windows Terminal hooks run only with
  `DOTFILES_APPLY_WSL_INTEGRATION=1`.
