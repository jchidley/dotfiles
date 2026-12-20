# Repository test tiers

See [../AGENTS.md](../AGENTS.md) for the canonical check commands from the repository root.

## Layout and speed tiers

- **Fast, offline unit & template checks (`tests/*.test.mjs`, `tests/test_*.py`):** Deterministic Node (`node --test`) and Python (`uv run -m unittest`) suites covering chezmoi deployment, templates, config rendering, shared Python cores, and the Jev invariant runner. Safe to run in tight loops.
- **Windows PowerShell 7 harnesses (`tests/powershell-ak/`, `tests/windows-terminal/`):** Run natively from Windows with `pwsh.exe -NoProfile -File`.
- **WSL environment harnesses (`tests/credential-agent/`, `tests/winapp/`):** Bash suites run from WSL for Linux/WSL integrations.
- **Live semantic check:** TypeSafe Jev assesses the meaning of the instructions, not agent compliance. This is separate from the offline tests.

## Instruction checks

The [spec](../specs/agent-instructions.toml) pins the Jev version and thresholds. Each entry in a target's `[targets.invariants]` table becomes a separate yes/no question with the shared `[criteria]`. The runner sends one request per file and reports each verdict by ID. The live runner sends the selected files' full text, repository-relative names and questions to TypeSafe using `TYPESAFE_API_KEY` supplied via `ak`. By default it checks `home/AGENTS.md` and `scripts/wsl-backup/AGENTS.md`.

Preview requests locally without credentials or network access:

```sh
uv run --offline tests/check-agent-instructions-jev.py --dump-payload
```

For a targeted mutation, select a file and substitute a disposable Markdown copy, e.g. append `home/AGENTS.md --override home/AGENTS.md=mutant.md`. The fixture replaces only that file's text. Omit `--dump-payload` for a live assessment. Exit codes: 0 for all passing (or a successful preview), 1 for any failed or ambiguous judgement, 2 for input or service errors.

### Evaluating the checker

The [labelled fixtures](fixtures/agent-instructions-eval.toml) probe selected rules, including printing versus storing secrets and reading versus changing production backups. Each has intact, omission, contradiction, and equivalent-wording controls plus a separately worded holdout. These are frozen excerpts with nearby rules, not replays of the original full-document mutants.

```sh
uv run --offline tests/evaluate-agent-instructions-jev.py
```

The preview prints the exact requests as JSONL. With a TypeSafe key and an approved budget, add `--live --max-input-tokens N`; the evaluator uses the spec's pinned version unless overridden with `--model`. Live JSONL reports each verdict, probability, and input token count. Both question variants see the same state with the same thresholds. A candidate is acceptable on this corpus only if every positive passes and no negative passes. Ambiguity is a review result, not evidence that a requirement is present.

Historical baseline on the earlier 29-invariant corpus (different questions and fixtures):

| Model | Current false passes (14 negatives) | Explicit-evidence false passes (14 negatives) |
|---|---:|---:|
| `jev-1.14.0` | 7 | 2 |
| `jev-1.16.0` | 4 | 2 |

On that earlier corpus, both variants accepted all 11 positives on each model. The explicit-evidence questions stopped all five simple omissions from passing, but both models still passed explicit permission to delete unbacked data irreversibly without confirmation (0.93/1.00) and to access production backup resources without authorisation (0.91/0.90). Each comparison used 25 requests and 12,244 input tokens. Separately, the earlier full instruction files passed 29/29 with `jev-1.14.0` before the reduction. The live check remains advisory; the candidate wording was not promoted into the spec.

## Component suites outside `tests/`

- **WSL backup:** [../scripts/wsl-backup/TESTING.md](../scripts/wsl-backup/TESTING.md) (fast, scheduler mutation, and `WSL_BACKUP_ALLOW_INTEGRATION=1`-gated integration lanes).
- **Debian bootstrap:** [../scripts/bootstrap/README.md](../scripts/bootstrap/README.md) (`test-bootstrap.sh`).
