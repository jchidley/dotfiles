"""Tests for scripts/bats-retro/classify.py and scripts/bats-retro/run_packet.py."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _helpers import REPO_ROOT, load_script, resolve_uv  # noqa: E402

BATS_RETRO_DIR = REPO_ROOT / "scripts" / "bats-retro"
classify_mod = load_script("scripts/bats-retro/classify.py", "classify", extra_sys_path=BATS_RETRO_DIR)
run_packet_mod = load_script("scripts/bats-retro/run_packet.py", "run_packet", extra_sys_path=BATS_RETRO_DIR)

FIXTURE = {
    "id": "example",
    "source": "local-only detail",
    "observations": ["A shell test reported an error."],
}


def make_answers(probability: float = 0.1) -> dict[str, dict[str, object]]:
    return {
        label: {"type": "noul", "noul": probability}
        for label in classify_mod.QUESTIONS
    }


def make_response(
    answer_map: dict[str, object],
    *,
    model: str = "jev-test",
    input_tokens: int = 100,
) -> dict[str, object]:
    return {
        "model": model,
        "usage": {"input_tokens": input_tokens},
        "answers": answer_map,
    }


class ClassifyTests(unittest.TestCase):
    def test_offline_preview_exposes_exact_api_body_without_local_provenance(self) -> None:
        script = BATS_RETRO_DIR / "classify.py"
        cases_file = BATS_RETRO_DIR / "cases.json"
        corpus = json.loads(cases_file.read_text(encoding="utf-8"))
        env = {**os.environ, "TYPESAFE_API_KEY": ""}
        proc = subprocess.run(
            [resolve_uv(), "run", "--no-project", "--offline", str(script), str(cases_file)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        bodies = [json.loads(line) for line in proc.stdout.strip().splitlines()]
        self.assertEqual(len(bodies), len(corpus))
        for index, body in enumerate(bodies):
            self.assertEqual(sorted(body.keys()), ["model", "questions", "state"])
            self.assertEqual(body["state"], {"observations": corpus[index]["observations"]})
            self.assertNotIn(corpus[index]["source"], json.dumps(body))
        self.assertEqual(bodies[0], classify_mod.prepare(corpus)[0]["request"])

    def test_classifies_overlapping_observations_with_strict_thresholds(self) -> None:
        item = classify_mod.prepare([FIXTURE])[0]

        def fake_send(request_body: dict[str, object], api_key: str) -> dict[str, object]:
            self.assertEqual(api_key, "fake-test-key")
            self.assertEqual(request_body, item["request"])
            answers = make_answers()
            answers["host_resource_failure"] = {"type": "noul", "noul": 0.95}
            answers["agent_execution_choice"] = {"type": "noul", "noul": 0.85}
            answers["runner_overhead"] = {"type": "noul", "noul": 0.7}
            answers["agent_tool_defect"] = {"type": "noul", "noul": 0.3}
            return make_response(answers)

        response = classify_mod.classify(item, "fake-test-key", send=fake_send)
        self.assertEqual(response["source"], FIXTURE["source"])
        self.assertEqual(response["model"], "jev-test")
        self.assertEqual(
            response["assessments"]["host_resource_failure"],
            {"evidence": "supported", "probability": 0.95},
        )
        self.assertEqual(response["assessments"]["agent_execution_choice"]["evidence"], "supported")
        self.assertEqual(response["assessments"]["runner_overhead"]["evidence"], "uncertain")
        self.assertEqual(response["assessments"]["agent_tool_defect"]["evidence"], "uncertain")
        self.assertEqual(response["assessments"]["model_comparison"]["evidence"], "not_supported")

    def test_api_failure_and_unusable_model_answers_raise(self) -> None:
        item = classify_mod.prepare([FIXTURE])[0]

        def fail_429(_body: dict[str, object], _key: str) -> dict[str, object]:
            raise classify_mod.HttpStatusError(429)

        with self.assertRaisesRegex(classify_mod.HttpStatusError, "HTTP 429"):
            classify_mod.classify(item, "fake-test-key", send=fail_429)

        partial = make_answers()
        del partial["model_comparison"]
        with self.assertRaisesRegex(ValueError, "model_comparison"):
            classify_mod.classify(item, "fake-test-key", send=lambda *_: make_response(partial))

        invalid = make_answers()
        invalid["model_comparison"] = {"type": "noul", "noul": 1.1}
        with self.assertRaisesRegex(ValueError, "model_comparison"):
            classify_mod.classify(item, "fake-test-key", send=lambda *_: make_response(invalid))

        boolean_prob = make_answers()
        boolean_prob["model_comparison"] = {"type": "noul", "noul": True}
        with self.assertRaisesRegex(ValueError, "model_comparison"):
            classify_mod.classify(item, "fake-test-key", send=lambda *_: make_response(boolean_prob))

    def test_duplicate_case_ids_and_missing_evidence_fail_in_prepare(self) -> None:
        with self.assertRaisesRegex(ValueError, "Duplicate case id"):
            classify_mod.prepare([FIXTURE, {**FIXTURE, "observations": ["Different evidence"]}])
        with self.assertRaisesRegex(ValueError, "observations|observation strings"):
            classify_mod.prepare([{**FIXTURE, "observations": []}])
        with self.assertRaisesRegex(ValueError, "nonempty JSON array"):
            classify_mod.prepare([])


class RunPacketTests(unittest.TestCase):
    def _packet(self, count: int = 2) -> dict[str, object]:
        profiles = [
            {"id": f"p{i}", "source": f"src-{i}", "observations": [f"obs {i}"]}
            for i in range(count)
        ]
        return {"profiles": profiles, "narrative": [FIXTURE]}

    def test_offline_preview_json_shape_and_estimate(self) -> None:
        packet = self._packet(2)
        with tempfile.TemporaryDirectory(prefix="bats-retro-packet-") as tmp:
            packet_path = Path(tmp) / "packet.json"
            packet_path.write_text(json.dumps(packet), encoding="utf-8")
            proc = subprocess.run(
                [
                    resolve_uv(),
                    "run",
                    "--no-project",
                    "--offline",
                    str(BATS_RETRO_DIR / "run_packet.py"),
                    str(packet_path),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        summary = json.loads(proc.stdout)
        self.assertEqual(set(summary.keys()), {"requests", "profiles", "narratives", "estimatedUpperUsd"})
        self.assertEqual(summary["requests"], 3)
        self.assertEqual(summary["profiles"], 2)
        self.assertEqual(summary["narratives"], 1)
        self.assertGreater(summary["estimatedUpperUsd"], 0)

    def test_rejects_invalid_or_insufficient_cap(self) -> None:
        cases, reserves, summary = run_packet_mod.estimate_packet(self._packet(1))
        for bad_cap in (0.0, -1.0, float("nan"), float("inf"), summary["estimatedUpperUsd"] / 2):
            with self.assertRaisesRegex(ValueError, "exceeds approved cap|no valid cap"):
                run_packet_mod.run_packet_live(cases, reserves, cap_usd=bad_cap, api_key="k")

    def test_retries_http_429_and_reports_exact_usage(self) -> None:
        cases, reserves, summary = run_packet_mod.estimate_packet(self._packet(1))
        attempts: dict[str, int] = {}
        sleeps: list[float] = []

        def flaky_send(body: dict[str, object], _key: str) -> dict[str, object]:
            obs = body["state"]["observations"][0]
            count = attempts.get(obs, 0) + 1
            attempts[obs] = count
            if obs == "obs 0" and count < 3:
                raise classify_mod.HttpStatusError(429)
            return make_response(make_answers(0.8), input_tokens=50)

        result = run_packet_mod.run_packet_live(
            cases,
            reserves,
            cap_usd=summary["estimatedUpperUsd"] + 0.01,
            api_key="k",
            send=flaky_send,
            sleep=sleeps.append,
            max_workers=2,
        )
        self.assertEqual(attempts["obs 0"], 3)
        self.assertEqual(sleeps, [1.2, 2.4])
        self.assertEqual(result["requestedModel"], classify_mod.MODEL)
        self.assertEqual(result["inputTokens"], 100)
        self.assertAlmostEqual(result["costUsdAtStandardRate"], 100 * run_packet_mod.RATE_PER_MILLION / 1e6)
        self.assertEqual([row["id"] for row in result["results"]], ["p0", "example"])

    def test_non_429_failure_retains_reservation_and_aborts(self) -> None:
        cases, reserves, summary = run_packet_mod.estimate_packet(self._packet(1))
        calls = 0

        def fail_500(_body: dict[str, object], _key: str) -> dict[str, object]:
            nonlocal calls
            calls += 1
            raise classify_mod.HttpStatusError(500)

        with self.assertRaisesRegex(RuntimeError, "HTTP 500; classification incomplete"):
            run_packet_mod.run_packet_live(
                cases,
                reserves,
                cap_usd=summary["estimatedUpperUsd"] + 0.01,
                api_key="k",
                send=fail_500,
                sleep=lambda _: None,
                max_workers=1,
            )
        self.assertEqual(calls, 1)

        tracker = run_packet_mod.BudgetTracker(100)
        tracker.reserve(60)
        # Non-429 failure leaves 60 reserved, so another 50 must fail.
        with self.assertRaisesRegex(ValueError, "Approved budget would be exceeded"):
            tracker.reserve(50)

    def test_rejects_missing_negative_or_bool_input_tokens(self) -> None:
        cases, reserves, summary = run_packet_mod.estimate_packet({"profiles": [FIXTURE], "narrative": []})
        for bad_tokens in (None, -1, True, "10"):
            with self.subTest(bad_tokens=bad_tokens):
                with self.assertRaisesRegex(RuntimeError, "Missing billable input token count"):
                    run_packet_mod.run_packet_live(
                        cases,
                        reserves,
                        cap_usd=summary["estimatedUpperUsd"] + 0.01,
                        api_key="k",
                        send=lambda *_: make_response(make_answers(), input_tokens=bad_tokens),  # type: ignore[arg-type]
                        max_workers=1,
                    )


if __name__ == "__main__":
    unittest.main()
