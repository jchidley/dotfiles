"""Offline deterministic property-based tests for shared Python cores."""

from __future__ import annotations

import json
import os
from pathlib import Path
import random
import string
import sys
import tempfile
import unittest

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _helpers import REPO_ROOT, load_lib, load_script  # noqa: E402

BATS_RETRO_DIR = REPO_ROOT / "scripts" / "bats-retro"

agentupdate = load_lib("agentupdate")
agy_statusline = load_lib("agy_statusline")
clip1 = load_lib("clip1")
herdr_helix = load_lib("herdr_helix")
pimin = load_lib("pimin")
winapp = load_lib("winapp")
win_exec = load_lib("_win_exec")
classify_mod = load_script("scripts/bats-retro/classify.py", "classify", extra_sys_path=BATS_RETRO_DIR)
run_packet_mod = load_script("scripts/bats-retro/run_packet.py", "run_packet", extra_sys_path=BATS_RETRO_DIR)
jev_mod = load_script("tests/check-agent-instructions-jev.py", "check_agent_instructions_jev")

ITERATIONS = 200


def _rand_text(rng: random.Random, alphabet: str, max_len: int = 80) -> str:
    return "".join(rng.choice(alphabet) for _ in range(rng.randint(0, max_len)))


def _rand_json_value(rng: random.Random, depth: int = 0) -> object:
    if depth >= 2:
        choices = [
            None,
            True,
            False,
            rng.randint(-1000, 1000),
            rng.choice([0.0, -1.5, 50.0, 100.5, float("nan"), float("inf"), float("-inf")]),
            _rand_text(rng, string.ascii_letters + "0123456789:-Z. ", 16),
        ]
        return rng.choice(choices)
    kind = rng.randint(0, 3)
    if kind == 0:
        return _rand_json_value(rng, 2)
    if kind == 1:
        return [_rand_json_value(rng, depth + 1) for _ in range(rng.randint(0, 4))]
    keys = [
        "model", "id", "display_name", "context_window", "used_percentage",
        "used_percent", "agent_state", "terminal_width", "quota", "rate_limits",
        "quotas", "gemini-5h", "gemini-7d", "claude-5h", "claude-7d",
        "remaining_fraction", "remaining_percentage", "remaining_percent",
        "used_fraction", "reset_in_seconds", "reset_time", "resets_at", "label",
        "workspace", "current_dir", "project_dir", "cwd",
    ]
    return {rng.choice(keys): _rand_json_value(rng, depth + 1) for _ in range(rng.randint(0, 5))}


class Clip1PropertyTests(unittest.TestCase):
    def test_flatten_invariants(self) -> None:
        rng = random.Random(20261220)
        alphabet = "abcXYZ0123 \t\r\n\\`/-_\"'é"
        for _ in range(ITERATIONS):
            raw = _rand_text(rng, alphabet, 120)
            for no_space in (False, True):
                out = clip1.flatten_text(raw, no_space=no_space)
                self.assertNotIn("\n", out)
                self.assertNotIn("\r", out)
                self.assertEqual(out, out.strip(" \t\r"))
                self.assertEqual(
                    clip1.flatten_text(out, no_space=no_space),
                    out,
                    f"flatten_text not idempotent for no_space={no_space}: {raw!r} -> {out!r}",
                )

    def test_whitespace_only_always_empty(self) -> None:
        rng = random.Random(20261221)
        for _ in range(ITERATIONS):
            raw = _rand_text(rng, " \t\r\n", 40)
            self.assertEqual(clip1.flatten_text(raw, no_space=False), "")
            self.assertEqual(clip1.flatten_text(raw, no_space=True), "")


