#!/usr/bin/env -S uv run --no-project
# /// script
# requires-python = ">=3.11"
# ///
"""Estimate and execute budgeted parallel Bats retrospective classification packets."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import sys
import threading
import time
from typing import Any, Callable, Sequence

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from classify import HttpStatusError, classify, prepare, send_request  # noqa: E402

RATE_PER_MILLION = 0.042  # Published standard Jev 1.16.0 text-input rate.
PARALLELISM = 5
ENVELOPE_BYTES = 1024
MAX_ATTEMPTS = 3


def reserve_tokens(request: dict[str, Any]) -> int:
    """Conservatively reserve one token per serialized UTF-8 byte plus an envelope."""
    return len(json.dumps(request, separators=(",", ":")).encode("utf-8")) + ENVELOPE_BYTES


def estimate_packet(
    packet: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[int], dict[str, Any]]:
    """Validate packet entries and compute conservative upper token/cost reservations."""
    profiles = packet["profiles"]
    narrative = packet["narrative"]
    cases = prepare([*profiles, *narrative])
    reserves = [reserve_tokens(case["request"]) for case in cases]
    projected_max = sum(reserves) * RATE_PER_MILLION / 1e6
    summary = {
        "requests": len(cases),
        "profiles": len(profiles),
        "narratives": len(narrative),
        "estimatedUpperUsd": projected_max,
    }
    return cases, reserves, summary


class BudgetTracker:
    """Thread-safe token budget enforcing used + reserved <= maximum_tokens."""

    def __init__(self, maximum_tokens: int) -> None:
        if isinstance(maximum_tokens, bool) or not isinstance(maximum_tokens, int) or maximum_tokens < 0:
            raise ValueError("maximum_tokens must be a non-negative integer")
        self._lock = threading.Lock()
        self.maximum_tokens = maximum_tokens
        self.used = 0
        self.reserved = 0

    def reserve(self, tokens: int) -> None:
        if isinstance(tokens, bool) or not isinstance(tokens, int) or tokens < 0:
            raise ValueError("reservation must be a non-negative integer")
        with self._lock:
            if self.used + self.reserved + tokens > self.maximum_tokens:
                raise ValueError("Approved budget would be exceeded")
            self.reserved += tokens

    def commit(self, reservation: int, actual_input_tokens: Any) -> None:
        if (
            isinstance(actual_input_tokens, bool)
            or not isinstance(actual_input_tokens, int)
            or actual_input_tokens < 0
        ):
            raise ValueError("Missing billable input token count")
        with self._lock:
            new_used = self.used + actual_input_tokens
            new_reserved = self.reserved - reservation
            if new_reserved < 0:
                raise ValueError("Reservation underflow")
            if new_used + new_reserved > self.maximum_tokens:
                raise ValueError("Returned usage exceeded the approved budget")
            self.used = new_used
            self.reserved = new_reserved

    def release(self, reservation: int) -> None:
        with self._lock:
            if reservation < 0 or reservation > self.reserved:
                raise ValueError("Reservation underflow")
            self.reserved -= reservation


def run_packet_live(
    cases: Sequence[dict[str, Any]],
    reserves: Sequence[int],
    *,
    cap_usd: float,
    api_key: str,
    send: Callable[[dict[str, Any], str], Any] = send_request,
    sleep: Callable[[float], None] = time.sleep,
    max_workers: int = PARALLELISM,
) -> dict[str, Any]:
    """Classify all cases concurrently within an approved USD cap."""
    if not cases:
        raise ValueError("Expected a nonempty sequence of cases")
    if len(cases) != len(reserves):
        raise ValueError("Cases and reserves must have the same length")
    projected_max = sum(reserves) * RATE_PER_MILLION / 1e6
    if not math.isfinite(cap_usd) or cap_usd <= 0 or projected_max > cap_usd:
        raise ValueError(
            f"Projected upper estimate ${projected_max:.4f} exceeds approved cap or no valid cap was provided"
        )
    if not api_key:
        raise ValueError("Set TYPESAFE_API_KEY before requesting live classification")

    maximum_tokens = math.floor(cap_usd * 1_000_000 / RATE_PER_MILLION)
    tracker = BudgetTracker(maximum_tokens)
    state_lock = threading.Lock()
    next_index = 0
    failure: RuntimeError | None = None
    output: list[dict[str, Any] | None] = [None] * len(cases)

    def set_failure(exc: RuntimeError) -> None:
        nonlocal failure
        with state_lock:
            if failure is None:
                failure = exc

    def worker() -> None:
        nonlocal next_index
        while True:
            with state_lock:
                if failure is not None or next_index >= len(cases):
                    return
                i = next_index
                next_index += 1

            try:
                for attempt in range(MAX_ATTEMPTS):
                    reservation = reserves[i]
                    tracker.reserve(reservation)
                    try:
                        row = classify(cases[i], api_key, send=send)
                        usage = row.get("usage")
                        input_tokens = usage.get("input_tokens") if isinstance(usage, dict) else None
                        tracker.commit(reservation, input_tokens)
                        output[i] = row
                        break
                    except HttpStatusError as exc:
                        # A 429 is an explicit rejected request. Leave other failures reserved and stop.
                        if exc.status != 429 or attempt == MAX_ATTEMPTS - 1:
                            raise
                        tracker.release(reservation)
                        sleep(1.2 * (attempt + 1))
            except Exception as exc:
                set_failure(RuntimeError(f"{cases[i]['id']}: {exc}; classification incomplete"))

    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as executor:
        futures = [executor.submit(worker) for _ in range(max(1, max_workers))]
        for future in futures:
            future.result()

    if failure is not None:
        raise failure
    if any(item is None for item in output):
        raise RuntimeError("Classifier did not cover the entire packet")

    return {
        "requestedModel": cases[0]["request"]["model"],
        "approvedCapUsd": cap_usd,
        "inputTokens": tracker.used,
        "costUsdAtStandardRate": tracker.used * RATE_PER_MILLION / 1e6,
        "results": output,
    }


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if (
        not args
        or (len(args) == 2 and args[1] != "--live")
        or (len(args) == 3 and args[1] != "--live")
        or len(args) > 3
    ):
        print(
            "Usage: uv run --no-project scripts/bats-retro/run_packet.py PACKET.json [--live USD_CAP]",
            file=sys.stderr,
        )
        return 1

    packet_file = args[0]
    live = len(args) >= 2
    cap_text = args[2] if len(args) == 3 else None

    try:
        with open(packet_file, encoding="utf-8") as handle:
            packet = json.load(handle)
        cases, reserves, summary = estimate_packet(packet)
        if not live:
            print(json.dumps(summary))
            return 0
        if cap_text is None:
            raise ValueError(
                f"Projected upper estimate ${summary['estimatedUpperUsd']:.4f} exceeds approved cap or no valid cap was provided"
            )
        try:
            cap_usd = float(cap_text)
        except ValueError as exc:
            raise ValueError(
                f"Projected upper estimate ${summary['estimatedUpperUsd']:.4f} exceeds approved cap or no valid cap was provided"
            ) from exc
        api_key = os.environ.get("TYPESAFE_API_KEY", "")
        result = run_packet_live(cases, reserves, cap_usd=cap_usd, api_key=api_key)
    except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
