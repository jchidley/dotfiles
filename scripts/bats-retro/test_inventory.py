import io
import json
from pathlib import Path
import tempfile
import tarfile
import unittest

from inventory import index_stream, scan


def stream(*entries):
    return io.BytesIO(b"\n".join(json.dumps(entry).encode() for entry in entries))


def header(session_id):
    return {"type": "session", "id": session_id}


CALL = {"type": "message", "id": "abc", "timestamp": "t1",
        "message": {"role": "assistant", "content": [{
            "type": "toolCall", "id": "c", "name": "bash", "arguments": {"command": "./test-unit"},
        }]}}
RESULT = {"type": "message", "id": "def", "timestamp": "t2",
          "message": {"role": "toolResult", "toolCallId": "c", "isError": False,
                      "content": [{"type": "text", "text": "Bats suite\n1..2\nok 1 example\n"}]}}


class Coverage(unittest.TestCase):
    def test_pairs_indirect_execution_and_keeps_fork_locations_without_copying_output(self):
        records = {}
        for session_id in ["original", "fork"]:
            status, _, _ = index_stream(stream(header(session_id), CALL, RESULT), session_id, records)
            self.assertEqual(status, "structured-match")
        calls = [c for c in records.values() if c["kind"] == "shell_candidate"]
        self.assertEqual(len(calls), 1)
        self.assertFalse(calls[0]["arguments_mention_bats"])
        self.assertEqual({s["session"] for s in calls[0]["locations"]}, {"original", "fork"})
        [result] = calls[0]["results"].values()
        self.assertTrue(result["tap_markers"])
        self.assertEqual(len(result["locations"]), 2)
        self.assertNotIn("ok 1 example", json.dumps(records))

    def test_termless_result_attaches_to_explicit_candidate_without_inventing_success(self):
        call = json.loads(json.dumps(CALL))
        call["message"]["content"][0]["arguments"]["command"] = "bats smoke.bats"
        result = json.loads(json.dumps(RESULT))
        result["message"]["content"][0]["text"] = "1..2\nok 1 example\n"
        records = {}
        index_stream(stream(header("first"), call, result), "first", records)
        [candidate] = [r for r in records.values() if r["kind"] == "shell_candidate"]
        [evidence] = candidate["results"].values()
        self.assertTrue(evidence["tap_markers"])
        self.assertFalse(evidence["mentions_bats"])
        self.assertNotIn("passed", evidence)

    def test_archive_member_and_unstructured_fragment_are_searched(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "transcript.md").write_text("<!-- entry:abcd -->\nDiscussed Bats.\n")
            (root / "opaque.zip").write_bytes(b"fixture")
            packed = stream(header("only-in-archive"), CALL, RESULT).getvalue()
            with tarfile.open(root / "backup.tar.gz", "w:gz") as archive:
                member = tarfile.TarInfo("session.bin")
                member.size = len(packed)
                archive.addfile(member, io.BytesIO(packed))
            report = scan([root], "not-this-session")
            self.assertEqual(report["counts"]["archive-members"], 1)
            self.assertEqual(report["structured_session_ids_with_matches"], 1)
            self.assertEqual(report["unsupported_archives"], [str(root / "opaque.zip")])
            self.assertIn("fragment", {o["kind"] for o in report["occurrences"]})

    def test_current_retrospective_is_not_evidence(self):
        records = {}
        status, _, _ = index_stream(stream(header("current"), CALL, RESULT), "current",
                                    records, excluded_session="current")
        self.assertEqual(status, "excluded-current")
        self.assertEqual(records, {})


if __name__ == "__main__":
    unittest.main()