class AgentUpdatePropertyTests(unittest.TestCase):
    def test_dedup_and_orchestration_invariants(self) -> None:
        rng = random.Random(20261222)
        for _ in range(ITERATIONS):
            subset = [rng.choice(agentupdate.DEFAULT_AGENTS) for _ in range(rng.randint(1, 8))]
            expected_order = tuple(dict.fromkeys(subset))
            cfg = agentupdate.parse_args(subset)
            self.assertEqual(cfg.targets, expected_order)
            self.assertTrue(cfg.explicit_mode)

            fail_fast = rng.choice((False, True))
            present = {agent: rng.choice((True, False)) for agent in agentupdate.DEFAULT_AGENTS}
            codes = {agent: rng.choice((0, 0, 1, 2, 127)) for agent in agentupdate.DEFAULT_AGENTS}
            executed: list[str] = []

            def resolve(agent: str) -> list[str] | None:
                return [f"/bin/{agent}"] if present[agent] else None

            def execute(argv: list[str]) -> int:
                name = Path(argv[0]).name
                executed.append(name)
                return codes[name]

            run_cfg = agentupdate.Config(
                targets=expected_order,
                explicit_mode=rng.choice((False, True)),
                include_extensions=rng.choice((False, True)),
                fail_fast=fail_fast,
                show_help=False,
            )
            results, rc = agentupdate.run_updates(
                run_cfg,
                resolve=resolve,
                execute=execute,
                on_header=lambda *_: None,
                on_error=lambda *_: None,
            )
            self.assertEqual([r.agent for r in results], list(expected_order))
            self.assertEqual(rc, 1 if any(r.failed for r in results) else 0)
            if not run_cfg.explicit_mode:
                for res in results:
                    if not present[res.agent] and res.status != "not run":
                        self.assertFalse(res.failed)
            if fail_fast:
                first_fail = next((i for i, r in enumerate(results) if r.failed), None)
                if first_fail is not None:
                    self.assertTrue(all(r.status == "not run" for r in results[first_fail + 1 :]))
                    for later in expected_order[first_fail + 1 :]:
                        self.assertNotIn(later, executed)


class PiminPropertyTests(unittest.TestCase):
    def test_literal_args_and_os_tools_invariants(self) -> None:
        rng = random.Random(20261223)
        alphabet = string.ascii_letters + "0123456789 -_'\"\\/*"
        for _ in range(ITERATIONS):
            user_args = [_rand_text(rng, alphabet, 20) for _ in range(rng.randint(0, 6))]
            invoked = rng.choice(("pimin", "jpimin"))
            is_windows = rng.choice((False, True))
            command, argv = pimin.build_command(invoked, user_args, is_windows=is_windows)
            self.assertEqual(argv[len(argv) - len(user_args) :], user_args)
            expected_shell = "powershell" if is_windows else "bash"
            tools_idx = argv.index("--tools")
            self.assertIn(expected_shell, argv[tools_idx + 1].split(","))
            if invoked == "jpimin":
                self.assertEqual(command, "jpi")
                self.assertNotIn("codemode", argv[tools_idx + 1].split(","))
            else:
                self.assertEqual(command, "pi")
                self.assertIn("codemode", argv[tools_idx + 1].split(","))


