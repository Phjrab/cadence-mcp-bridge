"""Synthetic comparison logs with multiple parallel device groups."""

from __future__ import annotations

import pytest
from test_layout_assura_reports import _CSM, _MATCH, _TRANSCRIPT
from test_personal_reports import _records

from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.personal_reports import parse

_BLOCK = (
    b"** Parallel MOS combined: \n"
    b"   1st device: L = 3e-3 W = 7e-3 m = 2\n"
    b"   2nd device: L = 3e-3 W = 6e-3 m = 1\n"
    b"   Resulting: L = 3e-3 W = 1e-2 m = 2\n"
)
_SUCCESS = _TRANSCRIPT.replace(_MATCH, _BLOCK + b"\n" + _BLOCK + _MATCH)


def _read(
    log: bytes, summary: bytes = _CSM, detail: bytes = _MATCH, *, drawing: bool = True
) -> str:
    site, guest, oa = _records(log, summary, detail, lvs=True)
    if drawing:
        site["drawing"] = {"layers": {"DemoFoil": {}}, "vias": {}}
        site["geometry"] = {"scale": 10, "rule_pack": "2" * 64}
    return str(parse(site, guest, oa, "lvs", 1, drawing=drawing)["verdict"])


def test_valid_groups_need_all_three_agreeing_reports_in_a_drawing() -> None:
    assert _read(_SUCCESS) == "MATCH"
    assert _read(_TRANSCRIPT.replace(_MATCH, _BLOCK + _MATCH)) == "MATCH"
    with pytest.raises(LayoutRejected):
        _read(_SUCCESS, drawing=False)
    for summary, detail in (
        (_CSM.replace(b"matched", b"errors, *"), _MATCH),
        (_CSM.replace(b"matched", b"matched, pin errs *"), _MATCH),
        (_CSM.replace(b"layout", b"schematic"), _MATCH),
        (_CSM, b""),
        (_CSM, _MATCH + b"Extra device\n"),
    ):
        with pytest.raises(LayoutRejected):
            _read(_SUCCESS, summary, detail)


@pytest.mark.parametrize(
    "change",
    [
        _BLOCK.replace(b"1e-2", b"2e-2"),
        _BLOCK.replace(b"m = 2", b"m = 3", 1),
        _BLOCK.replace(b"3e-3", b"4e-3", 1),
        _BLOCK.replace(b"1e-2", b"0"),
        _BLOCK.replace(b"m = 1", b"m = 0"),
        _BLOCK.replace(b"7e-3", b"NaN"),
        _BLOCK.replace(b"2nd device", b"1st device"),
        _BLOCK.rsplit(b"Resulting:", 1)[0],
        _BLOCK + b"aborted\n",
        _BLOCK * 8,
        # The tiny second width must still contribute, even at extreme scales.
        _BLOCK.replace(b"7e-3", b"1e+50").replace(b"6e-3", b"1e-50").replace(b"1e-2", b"1e+50"),
    ],
)
def test_invalid_second_group_never_becomes_a_match(change: bytes) -> None:
    with pytest.raises(LayoutRejected):
        _read(_TRANSCRIPT.replace(_MATCH, _BLOCK + change + _MATCH))


def test_no_reduction_outside_the_comparison_or_after_abnormal_exit() -> None:
    for log in (
        _BLOCK + _TRANSCRIPT,
        _SUCCESS.replace(_MATCH, _MATCH + _BLOCK),
        _SUCCESS.replace(_MATCH, _MATCH * 2),
        _SUCCESS.replace(b"0 0", b"0 1"),
        _SUCCESS.replace(b"LVS terminated normally", b"LVS aborted"),
        _SUCCESS.replace(b"Assura LVS terminated normally.", b""),
    ):
        with pytest.raises(LayoutRejected):
            _read(log)
