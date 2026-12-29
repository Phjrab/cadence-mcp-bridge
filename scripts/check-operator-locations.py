"""Reject private workstation bindings in tracked public files. Never print matching text."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / "scripts" / "operator-location-exceptions.json"
REDACTIONS = ROOT / "docs" / "releases" / "2.3.0" / "ARCHIVE_REDACTIONS.md"
POLICY_SHA256 = "9346b63372f6f5180d2128235cef0df278afbe81fa92d98080be66ba1f07c1e7"
REDACTIONS_SHA256 = "12343b3f817fd38f58b444dfc6e6396fe14096422317c134016159d9d8b363d4"
ROW = re.compile(
    r"^\| (file|line) \| \x60([^\x60|\r\n]+)\x60 \| "
    r"\x60([0-9a-f]{64})\x60 \| \x60([0-9a-f]{64})\x60 \|$",
    re.MULTILINE,
)
# Catch a user directory both with a descendant and as a terminal component.
HOME = re.compile(rb"/" rb"home/(?:[a-z0-9_.~\x80-\xff-]+|[^/\s]+/)", re.IGNORECASE)
# Length and SHA-256 of the casefolded site-specific identifier. Avoid publishing
# it in the scanner or its fixtures. Include affixed variants in the check.
DENIED = {13: frozenset({"a9b39458c56ed786e89685cb8032fa53ca3dec66546448cbc98e611f304fd75a"})}
WORD = re.compile(rb"[a-z0-9_]+")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def public_policy(original: bytes, manifest: bytes) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Pair historical identities with reviewed LF bytes, without reading any originals."""
    original = original.replace(b"\r\n", b"\n")
    manifest = manifest.replace(b"\r\n", b"\n")
    if digest(original) != POLICY_SHA256 or digest(manifest) != REDACTIONS_SHA256:
        raise ValueError("changed operator location policy")
    policy = json.loads(original)
    expected = [("file", name, pin) for name, pin in sorted(policy["records"].items())]
    expected.extend(
        ("line", name, pin)
        for name, pins in sorted(policy["historical_lines"].items())
        for pin in pins
    )
    rows = ROW.findall(manifest.decode("utf-8"))
    if [row[:3] for row in rows] != expected or any(old == new for _, _, old, new in rows):
        raise ValueError("incomplete archive mapping")
    records: dict[str, str] = {}
    lines: dict[str, list[str]] = {}
    for kind, name, _, pin in rows:
        if kind == "file":
            records[name] = pin
        else:
            lines.setdefault(name, []).append(pin)
    return records, lines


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
    *,
    public_copy: bool = False,
    retired_lines: frozenset[str] = frozenset(),
) -> list[str]:
    data = raw.replace(b"\r\n", b"\n")
    if name in records:
        if digest(data) != records[name]:
            return ["protected-record-changed"]
        if not public_copy:
            return []
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        data = data.decode("utf-16").encode()
    protected = historical_lines.get(name, [])
    allowed = list(protected)
    issues = []
    for index, line in enumerate(data.splitlines(), 1):
        pin = digest(line) if protected or retired_lines else ""
        if pin in retired_lines:
            issues.append(f"line {index} historical-line-restored")
        if pin in protected:
            if public_copy:
                # Keep scanning even the reviewed lines. Reject repeats and reorderings.
                if not allowed or allowed[0] != pin:
                    issues.append("historical-line-changed")
                else:
                    allowed.pop(0)
            elif pin in allowed:
                allowed.remove(pin)
                continue
        if problem := locations(line, denied):
            issues.append(f"line {index} {problem}")
    if allowed:
        issues.append("historical-line-changed")
    return issues


def main() -> int:
    for source in (POLICY, REDACTIONS):
        if source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to(ROOT):
            print("Unsafe or missing operator location policy")
            return 1
    try:
        original = POLICY.read_bytes()
        records, lines = public_policy(original, REDACTIONS.read_bytes())
        retired = frozenset(
            pin for group in json.loads(original)["historical_lines"].values() for pin in group
        )
    except (ValueError, OSError):
        print("Invalid operator location policy or archive mapping")
        return 1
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
        for issue in inspect(
            name, path.read_bytes(), records, lines, public_copy=True, retired_lines=retired
        ):
            print(f"{name} {issue}")
            failed = True
    if not failed:
        print(f"Operator location check passed for {len(names)} tracked files")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
