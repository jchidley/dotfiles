import io
import json
from pathlib import Path
import tempfile
import unittest

from inventory import index_stream
from project import prepare_packet, result_flags


class Projection(unittest.TestCase):
    def test_projection_covers_paired_record_without_disclosing_transcript_text(self):
        secret = "private-project-fixture-name"
        entries = [
            {"type": "session", "id": secret},
            {"type": "message", "id": "a", "message": {"role": "assistant", "content": [{
                "type": "toolCall", "id": "t", "name": "bash",
                "arguments": {"command": f"bats /local/{secret}.bats"},
            }]}},
            {"type": "message", "id": "b", "message": {
                "role": "toolResult", "toolCallId": "t",
                "content": [{"type": "text", "text": f"1..2\nok 1 {secret}\nnot ok 2 {secret}\n"}]},
            },
        ]
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / f"{secret}.jsonl"
            raw = b"\n".join(json.dumps(e).encode() for e in entries)
            file.write_bytes(raw)
            by_id = {}
            index_stream(io.BytesIO(raw), str(file), by_id)
            inventory = {"unsupported_archives": [], "scope": [directory],
                         "occurrences": [{"fingerprint": k, **v} for k, v in by_id.items()],
                         "structured_session_ids_with_matches": 1}
            packet = prepare_packet(inventory, [])
        [profile] = packet["profiles"]
        self.assertEqual(len(profile["evidence"]), 1)
        self.assertNotIn(secret, json.dumps(profile["observations"]))
        self.assertIn(secret, json.dumps(profile["evidence"]))
        self.assertTrue(any("not ok" in line for line in profile["observations"]))

    def test_partial_tap_and_abort_never_become_complete_pass(self):
        flags = result_flags("1..3\nok 1 a\nok 2 b\nCommand aborted\n")
        self.assertEqual(flags, {"tap_prefix", "cancelled"})
        self.assertNotIn("tap_pass", result_flags("1..2\nok 1 a\nnot ok 2 b\n"))

    def test_inventory_with_unopened_archive_is_not_a_full_packet(self):
        with self.assertRaisesRegex(ValueError, "unopened archive"):
            prepare_packet({"unsupported_archives": ["history.zip"]}, [])


if __name__ == "__main__":
    unittest.main()
