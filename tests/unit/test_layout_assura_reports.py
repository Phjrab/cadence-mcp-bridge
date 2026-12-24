"""Generated toy transcripts and geometry only. No external files from a tool run."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Literal

import pytest
from pydantic import ValidationError

from cadence_mcp_bridge.layout_assura import AssuraExport, Extent, _associate
from cadence_mcp_bridge.layout_assura_reports import (
    AssuraR0Terminal,
    AssuraReportContext,
    AssuraRuleLayer,
    parse_assura_reports,
)
from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.layout_verification import LayoutReportContext

_EXAMPLES = Path(__file__).resolve().parents[2] / "docs" / "examples" / "layout" / "reports"
_SUM = b"""Assura Summary Report
Time Summary - Database
Time Summary - Rules
cpu: 5 elapsed: 9 virtual: 3M task sum: 37
cpu: 1 elapsed: 4 virtual: 2M task sum: 6
Run Summary
Total cells checked = 7
Total rules checked = 2
Run time = 8 seconds
End of Summary Report
**********
"""
_DB = b"""Library Name : DemoCanvas
Cell Name : PlaceholderTop
View Name : layout
Finished running rules.
***** aveng terminated normally *****
Creating Error Database 'Toy'...
Rule Message FlatCount RealCount
---------------
( 1) TOY.EDGE: fictional clearance 0 0
( 2) TOY.CAP: fictional check 0 0
---------------
Total errors: 0 0
---------------
Finished creating Error Database ...
***** Assura terminated normally *****
"""
_ERR = b"""=====================
Rule No. 1 : TOY.EDGE: fictional clearance
Real Error Count : 1; Flat Error Count : 1
=====================
Cell Name : PlaceholderTop layout DemoCanvas
Cell Errors Real Errors Cell Placements Environments
1 1 1 1
-------------------------
Example placement metadata
1 1 -2.70 0.5 4.1 8
Shape Environments Status & Error Marker
1 X1 Y1 X2 Y2
1 X -2.7 0.5 4.1 8
"""
_REF = b"PlaceholderReference schematic DemoDiagram"
_LAYOUT = b"PlaceholderTop layout DemoCanvas"
_MATCH = b"Schematic and Layout Match\n"
_CSM = (
    b"Schematic    | Layout | Status\n------------\n"
    + _REF
    + b" | "
    + _LAYOUT
    + b" | matched\n\n"
    + _MATCH
)
_TRANSCRIPT = (
    b"***** aveng terminated normally *****\nTotal errors: 0 0\n"
    b"***** avnx terminated normally *****\nTop cell "
    + _REF
    + b" vs "
    + _LAYOUT
    + b"\n"
    + _MATCH
    + b"Assura LVS terminated normally.\n***** Assura terminated normally *****\n"
)
_PIN_CSM = (
    _CSM.split(b"matched\n")[0] + b"matched, pin errs  *\n\n"
    b"Mismatch between Schematic and Layout\n1 cell matched with pin errors\n"
)
_PIN_OUTPUT = _TRANSCRIPT.replace(
    _MATCH, b"Compare errors, please see toy.csm and toy.cls files.\n"
)
_PIN_CLS = (
    b"***** "
    + _REF
    + b" <vs> "
    + _LAYOUT
    + b"""
