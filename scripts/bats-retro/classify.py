#!/usr/bin/env -S uv run --no-project
# /// script
# requires-python = ">=3.11"
# ///
"""Classify reviewed Bats retrospective evidence with TypeSafe Jev."""

from __future__ import annotations

import http.client
import json
import math
import os
import sys
from typing import Any, Callable, Sequence

API_HOST = "api.typesafe.ai"
API_PATH = "/v1/systemone"
MODEL = "jev-1.16.0"


class HttpStatusError(RuntimeError):
    """Raised when TypeSafe returns a non-200 HTTP status."""

    def __init__(self, status: int, message: str | None = None) -> None:
        super().__init__(message or f"TypeSafe returned HTTP {status}")
        self.status = status


def _noul(question: str, yes: str, no: str) -> dict[str, Any]:
    return {
        "type": "noul",
        "instructions": f"Do the observations document {question}?",
        "criteria": {"true": yes, "false": no},
    }


# Labels can overlap. A negative means the record does not establish the claim,
# not that the mechanism was impossible.
QUESTIONS: dict[str, dict[str, Any]] = {
    "bats_invoked": _noul(
        "an actual attempt to run Bats tests",
        "A recorded test command or its output shows an attempted Bats run, including a test invocation rejected because Bats was unavailable.",
        "Bats is discussed, installed, checked for availability, edited out of documentation, or mentioned by a separate non-Bats test. A proposed command alone is not an attempt.",
    ),
    "bats_completed_passing": _noul(
        "a completed passing Bats run for the selected tests",
        "Bats output or a trustworthy run summary confirms all selected tests completed and passed.",
        "Only initial TAP successes are present, a later timeout or failure interrupts testing, the exit status belongs to a pipeline, or no run outcome was recorded.",
    ),
    "test_case_failed": _noul(
        "an executed Bats case marked failed",
        "A Bats test that started is marked failed, whether by test setup, target launch, or an assertion.",
        "There is no failed Bats case: the entire command could not start, timed out without that result, or merely quotes output from a different source.",
    ),
    "assertion_mismatch": _noul(
        "a behavioral assertion that evaluated the target and found a mismatch",
        "The test reached the expected-versus-actual behavioral check, which then failed.",
        "A case is marked failed because setup or target launch failed before the check, or the record gives only a failed case marker without an observed mismatch.",
    ),
    "run_interrupted": _noul(
        "a started test or discovery run interrupted before completion",
        "A tool deadline, cancellation, or host failure stopped discovery or a started suite without a complete test outcome.",
        "A test completed and reported an assertion failure, or the record merely lacks an outcome without a recorded interruption.",
    ),
    "missing_dependency": _noul(
        "a missing test prerequisite",
        "The runner or another required executable could not be found.",
        "The runner starts and encounters a failure later.",
    ),
    "runner_overhead": _noul(
        "a cost from the test runner itself",
        "An isolated timing, trace, or comparison locates overhead in runner discovery, runner setup, or per-test isolation.",
        "The full suite is slow, but the record does not isolate runner overhead from host startup cost or operations the tested scripts invoke.",
    ),
    "discovery_delay": _noul(
        "a delay during Bats discovery or filtering before the selected tests ran",
        "An observed discovery, filter, or count attempt stalled before meaningful test execution.",
        "Only a full-suite delay or interruption is documented; the phase is not located before test execution.",
    ),
    "host_resource_failure": _noul(
        "exhaustion of host process resources",
        "The host fails to create a child process due to temporary resource unavailability.",
        "The runner exits on a failed assertion or times out without evidence of a host process resource error.",
    ),
    "target_launch_denied": _noul(
        "a target or its interpreter rejected at launch",
        "The test diagnostic explicitly reports permission denied, a bad interpreter, or status 126 while invoking its target.",
        "The host cannot fork due to resource exhaustion, or cannot locate the Bats executable. Neither is a target permission or interpreter error.",
    ),
    "execution_context_mismatch": _noul(
        "a mismatch between the test launch environment and the environment the test expects",
        "The evidence identifies an intended shell, directory, or interactive context and a different actual context that changes the test result.",
        "An executable is missing from PATH or fails without evidence that the actual launch context differs from the intended one.",
    ),
    "expensive_integration": _noul(
        "avoidable repetition of real integration operations",
        "Distinct cases repeatedly open native processes or perform real setup that can be shared or consolidated.",
        "The runner is slow before the tested scripts start performing real operations.",
    ),
    "misplaced_checks": _noul(
        "platform or machine-state checks in an ordinary product test run",
        "The record identifies a particular upstream platform or machine-setting check that ran in the ordinary product suite, such as an assertion about the configured default distro.",
        "The record only says the code is Windows/WSL-related, that a runner was missing, or that a test verifies product behavior across a real platform boundary.",
    ),
    "weak_assertion": _noul(
        "an assertion that cannot detect a failure it claims to check",
        "An existing test claims to verify a property but discards or masks evidence needed to detect a violation.",
        "The behavior has no relevant test to begin with.",
    ),
    "fixture_target_mismatch": _noul(
        "a test fixture or mutation probe wired to the wrong target",
        "A supposed test of a substituted script or fake dependency actually ran the unmodified script or real dependency.",
        "The expected target ran but an assertion was weak or the suite never attempted the scenario.",
    ),
    "missing_coverage": _noul(
        "a product failure that was missed because the relevant scenario was not covered",
        "A suite passed while a product defect in an untested scenario was reproduced separately.",
        "A test did try the failing scenario but its assertion was too weak, or no product failure was demonstrated.",
    ),
    "agent_execution_choice": _noul(
        "a particular coding-agent command choice that contributed to the test trouble",
        "The trace documents an agent launch choice, such as the wrong working directory or competing process launches, and links that choice to the observed failure.",
        "An agent investigated or reported the failure. The agent was present, but the record does not connect a particular command choice to it.",
    ),
    "agent_tool_defect": _noul(
        "an agent tool malfunction despite a correctly specified test invocation",
        "The coding-agent tool lost a specified working directory, mishandled execution state, or misreported a command that was invoked correctly.",
        "The agent chose the wrong environment, or the tool correctly reported a child-process failure or expiry of a configured deadline.",
    ),
    "model_comparison": _noul(
        "a controlled comparison showing a coding model version changed the result",
        "Two coding models handled the same task under comparable harness and environment conditions with a difference traced to the model.",
        "The record contains a single model, observations about tooling, or a before/after comparison that also changed the suite or environment.",
    ),
}


