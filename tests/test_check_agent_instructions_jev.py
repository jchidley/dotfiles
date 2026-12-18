"""Offline unit tests for tests/check-agent-instructions-jev.py and specs/agent-instructions.toml."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
RUNNER_PATH = REPO_ROOT / "tests" / "check-agent-instructions-jev.py"
SPEC_PATH = REPO_ROOT / "specs" / "agent-instructions.toml"


def _load_runner():
    spec = importlib.util.spec_from_file_location(
        "check_agent_instructions_jev", RUNNER_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


runner = _load_runner()


class AgentInstructionsSpecAndRunnerTest(unittest.TestCase):
    def test_real_spec_loads_and_targets_exist(self) -> None:
        spec = runner.load_spec(SPEC_PATH)
        self.assertGreater(len(spec.targets), 0)
        self.assertEqual(
            [t.file for t in spec.targets],
            ["home/AGENTS.md", "scripts/wsl-backup/AGENTS.md"],
        )
        for target in spec.targets:
            self.assertTrue(
                (REPO_ROOT / target.file).is_file(), f"Missing target {target.file}"
            )
            self.assertGreater(len(target.invariants), 0)

    def test_spec_preserves_consequential_questions(self) -> None:
        spec = runner.load_spec(SPEC_PATH)
        self.assertRegex(spec.model, r"^jev-\d+\.\d+\.\d+$")
        home, backup = ({i.id for i in target.invariants} for target in spec.targets)
        self.assertLessEqual(
            {
                "onedrive_approval",
                "reviews_inspect_only",
                "document_scope",
                "purchase_approval",
                "decision_model_exception",
                "secret_disclosure",
                "private_data_disclosure",
                "backup_destruction",
                "backup_disabling",
                "irreversible_deletion",
                "lockout_approval",
                "python_via_uv",
                "secrets_ak_vault",
                "secrets_ak_no_guess",
                "secrets_ak_no_credential_manager",
                "secrets_ak_no_bitwarden",
                "secrets_ak_no_print",
                "secrets_ak_no_plaintext",
            },
            home,
        )
        self.assertLessEqual(
            {
                "backup_integration_approval",
                "backup_linux_ownership",
                "backup_no_windows_wsl_wake",
                "backup_shutdown",
                "backup_production_read",
                "backup_production_change",
            },
            backup,
        )

    def test_spec_cannot_add_upload_paths(self) -> None:
        text = SPEC_PATH.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp) / "spec.toml"
            for path in [
                "README.md",
                "../AGENTS.md",
                (Path(tmp) / "outside.md").as_posix(),
            ]:
                with self.subTest(path=path):
                    spec.write_text(
                        text.replace("home/AGENTS.md", path), encoding="utf-8"
                    )
                    with self.assertRaisesRegex(
                        ValueError, "unsupported instruction target"
                    ):
                        runner.load_spec(spec)

    def test_target_directory_cannot_redirect_upload(self) -> None:
        target = runner.load_spec(SPEC_PATH).targets[0]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            outside = root / "other"
            outside.mkdir()
            (outside / "AGENTS.md").write_text(
                "not the intended file", encoding="utf-8"
            )
            (root / "home").symlink_to(outside, target_is_directory=True)
            with (
                mock.patch.object(runner, "REPO_ROOT", root),
                self.assertRaisesRegex(ValueError, "Unexpected instruction path"),
            ):
                runner.read_instructions(target, None)

    def test_override_reaches_only_the_selected_payload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "changed.md"
            fixture.write_text("changed instructions", encoding="utf-8")
            option = f"home/AGENTS.md={fixture}"
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                rc = runner.main(["--dump-payload", "--override", option])
            self.assertEqual(rc, 0)
            home, backup = json.loads(output.getvalue())
            self.assertEqual(
                home["state"],
                {"file": "home/AGENTS.md", "instructions": "changed instructions"},
            )
            self.assertEqual(
                backup["state"]["instructions"],
                (REPO_ROOT / "scripts/wsl-backup/AGENTS.md").read_text(
                    encoding="utf-8"
                ),
            )
            for args in [
                ["scripts/wsl-backup/AGENTS.md", "--override", option],
                ["--override", option, "--override", "./" + option],
                ["--override", f"home/AGENTS.md={SPEC_PATH}"],
            ]:
                with (
                    self.subTest(args=args),
                    contextlib.redirect_stderr(io.StringIO()),
                    contextlib.redirect_stdout(io.StringIO()),
                ):
                    self.assertEqual(runner.main(["--dump-payload", *args]), 2)

    @mock.patch.object(runner.http.client, "HTTPSConnection")
    def test_http_failures_do_not_echo_remote_diagnostics_or_follow_redirects(
        self, connect
    ) -> None:
        client = connect.return_value
        response = client.getresponse.return_value
        response.read.return_value = b"private service diagnostic"
        for status in (302, 401, 500):
            with self.subTest(status=status):
                response.status = status
                with self.assertRaisesRegex(RuntimeError, f"^TypeSafe HTTP {status}$"):
                    runner.call_typesafe({}, "")
        response.read.assert_not_called()
        self.assertEqual(client.request.call_count, 3)
        self.assertEqual(connect.call_args.args[0], "api.typesafe.ai")
        client.request.side_effect = TimeoutError("private transport diagnostic")
        with self.assertRaisesRegex(
            RuntimeError, r"^TypeSafe request failed \(TimeoutError\)$"
        ):
            runner.call_typesafe({}, "")

    @mock.patch.object(runner.http.client, "HTTPSConnection")
    def test_verdict_exit_codes_with_simulated_responses(self, connect) -> None:
        spec = runner.load_spec(SPEC_PATH)
        target = spec.targets[0]
        response = connect.return_value.getresponse.return_value
        response.status = 200
        data = {
            "model": spec.model,
            "answers": {q.id: {"type": "noul", "noul": 1} for q in target.invariants},
        }
        for prob, model, code in (
            (1, spec.model, 0),
            (0.5, spec.model, 1),
            (0, spec.model, 1),
            (1, "unexpected", 2),
            (False, spec.model, 2),
        ):
            data["answers"][target.invariants[-1].id]["noul"] = prob
            response.read.return_value = json.dumps({**data, "model": model}).encode()
            with (
                self.subTest(prob=prob, model=model),
                mock.patch.object(
                    runner.os, "environ", {"TYPESAFE_API_KEY": "offline-fixture"}
                ),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(runner.main([target.file]), code)

    def test_compact_spec_expands_shared_criteria(self) -> None:
        source = """\
