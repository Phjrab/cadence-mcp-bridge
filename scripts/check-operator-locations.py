"""Reject private workstation bindings in tracked public files. Never print matching text."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / "scripts" / "operator-location-exceptions.json"
# Catch a user directory both with a descendant and as a terminal component.
HOME = re.compile(rb"/" rb"home/(?:[a-z0-9_.~\x80-\xff-]+|[^/\s]+/)", re.IGNORECASE)
# Length and SHA-256 of the casefolded site-specific identifier. Avoid publishing
# it in the scanner or its fixtures. Include affixed variants in the check.
DENIED = {13: frozenset({"a9b39458c56ed786e89685cb8032fa53ca3dec66546448cbc98e611f304fd75a"})}
WORD = re.compile(rb"[a-z0-9_]+")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def locations(line: bytes, denied: dict[int, frozenset[str]]) -> str | None:
    canonical = line.replace(b"\\/", b"/").lower()
    if HOME.search(canonical):
        return "vm-user-home"
    for token in WORD.findall(canonical):
        for length, pins in denied.items():
            for i in range(len(token) - length + 1):
                if digest(token[i : i + length]) in pins:
                    return "operator-library"
    return None


def inspect(
    name: str,
    raw: bytes,
    records: dict[str, str],
    historical_lines: dict[str, list[str]],
    denied: dict[int, frozenset[str]] = DENIED,
) -> list[str]:
    data = raw.replace(b"\r\n", b"\n")
    if name in records:
        return [] if digest(data) == records[name] else ["protected-record-changed"]
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        data = data.decode("utf-16").encode()
    allowed = list(historical_lines.get(name, ()))
    issues = []
    for index, line in enumerate(data.splitlines(), 1):
        if allowed and (pin := digest(line)) in allowed:
            allowed.remove(pin)
            continue
        if problem := locations(line, denied):
            issues.append(f"line {index} {problem}")
    if allowed:
        issues.append("historical-line-changed")
    return issues


def main() -> int:
    policy = json.loads(POLICY.read_bytes())
    records, lines = policy["records"], policy["historical_lines"]
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    names = set(tracked.decode("utf-8").strip("\0").split("\0"))
    failed = False
    if (set(records) | set(lines)) - names:
        print("Missing a protected record in the location policy")
        failed = True
    for name in sorted(names):
        path = ROOT / name
        if locations(name.encode(), DENIED) or not name.isprintable():
            print("Unsafe public file name (redacted)")
            failed = True
            continue
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(ROOT):
            print(f"Unsafe or missing file {name}")
            failed = True
            continue
        for issue in inspect(name, path.read_bytes(), records, lines):
            print(f"{name} {issue}")
            failed = True
    if not failed:
        print(f"Operator location check passed for {len(names)} tracked files")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
