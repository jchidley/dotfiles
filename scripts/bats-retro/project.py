"""Project private inventory records into an allowlisted vocabulary for Jev.

The inventory and packet metadata are local. Only constant sentences selected
by this module (and reviewed narrative cases, if supplied) enter observations.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import tarfile

TOKEN = r"(?:bats(?:-core)?(?:\.exe|\.cmd|\.bat)?)"
# This is a textual command shape, not a shell evaluator. In particular, a
# command in a conditional, example or nested script may not have executed.
INVOKE = re.compile(
    rf"""(?im)(?:^|[;&|("']|\b(?:then|do|command|exec|npx)\s+)[ \t]*
         (?:env\s+)?(?:[A-Z_][A-Z0-9_]*=[^\s]+\s+)*
         (?:["']?[^\s;"'|&]*[/\\])?{TOKEN}["']?(?=\s|$)""", re.VERBOSE,
)
NOT_TEST = re.compile(r"^\s*(?:--(?:version|help)|-[vVh])(?:\s|$)")
DISCOVERY_FLAG = re.compile(r"^\s*(?:--(?:count|list-tests|filter(?:-tags)?)|-c|-f)(?=\s|=|$)")
TEST_PATH = re.compile(r"\.bats\b|\bbats\s+(?:tests?|spec)(?:[/\\\s]|$)", re.I)
TERM = re.compile(r"\bbats\b|\bbats_", re.I)
LOOKUP = re.compile(r"\b(?:command\s+-v|which|where(?:\.exe)?|type\s+-[ap]|Get-Command)\s+bats\b", re.I)
READ_ONLY = re.compile(
    r"(?im)^\s*(?:rg|grep|git\s+(?:log|diff|show|grep|status)|ls|find|"
    r"wc|head|tail|cat|readlink|stat|command\s+-v|which|where|Get-Command)\b"
)
PLAN = re.compile(r"(?m)^\s*1\.\.(\d+)\s*(?:#.*)?$")
TAP = re.compile(r"(?m)^\s*(not ok|ok)\s+(\d+)\b([^\r\n]*)")
PASS_REPORT = re.compile(r"\bbats\b.{0,45}\bpass(?:ed|es)?\b|\bpass(?:ed|es)?\b.{0,45}\bbats\b", re.I)
NO_START = re.compile(
    rf"{TOKEN}[^\n]{{0,40}}(?:command not found|not installed|unavailable|not recognized)|"
    rf"(?:command not found|no such file or directory)\s*:\s*{TOKEN}", re.I,
)
FORK = re.compile(r"fork[^\n]{0,100}(?:Resource temporarily unavailable|errno 11|forked process .* died)|"
                  r"(?:cannot|failed to) fork", re.I)
TIMEOUT = re.compile(r"(?:command|process|tool) timed out|exit(?:ed| code)?[: ]+124\b", re.I)
ABORT = re.compile(r"(?:command|tool|process) (?:aborted|cancelled|canceled)", re.I)
WRAPPED_RESULT = re.compile(r"(?m)^\s*(?:exit code|exit status)\s*:\s*([-\d]+)\s*$", re.I)
SUMMARY = re.compile(r"(?im)^\s*\d+ tests?, \d+ failures?(?:, \d+ skips?)?\s*$")
ACCESS = re.compile(r"(?im)^\s*#.*(?:permission denied|bad interpreter|cannot execute)|"
                    r"(?im:^\s*#.*failed with status 126\b)")
REPORTED_TROUBLE = re.compile(
    r"(?i)\bbats\b.{0,55}\b(?:slow|flaky|timeout|timed out|hang(?:s|ing)?|fail(?:s|ed|ure)?|fork)\b"
    r"|\b(?:slow|flaky|timeout|timed out|hang(?:s|ing)?|fail(?:s|ed|ure)?|fork)\b.{0,55}\bbats\b"
)
TALLY = {
    "direct": "The recorded shell arguments contain a Bats invocation naming a test file or suite.",
    "runner": "The arguments include a possible Bats executable invocation, but the test target is not explicit.",
    "lookup": "The command checks whether Bats is available. Availability checking does not run a test.",
    "utility": "The Bats invocation asks for version or help rather than executing tests.",
    "filter": "The arguments select or discover tests with a Bats filter or count option; the filter alone does not prove tests started.",
    "read": "The same shell arguments also include a search or file-inspection command.",
    "no_direct": "No direct Bats test command was identified in these arguments. A wrapper might invoke Bats indirectly.",
    "unpaired": "No matching tool result is present in the records.",
    "bats_output": "The paired result names Bats.",
    "tap_prefix": "The paired result contains numbered TAP test lines, but no complete unambiguous TAP plan was established.",
    "tap_complete": "The paired result has one positive TAP plan and exactly the planned numbered lines in order.",
    "tap_pass": "The complete TAP plan contains only successful test lines.",
    "tap_skip": "At least one TAP case is explicitly skipped or marked TODO.",
    "tap_failure": "A numbered TAP test line in the paired result is marked not ok.",
    "test_summary": "The paired result contains a test and failure count summary.",
    "missing": "The result reports that a Bats executable could not be found or was unavailable.",
    "fork": "The result reports a child-process fork failure or temporary unavailability of fork resources.",
    "access": "A test diagnostic reports permission denied, a target that cannot execute, a bad interpreter, or shell status 126 while invoking a target.",
    "deadline": "The result reports an execution deadline or timeout.",
    "cancelled": "The result reports that a command or tool execution was cancelled.",
    "nonzero": "The recorded shell wrapper reports a nonzero status; this may be the status of a wrapper or pipeline, not Bats itself.",
    "zero": "The recorded shell wrapper reports status zero; this may be the status of a wrapper or pipeline, not Bats itself.",
    "no_stdout": "There is a paired tool result, but it supplies no recognized test outcome or runner symptom.",
    "mention": "The record mentions Bats without an independently linked invocation in this record.",
    "claimed_pass": "A message or exported text describes Bats passing. This is a report, not independently linked runner output.",
    "claimed_trouble": "A message or exported text associates Bats with possible trouble. It may describe a past incident, quote another record, or speculate rather than report a new run.",
    "fragment": "This is an exported or unstructured fragment; its link to a particular invocation or original session could not be established from the fragment alone.",
    "metadata": "The lexical match is outside a linked shell command or runner result. It may be prose, source text, or metadata.",
}
RELIABILITY = ("direct", "runner", "lookup", "utility", "filter", "read", "no_direct", "unpaired",
               "bats_output", "tap_prefix", "tap_complete", "tap_pass", "tap_skip", "tap_failure",
               "test_summary", "missing", "fork", "access", "deadline", "cancelled", "nonzero", "zero",
               "no_stdout", "mention", "claimed_pass", "claimed_trouble", "fragment", "metadata")


def content_text(message):
    content = message.get("content")
    if isinstance(content, str):
        return content
    return "\n".join(block["text"] for block in content or []
                     if isinstance(block, dict) and isinstance(block.get("text"), str))


def command_flags(entry):
    flags = set()
    for block in (entry.get("message") or {}).get("content") or []:
        if not isinstance(block, dict) or block.get("type") != "toolCall":
            continue
        args = block.get("arguments")
        if not isinstance(args, dict):
            continue
        command = "\n".join(args[key] for key in ("command", "code") if isinstance(args.get(key), str))
        command = re.sub(r"\\\r?\n", " ", command)
        command = re.sub(r"(?m)^\s*#.*$", "", command)
        if READ_ONLY.search(command):
            flags.add("read")
        if LOOKUP.search(command):
            flags.add("lookup")
        for match in INVOKE.finditer(command):
            tail = command[match.end():].split("\n", 1)[0]
            tail = re.split(r"[;&|]", tail, maxsplit=1)[0]
            if NOT_TEST.search(tail):
                flags.add("utility")
                continue
            if DISCOVERY_FLAG.search(tail):
                flags.add("filter")
            if TEST_PATH.search(tail):
                flags.add("direct")
            else:
                flags.add("runner")
    if not flags & {"direct", "runner", "utility"}:
        flags.add("no_direct")
    return flags


def result_flags(text, *, relevant=False):
    flags = set()
    if TERM.search(text):
        flags.add("bats_output")
    plans = PLAN.findall(text)
    events = TAP.findall(text)
    if events:
        if len(plans) == 1 and int(plans[0]) > 0 and len(events) == int(plans[0]) and all(
            int(n) == i for i, (_, n, _) in enumerate(events, 1)
        ):
            flags.add("tap_complete")
            if all(status == "ok" for status, _, _ in events):
                flags.add("tap_pass")
        else:
            flags.add("tap_prefix")
        if any(status == "not ok" for status, _, _ in events):
            flags.add("tap_failure")
        if any(re.search(r"#\s*(?:skip|todo)\b", tail, re.I) for _, _, tail in events):
            flags.add("tap_skip")
    for name, pattern in (("test_summary", SUMMARY), ("missing", NO_START),
                          ("fork", FORK), ("access", ACCESS), ("deadline", TIMEOUT), ("cancelled", ABORT)):
        if pattern.search(text):
            flags.add(name)
    exits = WRAPPED_RESULT.findall(text)
    if len(exits) == 1:
        flags.add("zero" if int(exits[0]) == 0 else "nonzero")
    return flags or ({"no_stdout"} if relevant else set())


def message_flags(text):
    flags = {"mention"}
    if any(PASS_REPORT.search(line) and "did not run" not in line.lower() for line in text.splitlines()):
        flags.add("claimed_pass")
    if REPORTED_TROUBLE.search(text):
        flags.add("claimed_trouble")
    return flags


def locate_lines(requests):
    """Read each needed file or archive member once; keep needed lines local."""
    mapped = {}
    archives = defaultdict(dict)

    def read(stream, source, needed):
        todo = set(needed)
        for number, line in enumerate(stream, 1):
            if number in todo:
                mapped[source, number] = line
                todo.remove(number)
                if not todo:
                    return
        if todo:
            raise ValueError(f"Evidence source changed: {source}, missing {len(todo)} line(s)")

    for source, needed in requests.items():
        path, sep, member = source.partition("::")
        if sep:
            archives[path][member] = needed
        else:
            with Path(path).open("rb") as stream:
                read(stream, source, needed)
    for archive, members in archives.items():
        found = set()
        with tarfile.open(archive, "r|*") as bundle:
            for member in bundle:
                if member.isfile() and member.name in members:
                    with bundle.extractfile(member) as stream:
                        read(stream, f"{archive}::{member.name}", members[member.name])
                    found.add(member.name)
        if missing := members.keys() - found:
            raise ValueError(f"Evidence archive changed: {archive}, missing {len(missing)} member(s)")
    return mapped


def location(locations):
    return min(locations, key=lambda loc: ("::" in loc["source"], loc["source"], loc["line"]))


def prepare_packet(inventory, narrative):
    if inventory["unsupported_archives"]:
        raise ValueError("Inventory includes unopened archive formats; reconcile them before classifying")
    occurrences = inventory["occurrences"]
    wanted = defaultdict(set)

    def want(loc):
        wanted[loc["source"]].add(loc["line"])

    for item in occurrences:
        want(location(item["locations"]))
        for result in item.get("results", {}).values():
            want(location(result["locations"]))
    private_lines = locate_lines(wanted)

    def read(loc):
        return private_lines[loc["source"], loc["line"]]

    by_flags = defaultdict(list)
    linked_results = {
        (loc["source"], loc["line"])
        for item in occurrences
        for result in item.get("results", {}).values()
        for loc in result["locations"]
    }
    call_lines = {
        (loc["source"], loc["line"])
        for item in occurrences if item["kind"] == "shell_candidate"
        for loc in item["locations"]
    }

    def put(flags, item, result_location=None):
        key = tuple(f for f in RELIABILITY if f in flags)
        by_flags[key].append({
            "fingerprint": item["fingerprint"], "kind": item["kind"], "locations": item["locations"],
            **({"result": result_location} if result_location else {}),
        })

    for item in occurrences:
        loc = location(item["locations"])
        line = read(loc)
        if item["kind"] == "shell_candidate":
            flags = command_flags(json.loads(line))
            results = item.get("results", {})
            if not results:
                put(flags | {"unpaired"}, item)
            for item_result in results.values():
                result_loc = location(item_result["locations"])
                result = json.loads(read(result_loc)).get("message") or {}
                text = content_text(result)
                # Search output and wrapper output are not raw test output.
                # Always retain the facts but leave their relevance for judgment.
                put(flags | result_flags(text, relevant=True), item, result_loc)
        elif all((point["source"], point["line"]) in linked_results | call_lines
                 for point in item["locations"]):
            # The structured evidence travels with the paired command. Don't
            # turn a duplicate result mention into a second independent event.
            continue
        elif item["kind"] == "fragment":
            text = line.decode("utf-8", errors="replace")
            put(message_flags(text) | {"fragment"}, item)
        else:
            event = json.loads(line)
            message = event.get("message") or {}
            text = content_text(message)
            if item.get("role") in {"assistant", "user"} and TERM.search(text):
                put(message_flags(text), item)
            elif item.get("role") == "toolResult":
                put({"mention", "unpaired"} | result_flags(text), item)
            else:
                put({"mention", "metadata"}, item)

    cases = []
    for key, refs in sorted(by_flags.items()):
        fingerprint = hashlib.sha256(" ".join(key).encode()).hexdigest()[:16]
        cases.append({
            "id": f"evidence-{fingerprint}",
            "source": "See evidence map",
            "observations": [TALLY[flag] for flag in key],
            "evidence": refs,
        })
    return {"inventory_scope": inventory["scope"], "profile_count": len(cases),
            "profiles": cases, "narrative": narrative,
            "profile_memberships": sum(len(c["evidence"]) for c in cases),
            "structured_session_ids_with_matches": inventory["structured_session_ids_with_matches"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("--narrative", type=Path)
    args = parser.parse_args()
    packet = prepare_packet(json.loads(args.inventory.read_text()),
                            json.loads(args.narrative.read_text()) if args.narrative else [])
    print(json.dumps(packet))


if __name__ == "__main__":
    main()
