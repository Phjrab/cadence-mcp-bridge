"""Coverage of the public-tree location check with invented site data."""

import hashlib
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
    assert not inspect("guard.py", b'root = "/' b'home/"', {}, {}, DENIED)
    assert not inspect("guide.md", b"<VM_WORK_ROOT>/<DESIGN_LIBRARY> /vm/work/LIB", {}, {}, DENIED)