Reduce Statistics
==== Original Reduced
Cell/Device schematic layout schematic layout
(example) DEMO 9 9 3 3
Match Statistics
==== Total Unmatched
Cell/Device schematic layout schematic layout
(example) DEMO 3 3 0 0
--- --- --- ---
Total 3 3 0 0
Match Statistics for Nets 7 7 0 0
====[PlaceholderReference]
==== Unbound Pin ====
========
S DemoSense
====[PlaceholderReference]
==== Summary of Errors ====
========
Schematic Layout Error Type
--- --- ---
1 - Unbound Pin
"""
)
_VIOLATION = _DB.replace(b"clearance 0 0", b"clearance 1 1").replace(b"errors: 0 0", b"errors: 1 1")


def _context(
    kind: Literal["drc", "lvs"], output: bytes, totals: bytes, detail: bytes
) -> AssuraReportContext:
    sample = _EXAMPLES / f"synthetic-assura-{kind}.json"
    scope = LayoutReportContext.model_validate_json(sample.read_bytes())
    return AssuraReportContext(
        profile=scope.profile,
        request=scope.request,
        layout_library="DemoCanvas",
        schematic_library="DemoDiagram" if kind == "lvs" else None,
        stdout_sha256=sha256(output).hexdigest(),
        totals_sha256=sha256(totals).hexdigest(),
        detail_sha256=sha256(detail).hexdigest(),
        exit_code=0,
        completed=True,
        truncated=False,
        waived=0,
        drc_rows=2 if kind == "drc" else None,
        rule_layers=(AssuraRuleLayer(row=1, rule_id="TOY.EDGE", layer="DemoFoil"),)
        if kind == "drc"
        else (),
    )


def _parse(
    kind: Literal["drc", "lvs"], output: bytes, totals: bytes, detail: bytes
) -> AssuraExport:
    return parse_assura_reports(
        _context(kind, output, totals, detail),
        stdout=output,
        stderr=b"",
        totals=totals,
        detail=detail,
    )


def test_clean_requires_complete_transcript_and_zero_totals() -> None:
    for newline in (b"\n", b"\r\n"):
        result = _parse("drc", _DB.replace(b"\n", newline), _SUM.replace(b"\n", newline), b"")
        assert result.verdict == "CLEAN" and result.counts == (0, 0, 0, 0)
        assert result.request.expected_layout_sha256 != result.request.expected_profile_sha256


def test_box_with_exact_dbu_and_reopened_spatial_candidates() -> None:
    result = _parse("drc", _VIOLATION, _SUM, _ERR)
    assert result.verdict == "VIOLATIONS" and result.counts == (1, 0, 0, 0)
    (marker,) = result.markers
    assert (marker.rule_id, marker.layer, marker.box) == ("TOY.EDGE", "DemoFoil", (-27, 5, 41, 80))
    candidates = _associate(
        marker,
        (
            Extent(layer="DemoFoil", object_id="west", box=(-70, 5, -27, 20)),
            Extent(layer="DemoFoil", object_id="east", box=(41, 7, 50, 8)),
            Extent(layer="Ignore", object_id="other", box=(41, 7, 50, 8)),
        ),
    )
    assert candidates.object_ids == ("east", "west")
    assert AssuraExport.model_validate_json(result.model_dump_json()) == result


def test_active_rules_match_detail_order_and_identity() -> None:
    output = _VIOLATION.replace(b"check 0 0", b"check 1 1").replace(b"errors: 1 1", b"errors: 2 2")
    other = _ERR.replace(b"No. 1", b"No. 2").replace(
        b"TOY.EDGE: fictional clearance", b"TOY.CAP: fictional check"
    )
    for detail in (_ERR + other, other + _ERR, _ERR + _ERR, _ERR + other + b"extra\n"):
        ctx = _context("drc", output, _SUM, detail)
        layer = AssuraRuleLayer(row=2, rule_id="TOY.CAP", layer="ExampleLayer")
        ctx = ctx.model_copy(update={"rule_layers": (*ctx.rule_layers, layer)})
        if detail == _ERR + other:
            result = parse_assura_reports(
                ctx, stdout=output, stderr=b"", totals=_SUM, detail=detail
            )
            assert [m.layer for m in result.markers] == ["DemoFoil", "ExampleLayer"]
        else:
            with pytest.raises(LayoutRejected):
                parse_assura_reports(ctx, stdout=output, stderr=b"", totals=_SUM, detail=detail)


_TWO_ROWS = _VIOLATION.replace(b"check 0 0", b"check 1 1").replace(b"errors: 1 1", b"errors: 2 2")
_DISPLAY = b'ToyLeaf layout DemoParts mode="Mini" mode="Mini" ratio=-3.10e+02 pieces=3'
_LOCAL_ERROR = (
    _ERR.replace(b"No. 1", b"No. 2")
    .replace(b"TOY.EDGE: fictional clearance", b"TOY.CAP: fictional check")
    .replace(b"PlaceholderTop layout DemoCanvas", _DISPLAY)
    .replace(b"1 1 -2.70 0.5 4.1 8", b"1 1 7.3 -4.5 14.1 3")
)


def _observed(detail: bytes) -> AssuraReportContext:
    ctx = _context("drc", _TWO_ROWS, _SUM, detail)
    layer = AssuraRuleLayer(row=2, rule_id="TOY.CAP", layer="DemoLeaf")
    child = AssuraR0Terminal(
        binding=ctx.request.binding,
        layout_sha256=ctx.request.expected_layout_sha256,
        layout_library=ctx.layout_library,
        display_name=_DISPLAY.decode("ascii"),
        instance_count=1,
        orientation="R0",
        origin_dbu=(100, -50),
        layer=layer.layer,
        local_box_dbu=(-27, 5, 41, 80),
    )
    return ctx.model_copy(update={"rule_layers": (*ctx.rule_layers, layer), "r0_terminal": child})


def _read_two(ctx: AssuraReportContext, detail: bytes) -> AssuraExport:
    return parse_assura_reports(ctx, stdout=_TWO_ROWS, stderr=b"", totals=_SUM, detail=detail)


def test_top_then_observed_r0_terminal_uses_absolute_marker_only() -> None:
    detail = _ERR + _LOCAL_ERROR.replace(b" mode=", b"\t   mode=")
    ctx = _observed(detail)
    result = _read_two(AssuraReportContext.model_validate_json(ctx.model_dump_json()), detail)
    assert result.verdict == "VIOLATIONS" and result.counts == (2, 0, 0, 0)
    top, child = result.markers
    assert top.box == (-27, 5, 41, 80)
    assert (child.rule_id, child.layer, child.box) == ("TOY.CAP", "DemoLeaf", (73, -45, 141, 30))
    assert "ToyLeaf" not in result.model_dump_json()
    candidates = _associate(
        child,
        (
            Extent(object_id="local", layer="DemoLeaf", box=(-27, 5, 41, 80)),
            Extent(object_id="actual", layer="DemoLeaf", box=(73, -45, 141, 30)),
        ),
    )
    assert candidates.object_ids == ("actual",)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (b"ToyLeaf", b"AnotherLeaf"),
        (b"DemoParts", b"OtherLibrary"),
        (b"layout", b"symbol"),
        (b'mode="Mini" mode="Mini"', b'mode="Mini"'),
        (b'mode="Mini"', b'mode="Other"'),
        (b"ratio=-3.10e+02 pieces=3", b"pieces=3 ratio=-3.10e+02"),
        (b"-3.10e+02", b"-310"),
        (b"pieces=3", b"pieces=3 extra=1"),
        (b"1 1 7.3", b"1 1 7.4"),
        (b"1 X -2.7", b"1 X -2.6"),
        (b"1 X -2.7", b"1 X -2.71"),
        (b"1 1 7.3", b"2 1 7.3"),
        (b"1 1 1 1", b"1 1 2 1"),
    ],
)
def test_r0_details_must_match_the_independent_observation(before: bytes, after: bytes) -> None:
    changed = _LOCAL_ERROR.replace(before, after)
    assert changed != _LOCAL_ERROR
    detail = _ERR + changed
    with pytest.raises(LayoutRejected):
        _read_two(_observed(detail), detail)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("layout_sha256", "9" * 64),
        ("layout_library", "OtherCanvas"),
        ("orientation", "MY"),
        ("instance_count", 2),
        ("origin_dbu", (101, -50)),
        ("local_box_dbu", (-27, 5, 40, 80)),
        ("local_box_dbu", (1, 5, 1, 80)),
        ("layer", "OtherLayer"),
    ],
)
def test_r0_rejects_wrong_scope_or_ambiguous_geometry(name: str, value: object) -> None:
    detail = _ERR + _LOCAL_ERROR
    ctx = _observed(detail)
    assert ctx.r0_terminal is not None
    wrong = ctx.r0_terminal.model_copy(update={name: value})
    with pytest.raises(LayoutRejected):
        _read_two(ctx.model_copy(update={"r0_terminal": wrong}), detail)


def test_no_unobserved_extra_or_stale_r0_record() -> None:
    detail = _ERR + _LOCAL_ERROR
    ctx = _observed(detail)
    child = ctx.r0_terminal
    assert child is not None
    stale = child.model_copy(
        update={"binding": child.binding.model_copy(update={"revision_id": "other-copy"})}
    )
    for observation in (None, stale):
        with pytest.raises(LayoutRejected):
            _read_two(ctx.model_copy(update={"r0_terminal": observation}), detail)
    for unsupported in (_LOCAL_ERROR + _ERR, _LOCAL_ERROR * 2, detail + _LOCAL_ERROR):
        with pytest.raises(LayoutRejected):
            _read_two(_observed(unsupported), unsupported)
    plain = _context("drc", _VIOLATION, _SUM, _ERR).model_copy(update={"r0_terminal": child})
    with pytest.raises(LayoutRejected):
        parse_assura_reports(plain, stdout=_VIOLATION, stderr=b"", totals=_SUM, detail=_ERR)


@pytest.mark.parametrize(
    "suffix", [' path="../example"', ' x="a/b"', " x=NaN", " x=run()", "\nx=1"]
)
def test_display_is_a_bounded_identifier_not_a_command_or_path(suffix: str) -> None:
    child = _observed(_ERR + _LOCAL_ERROR).r0_terminal
    assert child is not None
    with pytest.raises(ValidationError):
        AssuraR0Terminal.model_validate(
            {**child.model_dump(), "display_name": child.display_name + suffix}
        )


@pytest.mark.parametrize("detail", [b"\n", b" ", b"unknown\n", _ERR, b"\0"])
def test_empty_is_a_specific_dialect_only(detail: bytes) -> None:
    with pytest.raises(LayoutRejected):
        _parse("drc", _DB, _SUM, detail)


@pytest.mark.parametrize(
    "output",
    [
        b"",
        _DB[:-1],
        _DB + _DB,
        _DB + b"truncated\n",
        _DB.replace(b"PlaceholderTop", b"Other"),
        _DB.replace(b"DemoCanvas", b"Other"),
        _DB.replace(b"View Name : layout", b"View Name : swapped"),
        _DB.replace(b"aveng terminated normally", b"aveng terminated abnormally"),
        _DB.replace(b"Assura terminated normally", b"Assura terminated"),
        _DB.replace(b"Total errors: 0 0", b""),
        _DB.replace(b"errors: 0 0", b"errors: 0 1"),
        _DB.replace(b"clearance 0 0", b"clearance 1 1"),
        _DB.replace(b"( 1)", b"( 2)"),
        _DB.replace(b"Finished creating", b"Missing"),
        _DB.replace(b"( 2) TOY.CAP: fictional check 0 0\n", b""),
        b"FATAL private diagnostic\n" + _DB,
        b"waived checks\n" + _DB,
        _DB.replace(b"Finished running rules.", b""),
        _DB.replace(b"aveng terminated", b"ERROR: stopped\naveng terminated"),
        _DB.replace(b"TOY.EDGE", b"TOY.CHANGED"),
        b"Total Errors: 1 1\n" + _DB,
        b"Compare errors\n" + _DB,
        b"( 1) TOY.EDGE: duplicate 1 1\n" + _DB,
    ],
)
def test_inconsistent_drc_evidence(output: bytes) -> None:
    with pytest.raises(LayoutRejected) as error:
        _parse("drc", output, _SUM, b"")
    assert "private" not in str(error.value)


@pytest.mark.parametrize(
    "extra",
    [
        b"Total violations: 1",
        b"Flat Error Count : 1",
        b"Compare Errors: 1",
        b"rEaL eRrOr cOuNt: 1",
        b"TOTAL VIOLATIONS: 0",
        b"total errors: 0 0",
        b"DRC: total error count = 1",
        b"compare ERRORS: 0",
    ],
)
@pytest.mark.parametrize(
    ("kind", "log", "totals", "detail"),
    [
        ("drc", _DB, _SUM, b""),
        ("lvs", _TRANSCRIPT, _CSM, _MATCH),
        ("lvs", _PIN_OUTPUT, _PIN_CSM, _PIN_CLS),
    ],
    ids=["drc", "lvs-match", "lvs-pin-errors"],
)
def test_fresh_hash_does_not_authorize_extra_totals_or_diagnostics(
    kind: Literal["drc", "lvs"],
    log: bytes,
    totals: bytes,
    detail: bytes,
    extra: bytes,
) -> None:
    # Keep the legitimate row and the normal exits, and pin the changed bytes.
    output = log.replace(b"Total errors: 0 0\n", b"Total errors: 0 0\n" + extra + b"\n")
    with pytest.raises(LayoutRejected):
        _parse(kind, output, totals, detail)


def test_only_one_canonical_comparison_diagnostic_is_supported() -> None:
    notice = b"Compare errors, please see toy.csm and toy.cls files.\n"
    assert _parse("lvs", _PIN_OUTPUT, _PIN_CSM, _PIN_CLS).verdict == "MISMATCH"
    for output in (notice + _PIN_OUTPUT, _PIN_OUTPUT.replace(notice, notice.upper())):
        with pytest.raises(LayoutRejected):
            _parse("lvs", output, _PIN_CSM, _PIN_CLS)


@pytest.mark.parametrize(
    "summary",
    [
        b"",
        _SUM[:-22],
        _SUM + _SUM,
        _SUM + b"more output\n",
        _SUM.replace(b"cells checked = 7", b"cells checked = 0"),
        _SUM.replace(b"rules checked = 2", b"rules checked = 3"),
        _SUM.replace(b"task sum:", b"unknown:"),
        _SUM.replace(b"cpu:", b"aborted"),
        _SUM.replace(b"Run time", b"Total errors: 9 9\nRun time"),
        _SUM.replace(b"Run time", b"Error: incomplete\nRun time"),
        b"Total Errors: 1 1\n" + _SUM,
        b"skipped checks\n" + _SUM,
        pytest.param(b"x" * (1 << 20) + b"\n" + _SUM, id="oversized"),
    ],
)
def test_unrecognized_or_partial_summary(summary: bytes) -> None:
    with pytest.raises(LayoutRejected):
        _parse("drc", _DB, summary, b"")


@pytest.mark.parametrize(
    "detail",
    [
        b"",
        _ERR + _ERR,
        _ERR[:-5],
        _ERR.replace(b"TOY.EDGE", b"TOY.OTHER"),
        _ERR.replace(b"No. 1", b"No. 2"),
        _ERR.replace(b"1 1 -2.70", b"1 1 -2.30"),
        _ERR.replace(b"1 1 -2.70", b"2 1 -2.70"),
        _ERR.replace(b"fictional clearance", b"another message"),
        _ERR.replace(b"DemoCanvas", b"Other"),
        _ERR.replace(b"Count : 1", b"Count : 0"),
        _ERR.replace(b"-2.7", b"8.0"),
        _ERR.replace(b"4.1", b"4.15"),
        _ERR.replace(b"1 X -", b"1 W -"),
        _ERR.replace(b"1 1 1 1", b"1 1 3 1"),
        _ERR + b"extra\n",
    ],
)
def test_marker_identity_and_nonintegral_coordinates(detail: bytes) -> None:
    with pytest.raises(LayoutRejected):
        _parse("drc", _VIOLATION, _SUM, detail)


def test_lvs_requires_both_matching_documents() -> None:
    result = _parse("lvs", _TRANSCRIPT, _CSM, _MATCH)
    assert result.verdict == "MATCH" and result.counts == (0, 0, 0, 0)


def test_pin_only_failure_is_not_a_net_or_device_mismatch() -> None:
    result = _parse("lvs", _PIN_OUTPUT, _PIN_CSM, _PIN_CLS)
    assert result.verdict == "MISMATCH" and result.counts == (0, 0, 0, 1)
    assert result.mismatched_pins == ("DemoSense",)
    assert not result.mismatched_nets and not result.mismatched_devices


@pytest.mark.parametrize("separator", [b"|", b"| ", b" |", b"\t|   "])
def test_full_width_lvs_columns_preserve_the_exact_status(separator: bytes) -> None:
    def compact(summary: bytes) -> bytes:
        return summary.replace(b"    | ", separator).replace(b" | ", separator)

    clean = _parse("lvs", _TRANSCRIPT, compact(_CSM), _MATCH)
    assert clean.verdict == "MATCH"
    mismatch = _parse("lvs", _PIN_OUTPUT, compact(_PIN_CSM), _PIN_CLS)
    assert mismatch.verdict == "MISMATCH" and mismatch.mismatched_pins == ("DemoSense",)


@pytest.mark.parametrize(
    ("index", "row"),
    [
        (0, b"Schematic|Layout Status"),
        (0, b"Schematic|Layout||Status"),
        (0, b"Layout|Schematic|Status"),
        (2, _REF + b"|" + _LAYOUT + b" matched"),
        (2, _REF + b"||" + _LAYOUT + b"|matched"),
        (2, _REF + b"||matched"),
        (2, _REF + b"|" + _LAYOUT + b"|matched|"),
        (2, _REF + b"|" + _LAYOUT + b"|matched, pin errs *"),
        (2, _REF + b"|" + _LAYOUT + b"|matched extra"),
        (2, _LAYOUT + b"|" + _REF + b"|matched"),
    ],
)
def test_invalid_lvs_columns_cannot_match(index: int, row: bytes) -> None:
    lines = _CSM.splitlines()
    lines[index] = row
    with pytest.raises(LayoutRejected):
        _parse("lvs", _TRANSCRIPT, b"\n".join(lines) + b"\n", _MATCH)


@pytest.mark.parametrize(
    ("output", "summary", "detail"),
    [
        (_TRANSCRIPT, _CSM, b""),
        (_TRANSCRIPT, b"", _MATCH),
        (_TRANSCRIPT, _CSM, _PIN_CLS),
        (_TRANSCRIPT, _PIN_CSM, _MATCH),
        (_TRANSCRIPT, _PIN_CSM, _PIN_CLS),
        (_PIN_OUTPUT, _CSM, _MATCH),
        (_PIN_OUTPUT, _PIN_CSM, _MATCH),
        (_TRANSCRIPT.replace(b"DemoDiagram", b"Other"), _CSM, _MATCH),
        (_TRANSCRIPT.replace(b"avnx", b"other"), _CSM, _MATCH),
        (_TRANSCRIPT.replace(b"errors: 0 0", b"errors: 1 1"), _CSM, _MATCH),
        (_TRANSCRIPT, _CSM.replace(b"DemoCanvas", b"Other"), _MATCH),
        (_TRANSCRIPT, _CSM, _MATCH + b"other status\n"),
        (b"Mismatch between Schematic and Layout\n" + _TRANSCRIPT, _CSM, _MATCH),
        (b"Assura ERROR: stopped\n" + _TRANSCRIPT, _CSM, _MATCH),
        (_PIN_OUTPUT, _PIN_CSM, _PIN_CLS.replace(b"1 - Unbound", b"- 1 Unbound")),
        (_PIN_OUTPUT, _PIN_CSM, _PIN_CLS.replace(b"3 3 0 0", b"3 3 1 1")),
        (_PIN_OUTPUT, _PIN_CSM, _PIN_CLS.replace(b"7 7 0 0", b"7 7 1 1")),
        (_PIN_OUTPUT, _PIN_CSM, _PIN_CLS.replace(b"DemoSense", b"bad/path")),
        (_PIN_OUTPUT, _PIN_CSM, _PIN_CLS.replace(b"DemoDiagram", b"Other")),
        (_PIN_OUTPUT, _PIN_CSM, _PIN_CLS[:-16]),
    ],
)
def test_ambiguous_or_incomplete_lvs(output: bytes, summary: bytes, detail: bytes) -> None:
    with pytest.raises(LayoutRejected):
        _parse("lvs", output, summary, detail)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("completed", False),
        ("truncated", True),
        ("waived", 2),
        ("exit_code", 7),
        ("stdout_sha256", "e" * 64),
        ("totals_sha256", "e" * 64),
        ("detail_sha256", "e" * 64),
        ("layout_library", "Other"),
        ("schematic_library", "Unexpected"),
        ("drc_rows", 1),
        ("drc_rows", None),
        ("rule_layers", ()),
    ],
)
def test_recheck_the_independent_context(name: str, value: object) -> None:
    ctx = _context("drc", _VIOLATION, _SUM, _ERR).model_copy(update={name: value})
    with pytest.raises(LayoutRejected):
        parse_assura_reports(ctx, stdout=_VIOLATION, stderr=b"", totals=_SUM, detail=_ERR)


def test_no_partial_or_cross_profile_admission() -> None:
    ctx = _context("drc", _DB, _SUM, b"")
    with pytest.raises(LayoutRejected, match="assura_process_unverified"):
        parse_assura_reports(ctx, stdout=_DB, stderr=b"hidden", totals=_SUM, detail=b"")
    wrong = ctx.profile.model_copy(update={"deck_sha256": "7" * 64})
    with pytest.raises(LayoutRejected):
        parse_assura_reports(
            ctx.model_copy(update={"profile": wrong}),
            stdout=_DB,
            stderr=b"",
            totals=_SUM,
            detail=b"",
        )
