"""Read-only inventory. Output paths and evidence IDs are local review data."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile

# Also catch BATS_TEST_FILENAME and .bats files. Do not match "acrobats".
TERM = rb"\bbats\b|\bbats_"
MATCH = re.compile(TERM, re.IGNORECASE)
TAP = re.compile(r"(?m)^\s*(?:not )?ok \d+\b|^\s*1\.\.\d+\b")
MARKER = re.compile(rb"<!--\s*entry:([^\s]+)\s*-->")
SHELL = {"bash", "powershell", "codemode", "exec", "exec_command", "shell"}


def digest(value):
    serial = json.dumps(value, sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(serial.encode()).hexdigest()


def index_stream(stream, source, occurrences, *, excluded_session=None):
    """Join recorded calls and results before deduplicating copied entries."""
    matched = False
    session = None
    marker = None
    calls = {}
    results = defaultdict(list)
    entries = []
    fragments = {}
    decode_errors = 0
    structured = False
    for number, line in enumerate(stream, 1):
        hit = MATCH.search(line) is not None
        if not line.lstrip().startswith(b"{"):
            if match := MARKER.search(line):
                marker = match[1].decode("ascii", errors="replace")
            if hit:
                matched = True
                fragments.setdefault(marker or number, number)
            continue
        try:
            entry = json.loads(line)
        except (ValueError, UnicodeError):
            if hit:
                matched = True
                decode_errors += 1
                fragments[number] = number
            continue
        if not isinstance(entry, dict):
            continue
        if entry.get("type") == "session":
            structured = True
            session = entry.get("id")
            if excluded_session and session == excluded_session:
                return "excluded-current", session, 0
        message = entry.get("message") or {}
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        content = message.get("content")
        blocks = content if isinstance(content, list) else []
        if entry.get("type") == "message":
            structured = True
        if role == "assistant":
            for block in blocks:
                if not isinstance(block, dict) or block.get("type") != "toolCall":
                    continue
                name = block.get("name", "").split(".")[-1]
                if name in SHELL and block.get("id"):
                    args = json.dumps(block.get("arguments", {}), ensure_ascii=True).encode()
                    calls[block["id"]] = (number, entry, name, bool(MATCH.search(args)))
        if role == "toolResult" and message.get("toolCallId"):
            # Retain only linkage and observable output shape; never copy stdout.
            text = "\n".join(b.get("text", "") for b in blocks
                             if isinstance(b, dict) and isinstance(b.get("text"), str))
            evidence = {
                "mentions_bats": hit,
                "tap_markers": bool(TAP.search(text)),
                "tool_error_flag": message.get("isError"),
                "entry": entry.get("id"),
            }
            results[message["toolCallId"]].append((number, evidence))
        if hit:
            matched = True
            entries.append((number, entry.get("id"), entry.get("timestamp"), role, message or entry))

    def record(key, number, **facts):
        location = {"source": source, "line": number, "session": session}
        item = occurrences.setdefault(key, {**facts, "locations": []})
        item["locations"].append(location)
        return item

    for number, entry_id, timestamp, role, body in entries:
        key = digest(["entry", entry_id, timestamp, body])
        record(key, number, kind="mention", entry=entry_id, role=role)

    for call_id, (number, entry, tool, arguments_mention_bats) in calls.items():
        linked = results.get(call_id, [])
        if not arguments_mention_bats and not any(row["mentions_bats"] for _, row in linked):
            continue
        key = digest(["call", call_id, entry.get("id"), entry.get("timestamp")])
        call = record(key, number, kind="shell_candidate", entry=entry.get("id"), tool=tool,
                      arguments_mention_bats=arguments_mention_bats)
        observed = call.setdefault("results", {})
        for result_line, evidence in linked:
            result = observed.setdefault(digest(evidence), {**evidence, "locations": []})
            result["locations"].append({"source": source, "line": result_line, "session": session})

    for mark, number in fragments.items():
        # Markdown lacking an entry marker and all malformed fragments remain
        # distinct, so a weak match cannot silently merge two real events.
        key = digest(["fragment", source, number])
        record(key, number, kind="fragment", entry=mark if isinstance(mark, str) else None)
    if matched:
        return ("structured-match" if structured else "unstructured-match"), session, decode_errors
    return "no-match", session, decode_errors


def rg(roots, *args):
    process = subprocess.run(
        ["rg", "--hidden", "--no-ignore", *args, "--", *map(str, roots)],
        capture_output=True, check=False,
    )
    if process.returncode not in (0, 1) or process.stderr:
        raise RuntimeError(process.stderr.decode(errors="replace").strip() or f"rg exited {process.returncode}")
    return {Path(os.fsdecode(item)) for item in process.stdout.split(b"\0") if item}


def scan(roots, excluded_session):
    roots = [root.resolve(strict=True) for root in roots]
    if any(not root.is_dir() for root in roots):
        raise ValueError("Pass explicitly scoped Pi history directories")
    files = rg(roots, "--files", "-0")
    # -a is required for recovery fragments and uncompressed archives.
    matches = rg(roots, "--text", "-i", "-l", "-0", "-e", TERM.decode("ascii"))
    if missing := matches - files:
        raise RuntimeError(f"History changed during discovery ({len(missing)} new paths); run again")
    archives = {file for file in files if file.name.endswith((".tar", ".tgz", ".tar.gz", ".tar.bz2", ".tar.xz"))}
    unsupported = sorted(str(file) for file in files - archives
                         if file.suffix.lower() in {".zip", ".7z", ".zst", ".gz", ".xz", ".bz2"})
    occurrences = {}
    sources = []
    counts = Counter()
    session_ids = set()

    def inspect(stream, name):
        status, session, decode_errors = index_stream(stream, name, occurrences,
                                                      excluded_session=excluded_session)
        counts[status] += 1
        if status != "no-match":
            sources.append({"source": name, "status": status, "session": session,
                            "matched_unparseable_json_lines": decode_errors})
        if status == "structured-match" and session:
            session_ids.add(session)

    for path in sorted(matches - archives):
        with path.open("rb") as stream:
            inspect(stream, str(path))
    for archive in sorted(archives):
        with tarfile.open(archive, "r|*") as bundle:
            for member in bundle:
                if not member.isfile():
                    continue
                counts["archive-members"] += 1
                if member.name.lower().endswith((".tar", ".zip", ".gz", ".7z", ".zst", ".xz", ".bz2")):
                    unsupported.append(f"{archive}::{member.name}")
                with bundle.extractfile(member) as stream:
                    inspect(stream, f"{archive}::{member.name}")

    return {
        "scope": [str(root) for root in roots],
        "files_enumerated": len(files),
        "standalone_keyword_candidates": len(matches - archives),
        "counts": dict(counts),
        "structured_session_ids_with_matches": len(session_ids),
        "unsupported_archives": unsupported,
        "sources": sources,
        "occurrences": [{"fingerprint": key, **value} for key, value in occurrences.items()],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exclude-session", default=os.environ.get("PI_SESSION_ID"))
    parser.add_argument("roots", nargs="+", type=Path)
    args = parser.parse_args()
    print(json.dumps(scan(args.roots, args.exclude_session)))


if __name__ == "__main__":
    main()