def _nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def prepare(cases: Any) -> list[dict[str, Any]]:
    """Validate local cases and build privacy-minimized TypeSafe request bodies."""
    if not isinstance(cases, list) or not cases:
        raise ValueError("Expected a nonempty JSON array of cases")

    seen: set[str] = set()
    prepared: list[dict[str, Any]] = []
    for item in cases:
        if not isinstance(item, dict):
            raise ValueError(
                "Each case needs an id, a local source, and a nonempty array of observation strings"
            )
        item_id = item.get("id")
        source = item.get("source")
        observations = item.get("observations")
        if (
            not _nonempty_str(item_id)
            or not _nonempty_str(source)
            or not isinstance(observations, list)
            or not observations
            or not all(_nonempty_str(obs) for obs in observations)
        ):
            raise ValueError(
                "Each case needs an id, a local source, and a nonempty array of observation strings"
            )
        if item_id in seen:
            raise ValueError(f"Duplicate case id: {item_id}")
        seen.add(item_id)
        prepared.append(
            {
                "id": item_id,
                "source": source,
                "request": {
                    "model": MODEL,
                    "state": {"observations": list(observations)},
                    "questions": QUESTIONS,
                },
            }
        )
    return prepared


def parse_classification(item: dict[str, Any], result: Any) -> dict[str, Any]:
    """Validate a TypeSafe response and convert Noul probabilities to evidence labels."""
    if not isinstance(result, dict):
        raise ValueError("Missing TypeSafe response model")
    model = result.get("model")
    if not isinstance(model, str) or not model:
        raise ValueError("Missing TypeSafe response model")
    answers = result.get("answers")
    if not isinstance(answers, dict):
        answers = {}

    assessments: dict[str, dict[str, Any]] = {}
    for label in QUESTIONS:
        answer = answers.get(label)
        if not isinstance(answer, dict) or answer.get("type") != "noul":
            raise ValueError(f"Invalid or missing Noul for {label}")
        probability = answer.get("noul")
        if (
            isinstance(probability, bool)
            or not isinstance(probability, (int, float))
            or not math.isfinite(probability)
            or probability < 0.0
            or probability > 1.0
        ):
            raise ValueError(f"Invalid or missing Noul for {label}")
        if probability > 0.7:
            evidence = "supported"
        elif probability < 0.3:
            evidence = "not_supported"
        else:
            evidence = "uncertain"
        assessments[label] = {"evidence": evidence, "probability": probability}

    return {
        "id": item["id"],
        "source": item["source"],
        "model": model,
        "usage": result.get("usage"),
        "assessments": assessments,
    }


def send_request(request_body: dict[str, Any], api_key: str) -> dict[str, Any]:
    """POST one classification request over HTTPS without following redirects."""
    connection = http.client.HTTPSConnection(API_HOST, timeout=30)
    try:
        connection.request(
            "POST",
            API_PATH,
            json.dumps(request_body).encode("utf-8"),
            {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
        )
        response = connection.getresponse()
        if response.status != 200:
            raise HttpStatusError(response.status, f"TypeSafe returned HTTP {response.status}")
        return json.loads(response.read())
    finally:
        connection.close()


def classify(
    item: dict[str, Any],
    api_key: str,
    *,
    send: Callable[[dict[str, Any], str], Any] = send_request,
) -> dict[str, Any]:
    """Classify one prepared case and validate the model response."""
    result = send(item["request"], api_key)
    return parse_classification(item, result)


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or len(args) > 2 or (len(args) == 2 and args[1] != "--live"):
        print(
            "Usage: uv run --no-project scripts/bats-retro/classify.py CASES.json [--live]",
            file=sys.stderr,
        )
        return 1

    file_path = args[0]
    live = len(args) == 2
    try:
        with open(file_path, encoding="utf-8") as handle:
            cases = prepare(json.load(handle))
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    if not live:
        # Preview the actual JSON bodies (one per case in input order), not the local metadata.
        for case in cases:
            print(json.dumps(case["request"]))
        return 0

    api_key = os.environ.get("TYPESAFE_API_KEY", "")
    if not api_key:
        print("Set TYPESAFE_API_KEY before requesting live classification", file=sys.stderr)
        return 1

    classified: list[dict[str, Any]] = []
    for item in cases:
        try:
            classified.append(classify(item, api_key))
        except Exception as exc:
            print(
                f"{item['id']}: {exc}; batch incomplete, no results published",
                file=sys.stderr,
            )
            return 1

    for record in classified:
        print(json.dumps(record))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