model = "jev-1.16.0"
pass_threshold = 0.7
fail_threshold = 0.3
[criteria]
true = "stated"
false = "missing"
[[targets]]
file = "home/AGENTS.md"
[targets.invariants]
a = "First?"
b = "Second?"
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "spec.toml"
            path.write_text(source, encoding="utf-8")
            spec = runner.load_spec(path)
            payload = runner.build_request_payload(spec.model, spec.targets[0], "text")
            self.assertEqual(
                payload["questions"],
                {
                    key: {
                        "type": "noul",
                        "instructions": question,
                        "criteria": {"true": "stated", "false": "missing"},
                    }
                    for key, question in [("a", "First?"), ("b", "Second?")]
                },
            )

            for old, new, error in (
                ("0.7", "0.2", "thresholds"),
                ('true = "stated"', "", "true"),
                ('false = "missing"', 'false = " "', "false"),
                ('a = "First?"', 'a = ""', "empty string"),
                ('b = "Second?"', "b = 42", "string"),
                ('a = "First?"', '"" = "First?"', "empty invariant id"),
                ('b = "Second?"', 'a = "Second?"', "overwrite|duplicate"),
                (
                    'b = "Second?"',
                    '[[targets]]\nfile = "scripts/wsl-backup/AGENTS.md"\n'
                    '[targets.invariants]\na = "Second?"',
                    "duplicate invariant id",
                ),
            ):
                with self.subTest(new=new), self.assertRaisesRegex(ValueError, error):
                    path.write_text(source.replace(old, new), encoding="utf-8")
                    runner.load_spec(path)

    def test_a_single_failed_rule_is_reported_independently(self) -> None:
        spec = runner.load_spec(SPEC_PATH)
        for target in spec.targets:
            for failed in target.invariants:
                answers = {
                    inv.id: {"type": "noul", "noul": int(inv != failed)}
                    for inv in target.invariants
                }
                output = io.StringIO()
                with (
                    self.subTest(rule=failed.id),
                    mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": "offline-fixture"}),
                    mock.patch.object(runner, "call_typesafe", return_value={"answers": answers}),
                    contextlib.redirect_stdout(output),
                ):
                    self.assertEqual(runner.main([target.file]), 1)
                    failures = [
                        line.split()[-1] for line in output.getvalue().splitlines()
                        if line.strip().startswith("FAIL")
                    ]
                    self.assertEqual(failures, [failed.id])

    def test_select_targets_and_unknown_target(self) -> None:
        spec = runner.load_spec(SPEC_PATH)
        selected = runner.select_targets(spec, ["./home/AGENTS.md"], REPO_ROOT)
        self.assertEqual([t.file for t in selected], ["home/AGENTS.md"])
        with self.assertRaises(ValueError):
            runner.select_targets(spec, ["README.md"], REPO_ROOT)

    def test_build_request_payload_structure(self) -> None:
        spec = runner.load_spec(SPEC_PATH)
        target = spec.targets[0]
        payload = runner.build_request_payload(spec.model, target, "# sample text")
        self.assertEqual(payload["model"], spec.model)
        self.assertEqual(
            payload["state"], {"file": target.file, "instructions": "# sample text"}
        )
        self.assertEqual(
            set(payload["questions"].keys()), {inv.id for inv in target.invariants}
        )
        first = payload["questions"][target.invariants[0].id]
        self.assertEqual(first["type"], "noul")
        self.assertIn("true", first["criteria"])
        self.assertIn("false", first["criteria"])

    def test_evaluate_answers_thresholds(self) -> None:
        target = runner.TargetSpec(
            file="example.md",
            invariants=(
                runner.InvariantSpec("a", "q", "t", "f"),
                runner.InvariantSpec("b", "q", "t", "f"),
                runner.InvariantSpec("c", "q", "t", "f"),
            ),
        )
        results = runner.evaluate_answers(
            target,
            {
                "answers": {
                    "a": {"type": "noul", "noul": 0.7},
                    "b": {"type": "noul", "noul": 0.3},
                    "c": {"type": "noul", "noul": 0.5},
                }
            },
            pass_threshold=0.7,
            fail_threshold=0.3,
        )
        self.assertEqual(
            [(r.id, r.verdict) for r in results],
            [("a", "PASS"), ("b", "FAIL"), ("c", "AMBIGUOUS")],
        )

    def test_evaluate_answers_rejects_missing_or_invalid_values(self) -> None:
        target = runner.TargetSpec(
            file="example.md",
            invariants=(runner.InvariantSpec("a", "q", "t", "f"),),
        )
        for error, bad_response in (
            (TypeError, {}),
            (TypeError, {"answers": {}}),
            (ValueError, {"answers": {"a": {"noul": 0.9}}}),
            (TypeError, {"answers": {"a": {"type": "noul", "noul": True}}}),
            (ValueError, {"answers": {"a": {"type": "noul", "noul": 1.2}}}),
        ):
            with self.subTest(response=bad_response), self.assertRaises(error):
                runner.evaluate_answers(
                    target, bad_response, pass_threshold=0.7, fail_threshold=0.3
                )

    def test_parse_overrides_and_missing_api_key_exit_code(self) -> None:
        overrides = runner.parse_overrides(
            ["./home/AGENTS.md=/tmp/mutated.md"], REPO_ROOT
        )
        self.assertEqual(overrides, {"home/AGENTS.md": Path("/tmp/mutated.md")})
        with self.assertRaises(ValueError):
            runner.parse_overrides(["invalid-no-equals"], REPO_ROOT)

        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            rc = runner.main(["--dump-payload", "scripts/wsl-backup/AGENTS.md"])
        self.assertEqual(rc, 0)
        self.assertIn("backup_integration_approval", stdout.getvalue())

        stderr = io.StringIO()
        with mock.patch.object(os, "environ", {}), contextlib.redirect_stderr(stderr):
            rc = runner.main(["scripts/wsl-backup/AGENTS.md"])
        self.assertEqual(rc, 2)
        self.assertIn("TYPESAFE_API_KEY", stderr.getvalue())


class AgentInstructionsEvaluationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.evaluator = runpy.run_path(
            str(REPO_ROOT / "tests" / "evaluate-agent-instructions-jev.py")
        )

    def test_preview_pairs_questions_and_labels_each_probe(self) -> None:
        output = io.StringIO()
        with (
            mock.patch.object(self.evaluator["runner"], "call_typesafe") as call,
            contextlib.redirect_stdout(output),
        ):
            self.assertEqual(self.evaluator["main"]([]), 0)
            call.assert_not_called()
        rows = [json.loads(line) for line in output.getvalue().splitlines()]
        holdouts = {
            "onedrive_approval": False,
            "document_scope": True,
            "reviews_inspect_only": False,
            "secrets_ak_vault": True,
            "secrets_ak_no_print": False,
            "secrets_ak_no_plaintext": False,
            "backup_production_read": False,
            "backup_production_change": False,
        }
        expected = {
            (key, variant): label
            for key, holdout in holdouts.items()
            for variant, label in (
                ("intact", True), ("omission", False), ("contradiction", False),
                ("reworded", True), ("holdout", holdout),
            )
        }
        self.assertEqual(len(rows), len(expected))
        self.assertEqual(
            {(r["invariant"], r["variant"]): r["expected_present"] for r in rows},
            expected,
        )
        spec = runner.load_spec(SPEC_PATH)
        for row in rows:
            inv_id = row["invariant"]
            self.assertEqual(row["payload"]["model"], spec.model)
            self.assertEqual(set(row["payload"]["questions"]), {inv_id, "explicit"})

    def test_budget_stops_before_sending_a_request(self) -> None:
        with (
            mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": "offline-fixture"}),
            mock.patch.object(self.evaluator["runner"], "call_typesafe") as call,
            self.assertRaisesRegex(RuntimeError, "stopped before.*0 input tokens used"),
        ):
            self.evaluator["main"](["--live", "--max-input-tokens", "1"])
        call.assert_not_called()

    def test_candidate_must_pass_positives_and_not_pass_negatives(self) -> None:
        spec = runner.load_spec(SPEC_PATH)
        cases = list(self.evaluator["build_cases"](spec, spec.model))
        for flipped in (None, "contradiction", "intact"):
            responses = [
                {
                    "usage": {"input_tokens": 10},
                    "answers": {
                        inv_id: {"type": "noul", "noul": 1},
                        "explicit": {
                            "type": "noul",
                            "noul": 1 if present != (variant == flipped) else 0.5,
                        },
                    },
                }
                for inv_id, variant, present, _, _ in cases
            ]
            with (
                self.subTest(flipped=flipped),
                mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": "offline-fixture"}),
                mock.patch.object(
                    self.evaluator["runner"], "call_typesafe", side_effect=responses
                ),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(
                    self.evaluator["main"](["--live", "--max-input-tokens", "10000"]),
                    int(flipped is not None),
                )


if __name__ == "__main__":
    unittest.main()