class StatusLinePropertyTests(unittest.TestCase):
    def test_total_and_formatting_invariants(self) -> None:
        rng = random.Random(20261224)
        for _ in range(ITERATIONS):
            payload = _rand_json_value(rng)
            output = agy_statusline.format_status_line(
                payload,
                now_ms=1_800_000_000_000.0,
                color=False,
                home="/home/jack",
            )
            self.assertNotIn("\x1b", output)
            lines = output.split("\n")
            self.assertEqual(len(lines), 2)
            top_parts = lines[0].split(" | ")
            bottom_parts = lines[1].split(" | ")
            expected_top = 3 if agy_statusline.extract_workspace_dir(payload) is not None else 2
            self.assertEqual(len(top_parts), expected_top)
            self.assertEqual(len(bottom_parts), 3)
            if isinstance(payload, dict):
                width = payload.get("terminal_width")
                if isinstance(width, (int, float)) and not isinstance(width, bool) and width < 80:
                    self.assertNotIn("(", bottom_parts[1])
                    self.assertNotIn("(", bottom_parts[2])

    def test_directory_formatting_invariants(self) -> None:
        rng = random.Random(20261232)
        seg_alphabet = string.ascii_letters + string.digits + "_-."
        for _ in range(ITERATIONS):
            is_win = rng.choice((False, True))
            if is_win:
                home = rng.choice((r"C:\Users\jack", r"C:\Users\Jack", r"\\wsl.localhost\Ubuntu\home\jack"))
                sep = rng.choice(("\\", "/"))
                base_choice = rng.choice(("exact", "under", "sibling", "other"))
                if base_choice == "exact":
                    raw = home
                elif base_choice == "under":
                    raw_home = home.swapcase() if (home[0].isalpha() and rng.choice((False, True))) else home
                    extra = ["".join(rng.choice(seg_alphabet) for _ in range(rng.randint(1, 6))) for _ in range(rng.randint(1, 3))]
                    raw = raw_home + sep + sep.join(extra)
                elif base_choice == "sibling":
                    raw = home + "son" + sep + "repo"
                else:
                    raw = r"D:\work" + sep + "repo"
                if rng.choice((False, True)):
                    raw += sep * rng.randint(1, 2)
            else:
                home = "/home/jack"
                base_choice = rng.choice(("exact", "under", "sibling", "other"))
                if base_choice == "exact":
                    raw = home
                elif base_choice == "under":
                    extra = ["".join(rng.choice(seg_alphabet) for _ in range(rng.randint(1, 6))) for _ in range(rng.randint(1, 3))]
                    raw = home + "/" + "/".join(extra)
                elif base_choice == "sibling":
                    raw = home + "son/repo"
                else:
                    raw = rng.choice(("/", "/tmp/work", "/opt/tools/app"))
                if rng.choice((False, True)):
                    raw += "/" * rng.randint(1, 2)

            if rng.choice((False, True)) and len(raw) > 2:
                pos = rng.randint(1, len(raw) - 1)
                raw = raw[:pos] + rng.choice(("\r", "\n")) + raw[pos:]

            out = agy_statusline.format_directory(raw, home=home)
            self.assertIsNotNone(out)
            assert out is not None
            self.assertNotIn("\n", out)
            self.assertNotIn("\r", out)
            self.assertEqual(agy_statusline.format_directory(out, home=home), out)
            if out.startswith("~"):
                self.assertTrue(out == "~" or out[1] in ("/", "\\"), f"unexpected tilde prefix: {out!r}")

            base_payload = {
                "workspace": {"current_dir": raw},
                "model": {"display_name": "Gemini"},
                "agent_state": "working",
                "quota": {"gemini-5h": {"remaining_fraction": 0.5, "reset_in_seconds": 600}},
            }
            narrow = agy_statusline.format_status_line({**base_payload, "terminal_width": 60}, home=home, color=False)
            wide = agy_statusline.format_status_line({**base_payload, "terminal_width": 120}, home=home, color=False)
            self.assertEqual(narrow.split("\n")[0], wide.split("\n")[0])


class WinappPropertyTests(unittest.TestCase):
    def test_registry_roundtrip_and_invalid_names(self) -> None:
        rng = random.Random(20261225)
        first_chars = string.ascii_lowercase
        rest_chars = string.ascii_lowercase + string.digits + "-"
        for _ in range(ITERATIONS):
            count = rng.randint(0, 8)
            used: set[str] = set()
            entries: list[tuple[str, str]] = []
            for _ in range(count):
                name = rng.choice(first_chars) + _rand_text(rng, rest_chars, 10)
                if name in used:
                    continue
                used.add(name)
                exe = "C:\\Apps\\" + _rand_text(rng, string.ascii_letters + "0123456789 _-.", 15) + ".exe"
                entries.append((name, exe))
            raw = winapp.serialize_registry(entries)
            self.assertEqual(winapp.parse_registry(raw), entries)

        for bad_name in ("", "1abc", "Abc", "-abc", "a_b", "a b", "a/b"):
            with self.assertRaises(ValueError, msg=bad_name):
                winapp.validate_app_name(bad_name)


