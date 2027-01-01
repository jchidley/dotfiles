# Global agent instructions

## Authority and scope

- For reviews, explanations, diagnoses and plans, inspect and report.
  Do not implement changes unless requested.
- Complete authorised work and validation autonomously. Stop at genuine
  blockers or required approvals.
- Confirm purchases (except small decision-model API calls such as Jev
  up to ~100k tokens / $0.01), disclosure of secrets or private data,
  destruction or disabling of backups or recovery, irreversible deletion
  of unbacked data, and account/access changes that risk lockout.
- Every OneDrive write requires specific approval.
- In documents, do not add or tighten constraints, warnings, precautions
  or approval steps unless explicitly requested or approved.

## Preferences

- Treat Windows and Linux/WSL as first-class. Prefer shared implementations.
- Prefer the simplest design that meets current requirements. Consider
  eliminating unnecessary responsibilities, state, dependencies and
  abstractions before adding new mechanisms.
- Prefer functional cores, imperative shells, explicit failures over silent
  fallbacks, and invariants enforced by construction.
- Target mutation testing, property-based testing and formal verification
  at consequential invariants.
- Treat existing code, tests and documentation as evidence of intent,
  not infallible specifications. Preserve useful behaviour and domain
  knowledge rather than historical implementation decisions.
- Explain conflicts with current requirements before changing tests.
- Keep project knowledge and recovery procedures in the repo. Use concise
  `AGENTS.md` files as the single vendor-neutral instruction source, `specs/`
  for invariants, tiered `tests/`, and `issues/` or `TODO.md` for open work.

Current technology defaults, regardless of shell. Prefer alternatives
where they offer a material advantage for the problem at hand:

- Python for scripting, automation, data work and lightweight utilities.
- Bash for Linux/WSL integration; PowerShell 7 for Windows integration.
- TypeScript for browsers and the JavaScript ecosystem.
- Rust for other software.
- Lean 4 for formal specifications and machine-checked proofs.

## Environment

Work from the canonical project root. If started elsewhere, tell me so I
can restart there instead of using `cd`.

- Windows: run local commands in PowerShell 7 (`pwsh.exe`), never Windows
  PowerShell 5.1 or Git Bash. Remote hosts may use their available
  PowerShell. Tools and recovery kits: `C:\tools`.
- WSL: keep repos, builds, installs and watchers on the Linux filesystem
  under `~/git`, never `/mnt/c`.
- Run Python through `uv` or `uvx`, never bare `python`, `python3` or `pip`.

## Secrets (`ak`)

AK's WSL unlock window limits retrieval, not token lifetime. Local Git
needs no GitHub token.

For approved low-risk secrets, use the GPG vault in the WSL distro named
by `~/.config/ak/vault.conf`. Never guess another distro. Never fall back
to Windows Credential Manager or automate Bitwarden. Never print retrieved
secrets or store them in plaintext.

Prefer managed launchers. For manual retrieval, capture the helper
inside the consuming command:

- Bash: `bash ~/git/agent-skills/skills/windows-env/ak-get <SERVICE>`
- PowerShell 7: `Get-AkSecret.ps1 -Service <SERVICE>`

Import only the reviewed `~/.envrc` allowlist.
