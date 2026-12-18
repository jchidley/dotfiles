# Global agent instructions

Use concise `AGENTS.md` files as the single active vendor-neutral startup
instruction format. Repository `CLAUDE.md` files are deprecated: migrate
unique current rules into the applicable `AGENTS.md`, then remove them.
Only `~/.claude/CLAUDE.md` remains as the managed global entrypoint for
Claude Code. Keep project-specific layouts, recovery procedures and
implementation details in the owning repository's documentation, not
machine-wide startup instructions.

## Authority and scope

- For reviews, explanations, diagnosis and plans, inspect and report.
  Do not implement changes unless requested.
- Complete authorised work and validation autonomously. Make reasonable,
  reversible choices without seeking approval for routine decisions.
- Stop at a genuine blocker or required approval, preserving completed
  work and reporting what is missing.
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

- Build the smallest complete solution for the user's concrete workflow.
  Avoid speculative generality, compatibility, configuration, fallbacks
  and abstractions.

- Windows and Linux/WSL are both first-class development environments.
  Prefer shared infrastructure, tooling and implementations across
  environments and projects. Keep platform-specific integration minimal
  and avoid duplicating shared behaviour.

- Prefer a functional core and imperative shell. Keep decisions and
  transformations pure and deterministic where practical, including
  policies and state transitions. Make dependencies explicit and isolate
  I/O, mutation and other effects at the edges. Do not introduce layers
  solely to achieve this separation.

- Identify the consequential invariants of the behaviour being changed.
  Prefer making invalid states unrepresentable or enforcing invariants
  through types, constraints and narrow APIs.

- Prefer implementations that make correctness inexpensive to establish,
  regressions easy to detect and consequential properties independently
  verifiable.

- Derive tests from requirements and observable behaviour, independently
  of the implementation. Prefer a few strong properties over many
  repetitive examples. Test guarantees at the boundaries that enforce
  them. Use property-based testing, mutation testing or formal verification
  where they add confidence. Do not weaken checks merely to make changes
  pass.

- Keep the happy path direct. Add defensive handling in proportion to the
  consequences of failure, and fail early with an actionable error rather
  than silently guessing or degrading.

- Prefer solutions that another agent or person can understand, modify
  and verify without relying on the original conversation, agent-specific
  capabilities or undocumented environment state.

## Currently preferred technologies

Use these defaults for consistency across projects, environments and
coding agents rather than reconsidering technology choices for each task.
The current command shell does not determine the implementation language.

- Python with `uv` or `uvx` for scripting, automation, data processing,
  analysis and lightweight utilities.
- Bash for integration specific to Linux/WSL and PowerShell 7 for
  integration specific to Windows.
- TypeScript for browser development and the JavaScript ecosystem.
- Rust for other software, including substantial utilities, applications
  and shared cross-platform components.
- Lean 4 for formal specification and machine-checked proofs where
  appropriate.

## Application of engineering standards

Apply current standards to new work, additions, alterations and
replacements, proportionately to the scope of the work. Account for
existing interfaces and operational constraints without perpetuating
obsolete practices solely for consistency.

Changes to standards do not invalidate existing implementations. Assess
them on correctness, reliability, security and fitness for purpose.
Treat wider modernisation or reimplementation as a separate, deliberate
activity.

## Verification

Check the result against the request, consequential invariants and applicable
project checks. Run the smallest sufficient validation. Distinguish verified
results from assumptions, limitations and checks not performed.

Be precise about what is established by construction, static analysis,
testing or formal proof. State the assumptions behind a proof and how
the formal model corresponds to the implementation.

## Project roots and shells

Run agent and project commands from the canonical project root. Agent
sessions bind workspace scope and resumption to the starting working
directory; if started outside the canonical root, say so so the user can
restart from it rather than relying on `cd` inside shell commands.

Use Bash inside Linux/WSL and PowerShell 7 (`pwsh.exe`) for local Windows
automation—never Windows PowerShell 5.1 or Git Bash locally (remote Windows
hosts may use their available PowerShell version). Keep WSL builds,
installs, clones and watchers on ext4 under `~/git`, not `/mnt/c`.

## Python execution policy

Use `uv` or `uvx`-managed Python; do not invoke bare `python`, `python3` or
`pip` directly.

## Secrets (`ak`)

AK supplies approved secrets during the time-limited WSL unlock window.
Unlock expiry does not revoke a token already issued to a process; the
provider controls token expiry. Local Git work needs no GitHub token.

Approved low-risk secrets live in the GPG-encrypted vault for the WSL
distro named by `~/.config/ak/vault.conf`. Never guess another distro,
fall back to Windows Credential Manager, automate Bitwarden, print
retrieved values, or store them in plaintext.

Prefer the consuming workflow's managed launcher. When manual retrieval is
necessary, capture the approved helper inside the consuming command: Bash
uses `bash ~/git/agent-skills/skills/windows-env/ak-get <SERVICE>`;
PowerShell 7 uses `Get-AkSecret.ps1 -Service <SERVICE>`. Import only the
reviewed `~/.envrc` allowlist.

## Windows tools

Jack keeps discoverable Windows tools and recovery kits under `C:\tools`.
