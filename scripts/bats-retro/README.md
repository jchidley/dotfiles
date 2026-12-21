# Bats retrospective

## Inventory

Pass the Pi history directories to `inventory.py`. Include the active session trees on both operating systems and any local migration, removal, recovery, transcript, and backup trees in scope. For example, to scan just the active trees from WSL:

```bash
uv run --no-project scripts/bats-retro/inventory.py \
  "$HOME/.pi/agent/sessions" "/mnt/c/Users/$USER/.pi/agent/sessions"
```

The local inventory includes standalone text matches, readable tar members, and other archive formats it could not open. It records the sources of ambiguous fragments, deduplicates structured records inherited by forks, and joins shell calls to their results. It excludes the inspecting session when `PI_SESSION_ID` is set. It does not upload any data.

A keyword hit or a shell candidate is not an execution. A wrapper can mention Bats only in its output, a shell command can just search for Bats, and a TAP prefix can appear before an interrupted run. For a complete review, reconcile the matched sources and archive gaps against the candidate calls and their results, including recovered transcript fragments. Keep ambiguous evidence unresolved; a wrapper with no Bats evidence anywhere in its history cannot be identified by this search.

## Classify reviewed evidence

`cases.json` contains reviewed narrative records from Pi history and Git, including a comparison from after Bats was removed. Several records describe different findings from the same session. They supplement the inventory rather than replacing it.

```bash
uv run --no-project scripts/bats-retro/project.py INVENTORY.json \
  --narrative scripts/bats-retro/cases.json > PACKET.json
uv run --no-project scripts/bats-retro/run_packet.py PACKET.json
uv run --no-project scripts/bats-retro/run_packet.py PACKET.json --live 0.05 > RESULTS.json
```

The projector maps command/result details to fixed, allowlisted sentences. Equal evidence profiles share a Jev request and retain their local provenance in the packet. Narrative observations are reviewed separately and sent verbatim. The batch preflight estimates input cost at the published standard rate; pass your approved cap for a live run. Do not pass raw Pi logs as observations. Treat profile labels as judgments about the supplied evidence, not proof of execution or independent events. Investigate material contradictions against the raw evidence.

Preview the exact TypeSafe JSON request bodies (one per case, in file order):

```bash
uv run --no-project scripts/bats-retro/classify.py scripts/bats-retro/cases.json
```

Classify with the existing `TYPESAFE_API_KEY`:

```bash
uv run --no-project scripts/bats-retro/classify.py scripts/bats-retro/cases.json --live
```

The live command sends only the observation summaries and questions as JSON to TypeSafe. Case IDs, source references, and raw session files stay local. The bearer key goes only in the authentication header. Output is JSON Lines, one record per case, with source, model and probabilities. If any request fails, the command exits without printing a partial classification batch.

Labels are independent: for example, a fork failure can be both a host resource failure and something an agent's execution choices made more likely. Jev scores whether the observations support each claim. The program reports `supported` above 0.7, `not_supported` below 0.3, and `uncertain` otherwise. A low probability means the record does not establish the claim; it is not proof that nothing happened. A model score is not a root-cause determination. To distinguish model versions, look for a matched comparison that holds the test, environment and harness constant.

Offline tests:

```bash
uv run -m unittest tests/test_bats_retro.py
PYTHONDONTWRITEBYTECODE=1 uv run --no-project scripts/bats-retro/test_inventory.py
PYTHONDONTWRITEBYTECODE=1 uv run --no-project scripts/bats-retro/test_project.py
```