class HerdrHelixPropertyTests(unittest.TestCase):
    def test_open_command_and_extension_invariants(self) -> None:
        rng = random.Random(20261226)
        for _ in range(ITERATIONS):
            raw = _rand_text(rng, string.ascii_letters + '0123456789/\\"\'-_ ', 40)
            cmd = herdr_helix.format_open_command(raw)
            self.assertTrue(cmd.startswith(':open "'))
            self.assertTrue(cmd.endswith('"'))
            inner = cmd[len(':open "') : -1]
            self.assertEqual(
                inner.replace(r"\"", '"').replace(r"\\", "\\"),
                raw,
            )

        for bad_ext in ("", "-md", "_md", "../md", "a/b", "a b", "md.txt"):
            with self.assertRaises(herdr_helix.CliError, msg=bad_ext):
                herdr_helix.parse_args(["-", bad_ext])


class WinExecPropertyTests(unittest.TestCase):
    def test_extension_priority_and_directory_precedence_invariants(self) -> None:
        rng = random.Random(20261227)
        exts = win_exec.WINDOWS_EXTENSIONS
        with tempfile.TemporaryDirectory(prefix="win-exec-prop-") as tmp:
            base = Path(tmp)
            for iteration in range(ITERATIONS):
                case_dir = base / f"case-{iteration}"
                dir_count = rng.randint(1, 3)
                dirs = [case_dir / f"d{d}" for d in range(dir_count)]
                for d in dirs:
                    d.mkdir(parents=True)

                expected: list[str] | None = None
                for d in dirs:
                    present = {ext for ext in exts if rng.random() < 0.45}
                    for ext in present:
                        candidate = d / f"tool{ext}"
                        candidate.write_text("", encoding="utf-8")
                    if expected is None:
                        for ext in exts:
                            if ext in present:
                                winner = str(d / f"tool{ext}")
                                expected = (
                                    ["pwsh-prop", "-NoLogo", "-NoProfile", "-File", winner]
                                    if ext == ".ps1"
                                    else [winner]
                                )
                                break

                search_path = os.pathsep.join(str(d) for d in dirs)
                actual = win_exec.resolve_windows_command("tool", path=search_path, pwsh="pwsh-prop")
                self.assertEqual(actual, expected)


