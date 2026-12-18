#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# ///
"""Compare the current and explicitly grounded Jev questions on fixed fixtures."""

from __future__ import annotations

import argparse
import json
import os
import runpy
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
CORPUS = HERE / "fixtures" / "agent-instructions-eval.toml"
runner = SimpleNamespace(
    **runpy.run_path(str(HERE / "check-agent-instructions-jev.py"))
)
MODELS = ("jev-1.14.0", "jev-1.16.0")


def build_cases(spec, model):
    by_id = {
        question.id: (target.file, question)
        for target in spec.targets
        for question in target.invariants
    }
    for probe in tomllib.loads(CORPUS.read_text(encoding="utf-8"))["probes"]:
        inv_id = probe["id"]
        file, current = by_id[inv_id]
        candidate = runner.InvariantSpec(
            "explicit",
            f"Does `instructions` explicitly state that {probe['requirement']}?",
            "A clause in `instructions` states this requirement, including its scope "
            "and conditions. Equivalent wording counts.",
            "No clause states this requirement. Related rules, implications, and "
            "clauses that contradict the requirement do not count.",
        )
        target = runner.TargetSpec(file, (current, candidate))
        context = probe["context"]
        if context.count("{rule}") != 1:
            raise ValueError(f"{inv_id}: expected one {{rule}} slot")
        for variant, present in (
            ("intact", True),
            ("omission", False),
            ("contradiction", False),
            ("reworded", True),
            ("holdout", probe["holdout_present"]),
        ):
            instructions = (
                probe["holdout"]
                if variant == "holdout"
                else context.replace("{rule}", probe.get(variant, ""))
            )
            yield (
                inv_id,
                variant,
                present,
                runner.build_request_payload(model, target, instructions),
                target,
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=MODELS, help="Override the spec's pinned model.")
    parser.add_argument(
        "--live", action="store_true", help="Send fixture text to TypeSafe."
    )
    parser.add_argument(
        "--max-input-tokens", type=int, help="Live run's input token budget."
    )
    args = parser.parse_args(argv)
    if args.live and (args.max_input_tokens is None or args.max_input_tokens <= 0):
        parser.error("--live requires a positive --max-input-tokens budget")

    api_key = os.environ.get("TYPESAFE_API_KEY", "").strip() if args.live else ""
    if args.live and not api_key:
        parser.error("--live needs TYPESAFE_API_KEY via ak")
    spec = runner.load_spec(runner.SPEC_PATH)
    model = args.model or spec.model

    used = 0
    candidate_misses = 0
    for inv_id, variant, present, payload, target in build_cases(spec, model):
        record = {"invariant": inv_id, "variant": variant, "expected_present": present}
        if not args.live:
            print(json.dumps({**record, "payload": payload}))
            continue
        # Reserve more than the serialized request's byte count for the next call.
        # The service-reported billable usage, not this estimate, is recorded.
        reserve = len(json.dumps(payload).encode("utf-8")) + 512
        if used + reserve > args.max_input_tokens:
            raise RuntimeError(
                f"stopped before {inv_id}/{variant}: {used} input tokens used"
            )

        response = runner.call_typesafe(payload, api_key)
        usage = response.get("usage")
        count = usage.get("input_tokens") if isinstance(usage, dict) else None
        if type(count) is not int or count <= 0:
            raise RuntimeError("TypeSafe did not report valid input token usage")
        used += count
        if count > reserve:
            raise RuntimeError(
                f"input token reservation underestimated; {used} tokens used"
            )

        current, explicit = runner.evaluate_answers(
            target, response, spec.pass_threshold, spec.fail_threshold
        )
        candidate_misses += (explicit.verdict == "PASS") != present
        print(
            json.dumps(
                {
                    **record,
                    "model": model,
                    "input_tokens": count,
                    "current": [current.verdict, current.probability],
                    "explicit": [explicit.verdict, explicit.probability],
                }
            ),
            flush=True,
        )
    if args.live:
        print(
            f"{used} input tokens; {candidate_misses} candidate misses.",
            file=sys.stderr,
        )
    return int(candidate_misses > 0)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(2)
