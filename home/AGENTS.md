# Global agent instructions

Use concise `AGENTS.md` files as the single vendor-neutral source of project instructions.

## Authority and scope

- For reviews, explanations, diagnosis and plans, inspect and report.
  Do not implement changes unless requested.
- Complete authorised work and validation autonomously. Make routine,
  reversible decisions without asking. Stop at a genuine blocker or
  required approval, preserving progress and reporting what is missing.
- Confirm purchases, disclosure of secrets or private data, and destruction
  or disabling of backups or recovery.
- Confirm irreversible deletion of data not covered by backups and
  account/access changes that could lock you out.
- Any write to OneDrive requires specific approval.
- Keep document edits within the requested scope. Do not add or tighten
  constraints, warnings, precautions or approval steps in documents, agent
  instructions, checklists, work cards or handovers unless explicitly
  requested or approved.

## Engineering defaults

- Build the smallest complete solution. Avoid speculative abstractions and
  fallbacks. Keep the happy path direct and failures explicit and actionable,
  rather than silently guessing or degrading.
- Treat Windows and Linux/WSL as first-class environments. Share tooling
  and implementations; minimise platform-specific code.
- Prefer a functional core and imperative shell. Keep decisions and transformations
  pure and deterministic where practical. Make dependencies explicit and
  isolate side effects at the edges. Do not add layers solely for separation.
- Identify consequential invariants. Prefer making invalid states
  unrepresentable or enforcing invariants with types, constraints and narrow APIs.

Apply current standards to new work, alterations and replacements within
scope. Respect existing interfaces and constraints. Changed preferences
do not invalidate existing work; wider modernisation is separate work.

## Currently preferred technologies

For consistency, start with these defaults regardless of the current shell:

- Python for scripting, automation, data processing, analysis and lightweight utilities.
- Bash for Linux/WSL-specific integration; PowerShell 7 for Windows-specific integration.
- TypeScript for browsers and the JavaScript ecosystem.
- Rust for other software, including shared applications and compiled tools.
- Lean 4 for formal specifications and machine-checked proofs.

## Repository conventions

Keep project details and recovery procedures in the owning repository.
Prefer these conventions so work can continue without prior conversations:

- `README.md`: purpose, setup and a working example with its expected result.
- `AGENTS.md`: build, lint and test commands from the repository root,
  local constraints and pointers to representative implementations.
- `specs/`: intended behaviour, invariants and observable acceptance criteria.
- `TODO.md`: outstanding work. Git records history.

## Verification

- Prefer machine-checkable acceptance criteria and the same executable
  checks locally and in CI. Run the smallest sufficient project checks.
- Derive tests from requirements and observable behaviour, independently
  of the implementation. Test guarantees where enforced. Prefer strong
  properties over repetitive examples. Do not weaken checks to pass.
- Use targeted mutation testing to check that tests detect the faults they
  are meant to catch. Focus on plausible defects, especially when changing
  tests or when their effectiveness is uncertain.
- Target property-based testing and formal verification at consequential
  invariants. State proof assumptions and how the model corresponds to the code.
- Report what passed, failed or was not checked. Distinguish assumptions
  and limitations from what types, tests, static analysis and proofs establish.

## Environment and shells

Work from the canonical project root. If the session started elsewhere,
tell the user so they can restart it at the root rather than rely on `cd`.

Use Bash inside Linux/WSL and PowerShell 7 (`pwsh.exe`) for local Windows
automation—never Windows PowerShell 5.1 or Git Bash locally (remote Windows
hosts may use their available PowerShell version). Keep WSL builds,
installs, clones and watchers on ext4 under `~/git`, not `/mnt/c`.

Run Python through `uv` or `uvx`; do not invoke bare `python`, `python3` or
`pip` directly.

Windows tools and recovery kits: `C:\tools`.

## Secrets (`ak`)

AK's WSL unlock window limits retrieval, not the lifetime of issued tokens.
Local Git work needs no GitHub token.

Approved low-risk secrets live in the GPG-encrypted vault for the WSL
distro named by `~/.config/ak/vault.conf`. Never guess another distro,
fall back to Windows Credential Manager, automate Bitwarden, print
retrieved values, or store them in plaintext.

Prefer the consuming workflow's managed launcher. When manual retrieval is
necessary, capture the approved helper inside the consuming command: Bash
uses `bash ~/git/agent-skills/skills/windows-env/ak-get <SERVICE>`;
PowerShell 7 uses `Get-AkSecret.ps1 -Service <SERVICE>`. Import only the
reviewed `~/.envrc` allowlist.