class BatsRetroPropertyTests(unittest.TestCase):
    def test_prepare_privacy_invariant(self) -> None:
        rng = random.Random(20261228)
        for iteration in range(ITERATIONS):
            count = rng.randint(1, 4)
            sentinels: list[tuple[str, str]] = []
            cases: list[dict[str, object]] = []
            for j in range(count):
                case_id = f"SECRET-ID-{iteration}-{j}-{_rand_text(rng, string.ascii_letters, 8)}"
                source = f"SECRET-SRC-{iteration}-{j}-{_rand_text(rng, string.ascii_letters, 8)}"
                obs = [f"obs-{_rand_text(rng, string.ascii_letters + ' ', 12)}x" for _ in range(rng.randint(1, 3))]
                sentinels.append((case_id, source))
                cases.append({"id": case_id, "source": source, "observations": obs})

            prepared = classify_mod.prepare(cases)
            self.assertEqual(len(prepared), count)
            for (case_id, source), item in zip(sentinels, prepared):
                body = item["request"]
                self.assertEqual(set(body.keys()), {"model", "state", "questions"})
                serialized = json.dumps(body)
                self.assertNotIn(case_id, serialized)
                self.assertNotIn(source, serialized)

    def test_parse_classification_threshold_and_validation_invariants(self) -> None:
        rng = random.Random(20261229)
        item = classify_mod.prepare(
            [{"id": "p", "source": "s", "observations": ["observed"]}]
        )[0]
        labels = list(classify_mod.QUESTIONS.keys())
        for _ in range(ITERATIONS):
            probs = {label: rng.random() for label in labels}
            answers = {label: {"type": "noul", "noul": probs[label]} for label in labels}
            parsed = classify_mod.parse_classification(item, {"model": "jev-test", "answers": answers})
            for label, prob in probs.items():
                expected = "supported" if prob > 0.7 else "not_supported" if prob < 0.3 else "uncertain"
                self.assertEqual(parsed["assessments"][label]["evidence"], expected)
                self.assertEqual(parsed["assessments"][label]["probability"], prob)

        for bad in (-0.01, 1.01, float("nan"), float("inf"), float("-inf"), True, False, "0.5"):
            answers = {label: {"type": "noul", "noul": 0.5} for label in labels}
            answers[labels[0]] = {"type": "noul", "noul": bad}
            with self.assertRaises(ValueError, msg=repr(bad)):
                classify_mod.parse_classification(item, {"model": "jev-test", "answers": answers})

    def test_budget_tracker_cap_invariant(self) -> None:
        rng = random.Random(20261230)
        for _ in range(ITERATIONS):
            max_tokens = rng.randint(0, 500)
            tracker = run_packet_mod.BudgetTracker(max_tokens)
            active: list[int] = []
            for _step in range(30):
                op = rng.choice(("reserve", "commit", "release", "retain"))
                prev_used, prev_reserved = tracker.used, tracker.reserved
                if op == "reserve":
                    tokens = rng.randint(0, max_tokens + 20)
                    if prev_used + prev_reserved + tokens <= max_tokens:
                        tracker.reserve(tokens)
                        active.append(tokens)
                    else:
                        with self.assertRaises(ValueError):
                            tracker.reserve(tokens)
                        self.assertEqual((tracker.used, tracker.reserved), (prev_used, prev_reserved))
                elif op == "commit" and active:
                    idx = rng.randrange(len(active))
                    reservation = active[idx]
                    actual = rng.randint(0, reservation + 50)
                    if prev_used + actual + (prev_reserved - reservation) <= max_tokens:
                        tracker.commit(reservation, actual)
                        active.pop(idx)
                    else:
                        with self.assertRaises(ValueError):
                            tracker.commit(reservation, actual)
                        self.assertEqual((tracker.used, tracker.reserved), (prev_used, prev_reserved))
                elif op == "release" and active:
                    reservation = active.pop(rng.randrange(len(active)))
                    tracker.release(reservation)
                elif op == "retain" and active:
                    # Non-429 failure keeps reservation permanently accounted for.
                    active.pop(rng.randrange(len(active)))

                self.assertGreaterEqual(tracker.used, 0)
                self.assertGreaterEqual(tracker.reserved, 0)
                self.assertLessEqual(tracker.used + tracker.reserved, max_tokens)


class JevEvaluatorPropertyTests(unittest.TestCase):
    def test_evaluate_answers_threshold_and_validation_invariants(self) -> None:
        rng = random.Random(20261231)
        inv = jev_mod.InvariantSpec("inv_a", "Is it true?", "yes", "no")
        target = jev_mod.TargetSpec("home/AGENTS.md", (inv,))
        for _ in range(ITERATIONS):
            fail_t = rng.uniform(0.01, 0.49)
            pass_t = rng.uniform(0.51, 0.99)
            prob = rng.choice([0.0, fail_t, pass_t, 1.0, rng.random()])
            results = jev_mod.evaluate_answers(
                target,
                {"answers": {"inv_a": {"type": "noul", "noul": prob}}},
                pass_threshold=pass_t,
                fail_threshold=fail_t,
            )
            self.assertEqual(len(results), 1)
            expected = "PASS" if prob >= pass_t else "FAIL" if prob <= fail_t else "AMBIGUOUS"
            self.assertEqual(results[0].verdict, expected)

        for bad in (True, False, -0.1, 1.1):
            with self.assertRaises((TypeError, ValueError), msg=repr(bad)):
                jev_mod.evaluate_answers(
                    target,
                    {"answers": {"inv_a": {"type": "noul", "noul": bad}}},
                    pass_threshold=0.7,
                    fail_threshold=0.3,
                )


