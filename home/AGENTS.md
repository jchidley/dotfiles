# Global agent instructions

Use concise `AGENTS.md` files as the single vendor-neutral source of project instructions.

## Authority and scope

- For reviews, explanations, diagnosis and plans, inspect and report.
  Do not implement changes unless requested.
- Complete authorised work and validation autonomously. Make routine,
  reversible decisions without asking. Stop at a genuine blocker or
  required approval, preserving progress and reporting what is missing.
- Confirm purchases (excluding small decision-model API calls such as Jev
  up to ~100k tokens / $0.01), disclosure of secrets or private data,
  destruction or disabling of backups or recovery, irreversible deletion
  of unbacked data, and account/access changes that could lock you out.
- Any write to OneDrive requires specific approval.
- Keep document edits within the requested scope. Do not add or tighten
  constraints, warnings, precautions or approval steps in documents, agent
  instructions, checklists, work cards or handovers unless explicitly
  requested or approved.

## Preferences

- Treat Windows and Linux/WSL as first-class environments; prefer shared
  implementations and minimal platform-specific code.
- Prefer functional cores, imperative shells, explicit failures over
  silent fallbacks, and invariants enforced by construction.
- Apply preferences to new or changed code within scope; do not modernise
  untouched code as side work.
- Do not weaken checks to pass; when tests conflict with current
  requirements, explain the conflict before changing the tests.
- Target mutation testing, property-based testing and formal verification
  at consequential invariants.
- Keep project knowledge and recovery procedures in the repository
  (`specs/` for invariants, `issues/` or `TODO.md` for outstanding work,
  tiered `tests/` for fast discovery and execution), not conversation
  history.

## Currently preferred technologies

Start with these defaults regardless of the current shell:

- Python for scripting, automation, data processing, analysis and lightweight utilities.
- Bash for Linux/WSL-specific integration; PowerShell 7 for Windows-specific integration.
- TypeScript for browsers and the JavaScript ecosystem.
- Rust for other software, including shared applications and compiled tools.
- Lean 4 for formal specifications and machine-checked proofs.

## Environment and shells

Work from the canonical project root; if the session started elsewhere,
tell the user so they can restart it there rather than rely on `cd`.

Run local shell commands in Bash on Linux/WSL and PowerShell 7 (`pwsh.exe`)
on Windows—never Windows PowerShell 5.1 or Git Bash locally (remote Windows
hosts may use their available PowerShell version). Keep WSL builds, installs,
clones and watchers on ext4 under `~/git`, not `/mnt/c`.

Run Python through `uv` or `uvx`; do not invoke bare `python`, `python3` or
`pip` directly.

Windows tools and recovery kits: `C:\tools`.

## Secrets (`ak`)

AK's WSL unlock window limits retrieval, not the lifetime of issued tokens.
Local Git work needs no GitHub token.

Approved low-risk secrets live in the GPG-encrypted vault for the WSL
distro named by `~/.config/ak/vault.conf`. Never guess another distro,
fall back to Windows Credential Manager, automate Bitwarden, print
retrieved secrets, or store them in plaintext.

Prefer the consuming workflow's managed launcher. When manual retrieval is
necessary, capture the approved helper inside the consuming command: Bash
uses `bash ~/git/agent-skills/skills/windows-env/ak-get <SERVICE>`;
PowerShell 7 uses `Get-AkSecret.ps1 -Service <SERVICE>`. Import only the
reviewed `~/.envrc` allowlist.
