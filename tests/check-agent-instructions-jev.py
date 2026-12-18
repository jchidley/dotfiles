#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# ///
"""Verify prose invariants in AGENTS.md files against TypeSafe Jev."""

from __future__ import annotations

import argparse
import http.client
import json
import os
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC_PATH = REPO_ROOT / "specs" / "agent-instructions.toml"
INSTRUCTION_FILES = {"home/AGENTS.md", "scripts/wsl-backup/AGENTS.md"}


@dataclass(frozen=True)
class InvariantSpec:
    """Single atomic Noul invariant definition."""

    id: str
    instructions: str
    true_criteria: str
    false_criteria: str


@dataclass(frozen=True)
class TargetSpec:
    """Instruction file target paired with its prose invariants."""

    file: str
    invariants: tuple[InvariantSpec, ...]


@dataclass(frozen=True)
class Spec:
    """Parsed invariant specification."""

    model: str
    pass_threshold: float
    fail_threshold: float
    targets: tuple[TargetSpec, ...]


@dataclass(frozen=True)
class InvariantResult:
    """Evaluated probability and verdict for one invariant."""

    id: str
    probability: float
    verdict: str


def _require_non_empty_str(mapping: dict[str, Any], key: str, context: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{context}: missing or empty string {key!r}")
    return value


def _require_threshold(mapping: dict[str, Any], key: str) -> float:
    value = mapping.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"spec: threshold {key!r} must be a number")
    return float(value)


def load_spec(spec_path: Path) -> Spec:
    """Load and validate a TOML invariant specification."""
    data = tomllib.loads(spec_path.read_text(encoding="utf-8"))
    model = _require_non_empty_str(data, "model", "spec")
    pass_threshold = _require_threshold(data, "pass_threshold")
    fail_threshold = _require_threshold(data, "fail_threshold")
    if not (0.0 < fail_threshold < pass_threshold < 1.0):
        raise ValueError(
            "spec: thresholds must satisfy 0.0 < fail_threshold < pass_threshold < 1.0 "
            f"(got fail={fail_threshold}, pass={pass_threshold})"
        )

    raw_targets = data.get("targets")
    if not isinstance(raw_targets, list) or not raw_targets:
        raise ValueError("spec: 'targets' must be a non-empty array of tables")

    targets: list[TargetSpec] = []
    seen_files: set[str] = set()
    for index, raw_target in enumerate(raw_targets):
        if not isinstance(raw_target, dict):
            raise TypeError(f"spec: targets[{index}] must be a table")
        file_rel = _require_non_empty_str(
            raw_target, "file", f"targets[{index}]"
        ).replace("\\", "/")
        if file_rel not in INSTRUCTION_FILES:
            raise ValueError(f"spec: unsupported instruction target {file_rel!r}")
        if file_rel in seen_files:
            raise ValueError(f"spec: duplicate target file {file_rel!r}")
        seen_files.add(file_rel)

        raw_invariants = raw_target.get("invariants")
        if not isinstance(raw_invariants, list) or not raw_invariants:
            raise ValueError(
                f"targets[{index}] ({file_rel}): 'invariants' must be non-empty"
            )

        invariants: list[InvariantSpec] = []
        seen_ids: set[str] = set()
        for inv_index, raw_inv in enumerate(raw_invariants):
            ctx = f"targets[{index}].invariants[{inv_index}]"
            if not isinstance(raw_inv, dict):
                raise TypeError(f"{ctx} must be a table")
            inv_id = _require_non_empty_str(raw_inv, "id", ctx)
            if inv_id in seen_ids:
                raise ValueError(f"{file_rel}: duplicate invariant id {inv_id!r}")
            seen_ids.add(inv_id)
            invariants.append(
                InvariantSpec(
                    id=inv_id,
                    instructions=_require_non_empty_str(raw_inv, "instructions", ctx),
                    true_criteria=_require_non_empty_str(raw_inv, "true", ctx),
                    false_criteria=_require_non_empty_str(raw_inv, "false", ctx),
                )
            )

        targets.append(TargetSpec(file=file_rel, invariants=tuple(invariants)))

    return Spec(
        model=model,
        pass_threshold=pass_threshold,
        fail_threshold=fail_threshold,
        targets=tuple(targets),
    )


def target_name(raw: str, repo_root: Path) -> str:
    path = Path(raw.replace("\\", "/"))
    return (path.relative_to(repo_root) if path.is_absolute() else path).as_posix()


def select_targets(
    spec: Spec, only_files: list[str], repo_root: Path
) -> list[TargetSpec]:
    if not only_files:
        return list(spec.targets)
    by_file = {t.file: t for t in spec.targets}
    names = dict.fromkeys(target_name(raw, repo_root) for raw in only_files)
    unknown = names.keys() - by_file.keys()
    if unknown:
        raise ValueError(f"Unknown target(s): {sorted(unknown)}")
    return [by_file[name] for name in names]


def parse_overrides(raw_overrides: list[str], repo_root: Path) -> dict[str, Path]:
    overrides = {}
    for item in raw_overrides:
        name, sep, actual = item.partition("=")
        if not sep or not name.strip() or not actual.strip():
            raise ValueError("Expected --override SPEC_FILE=ACTUAL_PATH")
        name = target_name(name.strip(), repo_root)
        if name in overrides:
            raise ValueError(f"Duplicate override for {name}")
        overrides[name] = Path(actual.strip())
    return overrides


