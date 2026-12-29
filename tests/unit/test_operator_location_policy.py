"""Coverage of the public-tree location check with invented site data."""

import hashlib
import json
import runpy
from pathlib import Path

import pytest

_api = runpy.run_path(
    str(Path(__file__).resolve().parents[2] / "scripts/check-operator-locations.py")
)
inspect = _api["inspect"]
digest = _api["digest"]
NAME = b"InventedLib"
DENIED = {len(NAME): frozenset({hashlib.sha256(NAME.lower()).hexdigest()})}
HOME = b"/" + b"home/" + b"fixture-user/"


@pytest.mark.parametrize(
    "raw",
    [
        HOME + b"project",
        HOME.rstrip(b"/"),
        HOME.replace(b"/", b"\\/"),
        b"library = " + NAME,
        b"prefix_" + NAME.swapcase() + b"Suffix",
        ("example " + NAME.decode()).encode("utf-16"),
    ],
)
def test_new_code_docs_and_new_records_are_scanned(raw):
    for name in ("src/new.py", "remote/helper", "docs/new.md", "docs/approvals/new.json"):
        errors = inspect(
            name, b"first line\n" + raw if not raw.startswith(b"\xff\xfe") else raw, {}, {}, DENIED
        )
        assert len(errors) == 1
        assert "line " in errors[0] and NAME.decode() not in errors[0]


def test_whole_file_exception_requires_named_record_and_exact_lf_bytes():
    path = "docs/archive/earlier.md"
    records = {path: digest(HOME + b"\n")}
    assert not inspect(path, HOME + b"\r\n", records, {}, DENIED)
    assert inspect(path, HOME + b"\n" + NAME, records, {}, DENIED)
    assert inspect(path + ".copy", HOME, records, {}, DENIED)


def test_append_only_history_has_no_wildcard_or_reuse():
    path = "past.md"
    frozen = {path: [digest(HOME)]}
    assert not inspect(path, HOME + b"\nnew safe text", {}, frozen, DENIED)
    assert inspect(path, HOME + b"\n" + HOME, {}, frozen, DENIED)
    assert inspect(path, NAME, {}, frozen, DENIED)
    assert inspect(path, b"replacement", {}, frozen, DENIED)
    assert not inspect("guard.py", b'root = "' + HOME[:6] + b'"', {}, {}, DENIED)
    assert not inspect("guide.md", b"<VM_WORK_ROOT>/<DESIGN_LIBRARY> /vm/work/LIB", {}, {}, DENIED)


def test_reviewed_archive_is_complete_and_bound_to_public_bytes():
    raw = _api["POLICY"].read_bytes()
    mapping = _api["REDACTIONS"].read_bytes()
    history = json.loads(raw)
    records, lines = _api["public_policy"](raw, mapping)
    assert records.keys() == history["records"].keys()
    assert lines.keys() == history["historical_lines"].keys()
    assert len(records) == 43
    assert sum(map(len, lines.values())) == 6
    assert set(records.values()).isdisjoint(history["records"].values())
    for name, pins in lines.items():
        assert set(pins).isdisjoint(history["historical_lines"][name])
    for name in records.keys() | lines.keys():
        data = (_api["ROOT"] / name).read_bytes().replace(b"\r\n", b"\n")
        assert not inspect(name, data, records, lines, public_copy=True)
        assert not inspect(name, data.replace(b"\n", b"\r\n"), records, lines, public_copy=True)
        if name in records:
            assert inspect(name, data + b" ", records, lines, public_copy=True) == [
                "protected-record-changed"
            ]
        else:
            row = next(line for line in data.splitlines() if digest(line) in lines[name])
            assert inspect(name, data.replace(row, row + b" ", 1), records, lines, public_copy=True)
            assert inspect(name, data + b"\n" + row, records, lines, public_copy=True)


def test_no_policy_or_public_digest_substitution():
    raw = _api["POLICY"].read_bytes()
    manifest = _api["REDACTIONS"].read_bytes()
    records, _ = _api["public_policy"](raw, manifest)
    name, public = next(iter(records.items()))
    original = json.loads(raw)["records"][name]
    for a, b in [
        (raw + b" ", manifest),
        (raw, manifest + b" "),
        (raw, manifest.replace(public.encode(), original.encode())),
        (raw.replace(original.encode(), public.encode()), manifest),
    ]:
        with pytest.raises(ValueError):
            _api["public_policy"](a, b)


def test_public_policy_never_accepts_original_or_skips_location_scan():
    path = "archive/example.md"
    example = b"public example\n"
    records = {path: digest(example)}
    assert not inspect(path, example, records, {}, DENIED, public_copy=True)
    assert inspect(path, HOME, records, {}, DENIED, public_copy=True) == [
        "protected-record-changed"
    ]
    # Even a matching digest cannot suppress a location violation in public mode.
    for raw in [HOME, NAME]:
        assert inspect(path, raw, {path: digest(raw)}, {}, DENIED, public_copy=True)
        assert inspect(path, raw, {}, {path: [digest(raw)]}, DENIED, public_copy=True)


def test_reviewed_lines_must_appear_exactly_once_in_order():
    path = "history.md"
    lines = {path: [digest(b"first"), digest(b"second")]}
    good = b"first\nother text\nsecond\n"
    assert not inspect(path, good + b"later entry", {}, lines, DENIED, public_copy=True)
    for data in [b"first\n", b"second\nfirst", good + b"first", good + HOME, good + NAME]:
        assert inspect(path, data, {}, lines, DENIED, public_copy=True)
    assert not inspect(path, good, {}, lines, DENIED, public_copy=True)


def test_an_original_line_cannot_be_reintroduced_elsewhere():
    retired = frozenset({digest(b"previous site record")})
    for name in ("history.md", "other.md"):
        assert inspect(
            name,
            b"public\nprevious site record\n",
            {},
            {"history.md": [digest(b"public")]},
            public_copy=True,
            retired_lines=retired,
        ) == ["line 2 historical-line-restored"]