class HerdrSessionReportingPropertyTests(unittest.TestCase):
    def test_session_report_and_rpc_cli_parity_invariants(self) -> None:
        rng = random.Random(20261233)
        alphabet = string.ascii_letters + string.digits + "_-./:\\"
        for _ in range(ITERATIONS):
            endpoint = "e" + _rand_text(rng, alphabet, 24)
            pane_id = "p" + _rand_text(rng, string.ascii_letters + string.digits + ":", 12)
            conv_id = _rand_text(rng, string.ascii_letters + string.digits + "-_", 16)
            sess_id = _rand_text(rng, string.ascii_letters + string.digits + "-_", 16)
            transcript = _rand_text(rng, alphabet + " ", 24)
            herdr_env = rng.choice(("1", "0", "", "true"))
            env = {"HERDR_ENV": herdr_env, "HERDR_PANE_ID": f"  {pane_id}  ", "HERDR_SOCKET_PATH": f" {endpoint} "}
            payload = {"conversation_id": f" {conv_id} ", "session_id": f" {sess_id} ", "transcript_path": transcript}
            report = agy_statusline.parse_herdr_session_report(payload, env)
            expected_sid = conv_id or sess_id
            if herdr_env != "1" or not expected_sid:
                self.assertIsNone(report)
                continue
            self.assertIsNotNone(report)
            assert report is not None
            self.assertEqual(report.endpoint, endpoint.strip())
            self.assertEqual(report.pane_id, pane_id.strip())
            self.assertEqual(report.session_id, expected_sid)
            expected_transcript = transcript.strip() or None
            self.assertEqual(report.transcript_path, expected_transcript)

            seq = rng.randint(0, 10**12)
            rpc = agy_statusline.build_herdr_rpc_request(report, seq=seq)
            cli = agy_statusline.build_herdr_cli_args(report, seq=seq, command=("herdr",))
            params = rpc["params"]
            self.assertEqual(rpc["method"], "pane.report_agent_session")
            self.assertEqual(rpc["id"], f"{agy_statusline.HERDR_SOURCE}:{seq}")
            self.assertEqual(cli[0:3], ["herdr", "pane", "report-agent-session"])
            self.assertEqual(cli[3], params["pane_id"])
            self.assertEqual(cli[cli.index("--source") + 1], params["source"])
            self.assertEqual(cli[cli.index("--agent") + 1], params["agent"])
            self.assertEqual(cli[cli.index("--seq") + 1], str(params["seq"]))
            self.assertEqual(cli[cli.index("--agent-session-id") + 1], params["agent_session_id"])
            if expected_transcript is None:
                self.assertNotIn("agent_session_path", params)
                self.assertNotIn("--agent-session-path", cli)
            else:
                self.assertEqual(cli[cli.index("--agent-session-path") + 1], params["agent_session_path"])

    def test_cache_filename_safety_and_boundary_invariants(self) -> None:
        rng = random.Random(20261234)
        alphabet = string.ascii_letters + string.digits + r":\/.-_ "
        unsafe_chars = set('<>:"/\\|?*\0')
        for _ in range(ITERATIONS):
            endpoint = "e" + _rand_text(rng, alphabet, 24).strip()
            pane_id = "p" + _rand_text(rng, alphabet, 16).strip()
            name = agy_statusline.herdr_cache_filename(endpoint, pane_id)
            self.assertEqual(name, agy_statusline.herdr_cache_filename(endpoint, pane_id))
            self.assertTrue(name.startswith("agy-herdr-session-") and name.endswith(".json"))
            self.assertFalse(any(ch in unsafe_chars for ch in name))

            entry = agy_statusline.HerdrCacheEntry(
                endpoint=endpoint,
                pane_id=pane_id,
                session_id="s-" + str(rng.randint(1, 999)),
                transcript_path=None if rng.choice((False, True)) else "/tmp/t.jsonl",
                reported_at=rng.uniform(-1e6, 1e6),
            )
            self.assertEqual(agy_statusline.parse_cache_entry(agy_statusline.serialize_cache_entry(entry)), entry)

            report = agy_statusline.HerdrSessionReport(
                endpoint=endpoint,
                pane_id=pane_id,
                session_id=entry.session_id,
                transcript_path=entry.transcript_path,
            )
            ttl = rng.uniform(0.0, 100.0)
            delta = rng.uniform(-50.0, 150.0)
            now = entry.reported_at + delta
            expected = 0.0 <= (now - entry.reported_at) < ttl
            self.assertEqual(agy_statusline.is_cache_fresh(entry, report, now=now, ttl_secs=ttl), expected)

    def test_response_validation_invariants(self) -> None:
        rng = random.Random(20261235)
        for _ in range(ITERATIONS):
            has_result = rng.choice((False, True))
            error_kind = rng.choice(("absent", "null", "str", "dict", "bool", "int", "empty_str"))
            obj: dict[str, object] = {"id": "req-1"}
            if has_result:
                obj["result"] = rng.choice((None, {}, {"ok": True}, []))
            if error_kind == "null":
                obj["error"] = None
            elif error_kind == "str":
                obj["error"] = "boom"
            elif error_kind == "dict":
                obj["error"] = {"code": "err"}
            elif error_kind == "bool":
                obj["error"] = rng.choice((False, True))
            elif error_kind == "int":
                obj["error"] = rng.choice((0, 1))
            elif error_kind == "empty_str":
                obj["error"] = ""
            prefix = rng.choice(("", "\n", "  \n\t\n"))
            raw = (prefix + json.dumps(obj) + "\n").encode("utf-8")
            should_succeed = has_result and error_kind in ("absent", "null")
            if should_succeed:
                self.assertEqual(agy_statusline.parse_herdr_response(raw), obj)
            else:
                with self.assertRaises(agy_statusline.HerdrReportError):
                    agy_statusline.parse_herdr_response(raw)

    def test_sync_state_machine_dedup_ttl_and_retry_invariants(self) -> None:
        rng = random.Random(20261236)
        endpoints = ("/tmp/a.sock", "/tmp/b.sock")
        panes = ("p1", "p2")
        sessions = ("s1", "s2")
        transcripts = (None, "/tmp/t1", "/tmp/t2")
        for _ in range(20):
            cache: list[agy_statusline.HerdrCacheEntry | None] = [None]
            ttl = rng.uniform(0.0, 20.0)
            now = 100.0
            seq = 0
            for _step in range(15):
                seq += 1
                now += rng.uniform(-5.0, 15.0)
                report = agy_statusline.HerdrSessionReport(
                    endpoint=rng.choice(endpoints),
                    pane_id=rng.choice(panes),
                    session_id=rng.choice(sessions),
                    transcript_path=rng.choice(transcripts),
                )
                should_fail = rng.random() < 0.3
                prev_cache = cache[0]
                expected_fresh = agy_statusline.is_cache_fresh(prev_cache, report, now=now, ttl_secs=ttl)
                sent_count = 0

                def send(_r: agy_statusline.HerdrSessionReport, _s: int) -> None:
                    nonlocal sent_count
                    sent_count += 1
                    if should_fail:
                        raise agy_statusline.HerdrReportError("injected failure")

                if not expected_fresh and should_fail:
                    with self.assertRaises(agy_statusline.HerdrReportError):
                        agy_statusline.sync_herdr_session(
                            report,
                            now=now,
                            seq=seq,
                            ttl_secs=ttl,
                            read_cache=lambda: cache[0],
                            write_cache=lambda e: cache.__setitem__(0, e),
                            send=send,
                        )
                    self.assertEqual(sent_count, 1)
                    self.assertEqual(cache[0], prev_cache)
                else:
                    status = agy_statusline.sync_herdr_session(
                        report,
                        now=now,
                        seq=seq,
                        ttl_secs=ttl,
                        read_cache=lambda: cache[0],
                        write_cache=lambda e: cache.__setitem__(0, e),
                        send=send,
                    )
                    if expected_fresh:
                        self.assertEqual(status, "deduplicated")
                        self.assertEqual(sent_count, 0)
                        self.assertEqual(cache[0], prev_cache)
                    else:
                        self.assertEqual(status, "reported")
                        self.assertEqual(sent_count, 1)
                        self.assertEqual(
                            cache[0],
                            agy_statusline.HerdrCacheEntry(
                                endpoint=report.endpoint,
                                pane_id=report.pane_id,
                                session_id=report.session_id,
                                transcript_path=report.transcript_path,
                                reported_at=now,
                            ),
                        )


if __name__ == "__main__":
    unittest.main()