def read_instructions(target: TargetSpec, override: Path | None) -> str:
    # The spec cannot authorise additional uploads, including via parent symlinks.
    path = REPO_ROOT / target.file
    if override is None:
        if target.file not in INSTRUCTION_FILES or path.resolve(strict=True) != path:
            raise ValueError(f"Unexpected instruction path for {target.file}")
    else:
        path = override
        if path.is_symlink() or path.suffix.lower() != ".md":
            raise ValueError("An override must name a Markdown fixture, not a symlink")
    if not path.is_file():
        raise ValueError(f"Expected a regular file for {target.file}")
    return path.read_text(encoding="utf-8")


def build_request_payload(
    model: str, target: TargetSpec, file_text: str
) -> dict[str, Any]:
    """Build a TypeSafe System One request payload for one instruction file."""
    return {
        "model": model,
        "state": {
            "file": target.file,
            "instructions": file_text,
        },
        "questions": {
            inv.id: {
                "type": "noul",
                "instructions": inv.instructions,
                "criteria": {
                    "true": inv.true_criteria,
                    "false": inv.false_criteria,
                },
            }
            for inv in target.invariants
        },
    }


def evaluate_answers(
    target: TargetSpec,
    response_data: dict[str, Any],
    pass_threshold: float,
    fail_threshold: float,
) -> list[InvariantResult]:
    """Validate and classify Noul probabilities returned by TypeSafe."""
    answers = response_data.get("answers")
    if not isinstance(answers, dict):
        raise TypeError("TypeSafe response missing 'answers' object")

    results: list[InvariantResult] = []
    for inv in target.invariants:
        entry = answers.get(inv.id)
        if not isinstance(entry, dict):
            raise TypeError(f"TypeSafe response missing answer for {inv.id!r}")
        if entry.get("type") != "noul":
            raise ValueError(f"Expected a Noul answer for {inv.id!r}")
        prob = entry.get("noul")
        if isinstance(prob, bool) or not isinstance(prob, (int, float)):
            raise TypeError(f"Answer {inv.id!r} missing numeric 'noul' probability")
        prob_float = float(prob)
        if not (0.0 <= prob_float <= 1.0):
            raise ValueError(
                f"Answer {inv.id!r} probability out of [0, 1]: {prob_float}"
            )

        if prob_float >= pass_threshold:
            verdict = "PASS"
        elif prob_float <= fail_threshold:
            verdict = "FAIL"
        else:
            verdict = "AMBIGUOUS"
        results.append(
            InvariantResult(id=inv.id, probability=prob_float, verdict=verdict)
        )

    return results


def call_typesafe(payload: dict[str, Any], api_key: str) -> dict[str, Any]:
    # Fixed HTTPS origin, no redirects. Never relay server diagnostics or headers.
    connection = http.client.HTTPSConnection("api.typesafe.ai", timeout=30)
    try:
        connection.request(
            "POST",
            "/v1/systemone",
            json.dumps(payload).encode(),
            {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        )
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"TypeSafe HTTP {response.status}")
        result = json.loads(response.read())
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise RuntimeError(f"TypeSafe request failed ({type(exc).__name__})") from None
    finally:
        connection.close()
    if not isinstance(result, dict) or result.get("model") != payload["model"]:
        raise RuntimeError("TypeSafe did not return the requested model")
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Check instruction file invariants using TypeSafe Jev."
    )
    parser.add_argument(
        "files",
        nargs="*",
        help="Optional repo-relative instruction file paths to check (defaults to all spec targets).",
    )
    parser.add_argument(
        "--override",
        action="append",
        default=[],
        metavar="SPEC_FILE=ACTUAL_PATH",
        help="Substitute an explicit .md mutation fixture for a selected target.",
    )
    parser.add_argument(
        "--dump-payload",
        action="store_true",
        help="Print the generated JSON request payloads and exit without calling the API.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        spec = load_spec(SPEC_PATH)
        targets = select_targets(spec, args.files, REPO_ROOT)
        overrides = parse_overrides(args.override, REPO_ROOT)
        unused = overrides.keys() - {t.file for t in targets}
        if unused:
            raise ValueError(f"Unselected or unknown override(s): {sorted(unused)}")
        # Validate and read every file before making any live requests.
        payloads = []
        for target in targets:
            text = read_instructions(target, overrides.get(target.file))
            payloads.append((target, build_request_payload(spec.model, target, text)))
    except (OSError, TypeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.dump_payload:
        print(json.dumps([payload for _, payload in payloads], indent=2))
        return 0

    api_key = os.environ.get("TYPESAFE_API_KEY", "").strip()
    if not api_key:
        print("ERROR: live Jev checks need TYPESAFE_API_KEY via ak.", file=sys.stderr)
        return 2

    any_failed = False
    for target, payload in payloads:
        try:
            response_data = call_typesafe(payload, api_key)
            results = evaluate_answers(
                target,
                response_data,
                pass_threshold=spec.pass_threshold,
                fail_threshold=spec.fail_threshold,
            )
        except (RuntimeError, TypeError, ValueError) as exc:
            print(f"ERROR [{target.file}]: {exc}", file=sys.stderr)
            return 2

        print(f"== {target.file} (model={spec.model}) ==")
        for res in results:
            print(f"  {res.verdict:<9} {res.probability:0.3f}  {res.id}")
            if res.verdict != "PASS":
                any_failed = True

    return 1 if any_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
