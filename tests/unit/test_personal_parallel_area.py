"""Synthetic four-line capacitor reductions in registered drawing reports."""

from __future__ import annotations

import pytest
from test_layout_assura_reports import _CSM, _MATCH, _TRANSCRIPT
from test_personal_parallel_match import _BLOCK
from test_personal_reports import _records

from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.personal_reports import parse

_AREA = (
    b"** Parallel DemoCap combined\n"
    b"1st device: AREA = 1.250e-08\n"
    b"2nd device: AREA = 2.750e-08\n"
    b"Resulting: AREA = 4.000e-08 m = 1\n"
)


def _log(rows: bytes) -> bytes:
    return _TRANSCRIPT.replace(_MATCH, rows + _MATCH)


def _read(
    log: bytes,
    *,
    model: str | None = "DemoCap",
    count: int = 2,
    extra: tuple[str, ...] = (),
    variant: str = "DemoUnit",
    drawing: bool = True,
    summary: bytes = _CSM,
    detail: bytes = _MATCH,
) -> str:
    site, guest, oa = _records(log, summary, detail, lvs=True)
    if model is not None:
        site["reports"]["parallel_area_model"] = model
    if drawing:
        members = [f"U{i}" for i in range(count)]
        site["drawing"] = {
            "layers": {"DemoFoil": {}},
            "vias": {},
            "instances": {m: {"variant": "DemoUnit"} for m in members},
            "arrays": {"Group": {"groups": {"Bank": {"members": members}}}},
        }
        if extra:
            site["drawing"]["instances"].update({m: {"variant": variant} for m in extra})
            site["drawing"]["arrays"]["Second"] = {"groups": {"Other": {"members": list(extra)}}}
        site["geometry"] = {"scale": 10, "rule_pack": "2" * 64}
    return str(parse(site, guest, oa, "lvs", 1, drawing=drawing)["verdict"])


def test_area_reductions_have_a_separate_count_and_preserve_the_mos_limit() -> None:
    assert _read(_log(_AREA * 2)) == "MATCH"
    assert _read(_log(_AREA + _BLOCK * 8)) == "MATCH"
    assert _read(_log(_BLOCK * 8), model=None) == "MATCH"
    assert _read(_log(_AREA * 4), extra=("V1", "V2")) == "MATCH"
    assert _read(_log(_AREA), count=256, extra=("V1", "V2")) == "MATCH"
    with pytest.raises(LayoutRejected):
        _read(_log(_AREA * 5), extra=("V1", "V2"))
    with pytest.raises(LayoutRejected):
        _read(_log(_AREA), count=256, extra=("V1", "V2", "V3"))
    with pytest.raises(LayoutRejected):
        _read(_log(_AREA), extra=("V1", "V2"), variant="OtherUnit")
    assert _read(_log(_BLOCK + _AREA + _BLOCK)) == "MATCH"
    assert _read(_log(_AREA * 20), count=11) == "MATCH"
    assert _read(_TRANSCRIPT) == "MATCH"
    assert _read(_log(_AREA * 6), extra=("V1", "V2", "V3")) == "MATCH"
    with pytest.raises(LayoutRejected):
        _read(_log(_AREA * 7), extra=("V1", "V2", "V3"))
    with pytest.raises(LayoutRejected):
        _read(_log(_AREA), extra=("V1", "U0"))
    for log in (_log(_AREA * 3), _log(_AREA + _BLOCK * 9)):
        with pytest.raises(LayoutRejected):
            _read(log)


@pytest.mark.parametrize(
    "bad",
    [
        _AREA.replace(b"DemoCap", b"Other"),
        _AREA.replace(b"4.000", b"4.001"),
        _AREA.replace(b"1.250", b"0").replace(b"4.000", b"2.750"),
        _AREA.replace(b"1.250e-08", b"1e-50")
        .replace(b"2.750e-08", b"1e+50")
        .replace(b"4.000e-08", b"1e+50"),
        _AREA.replace(b"1.250e-08", b"nan"),
        _AREA.replace(b"1.250e-08", b"1.250e-008"),
        _AREA.replace(b"1.250e-08", b"1.250e-08u"),
        _AREA.replace(b"m = 1", b"m = 2"),
        _AREA.replace(b"2nd device", b"1st device"),
        _AREA.rsplit(b"Resulting:", 1)[0],
        _AREA + b"extra record\n",
    ],
)
def test_invalid_second_reduction_is_rejected(bad: bytes) -> None:
    with pytest.raises(LayoutRejected):
        _read(_log(_AREA + bad))


def test_area_reductions_are_bound_to_site_and_normal_top_cell_comparison() -> None:
    valid = _log(_AREA)
    for alias in ("MOS", "mos", "MoS"):
        with pytest.raises(LayoutRejected):
            _read(valid.replace(b"DemoCap", alias.encode()), model=alias)
    for model in (None, "Other", "Demo.*", "MOS"):
        with pytest.raises(LayoutRejected):
            _read(valid, model=model)
    for bad in (
        _AREA + valid,
        b"** Parallel  \n" + valid,
        valid.replace(_MATCH, _MATCH + b"** Parallel\n"),
        b"2nd device\n" + valid,
        valid.replace(_MATCH, _MATCH + _AREA),
        valid.replace(b"0 0", b"1 1"),
        valid.replace(b"LVS terminated normally", b"LVS aborted"),
        valid.replace(_MATCH, _MATCH + b"** Parallel DemoCap combined\n"),
    ):
        with pytest.raises(LayoutRejected):
            _read(bad)
    with pytest.raises(LayoutRejected):
        _read(valid, drawing=False)
    with pytest.raises(LayoutRejected):
        _read(valid, count=1)
    with pytest.raises(LayoutRejected):
        _read(valid, detail=_MATCH + b"extra\n")
    with pytest.raises(LayoutRejected):
        _read(valid, summary=_CSM.replace(b"matched", b"errors, *"))
