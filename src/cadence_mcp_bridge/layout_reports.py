"""Offline report readers for six narrow, synthetic-tested ASCII dialects.

No auto-detection or fallback. The private sidecar determines the grammar.
Never treat missing, truncated or unrecognized text as zero violations.
"""

from __future__ import annotations

import hashlib
import re
from decimal import Decimal, localcontext
from pathlib import Path

from cadence_mcp_bridge.layout_documents import bounded_bytes, strict_document
from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.layout_models import LayoutPoint
from cadence_mcp_bridge.layout_verification import (
    DrcMarker,
    DrcResult,
    DrcRuleResult,
    LayoutReportContext,
    LvsResult,
    ParsedLayoutReport,
)

REPORT_LIMIT = 1_048_576
CONTEXT_LIMIT = 16_384
_COUNT = r"([0-9]{1,4})"
_INT = r"(-?[0-9]{1,10})"
_UM = r"(-?[0-9]{1,10}(?:\.[0-9]{1,18})?)"
_TOKEN = r"([^ \t]{1,96})"


class _Reader:
    def __init__(self, raw: bytes):
        text = raw.decode("ascii").replace("\r\n", "\n")
        if not text.endswith("\n") or text.count("\n") > 32768:
            raise ValueError("layout_report_framing")
        self.lines = []
        for line in text.split("\n"):
            if len(line) > 512 or re.search(r"[^\x20-\x7e\t]", line):
                raise ValueError("layout_report_characters")
            if line.strip():
                self.lines.append(line.strip())
        self.index = 0

    def peek(self) -> str:
        if self.index >= len(self.lines):
            raise ValueError("layout_report_truncated")
        return self.lines[self.index]

    def take(self) -> str:
        line = self.peek()
        self.index += 1
        return line

    def expect(self, literal: str) -> None:
        if self.take() != literal:
            raise ValueError("layout_report_literal")

    def fields(self, pattern: str) -> tuple[str, ...]:
        match = re.fullmatch(pattern, self.take())
        if match is None:
            raise ValueError("layout_report_record")
        return match.groups()

    def finish(self) -> None:
        if self.index != len(self.lines):
            raise ValueError("layout_report_trailing_content")


def _count(value: str, limit: int = 4096) -> int:
    total = int(value)
    if not 0 <= total <= limit:
        raise ValueError("layout_report_count")
    return total


def _point(x: str, y: str) -> LayoutPoint:
    return LayoutPoint(x=int(x), y=int(y))


def _um(value: str, dbu: int) -> int:
    with localcontext() as ctx:
        ctx.prec = 64
        scaled = Decimal(value) * dbu
        if scaled != scaled.to_integral_value():
            raise ValueError("layout_report_fractional_dbu")
        return int(scaled)


def _summary(
    r: _Reader,
    ctx: LayoutReportContext,
    rules: list[DrcRuleResult],
    total_pattern: str,
    end: str,
) -> DrcResult:
    total = _count(r.fields(total_pattern)[0])
    r.expect(end)
    return DrcResult(context=ctx, total_violations=total, rules=tuple(rules))


def _assura_drc(r: _Reader, ctx: LayoutReportContext) -> DrcResult:
    r.expect("Assura DRC Error Report")
    r.expect("Cell: " + ctx.profile.layout_top)
    r.expect(f"DBU/um: {ctx.profile.dbu_per_um}")
    rules = []
    while r.peek().startswith("Rule: "):
        key = r.fields("Rule: " + _TOKEN)[0]
        count = _count(r.fields("Errors: " + _COUNT)[0])
        boxes = []
        for _ in range(count):
            layer, x0, y0, x1, y1 = r.fields(
                rf"Layer {_TOKEN}: \({_INT}, {_INT}\) \({_INT}, {_INT}\)"
            )
            boxes.append(
                DrcMarker(
                    layer=layer,
                    kind="box",
                    coordinates_dbu=(
                        _point(x0, y0),
                        _point(x1, y1),
                    ),
                )
            )
        rules.append(DrcRuleResult(rule_id=key, violation_count=count, violations=tuple(boxes)))
    return _summary(r, ctx, rules, "Total Errors: " + _COUNT, "End of Assura DRC Report")


def _pvs_drc(r: _Reader, ctx: LayoutReportContext) -> DrcResult:
    r.expect("PVS DRC Summary")
    r.expect("LAYOUT TOP = " + ctx.profile.layout_top)
    rules = []
    while r.peek().startswith("CHECK "):
        key, number = r.fields(rf"CHECK {_TOKEN} RESULTS = {_COUNT}")
        count = _count(number)
        markers = []
        for _ in range(count):
            layer, x, y = r.fields(rf"{_TOKEN} @ \({_UM}, {_UM}\) um")
            point = LayoutPoint(x=_um(x, ctx.profile.dbu_per_um), y=_um(y, ctx.profile.dbu_per_um))
            markers.append(DrcMarker(layer=layer, kind="point", coordinates_dbu=(point,)))
        rules.append(DrcRuleResult(rule_id=key, violation_count=count, violations=tuple(markers)))
    return _summary(r, ctx, rules, "TOTAL RESULTS = " + _COUNT, "END PVS DRC")


def _calibre_marker(r: _Reader, layer: str, index: int) -> DrcMarker:
    record, serial, number = r.fields(rf"([pe]) +{_COUNT} +{_COUNT}")
    if int(serial) != index:
        raise ValueError("layout_report_result_order")
    if record == "p":
        vertices = []
        for _ in range(_count(number, 64)):
            x, y = r.fields(rf"{_INT} +{_INT}")
            vertices.append(_point(x, y))
        return DrcMarker(layer=layer, kind="polygon", coordinates_dbu=tuple(vertices))
    edges: list[LayoutPoint] = []
    for _ in range(_count(number, 32)):
        x0, y0, x1, y1 = r.fields(rf"{_INT} +{_INT} +{_INT} +{_INT}")
        edges.extend((_point(x0, y0), _point(x1, y1)))
    return DrcMarker(layer=layer, kind="edges", coordinates_dbu=tuple(edges))


def _calibre_drc(r: _Reader, ctx: LayoutReportContext) -> DrcResult:
    # ASCII results with a layer descriptor for each rule and an explicit summary.
    top, scale = r.fields(rf"{_TOKEN} +([0-9]{{1,10}})")
    if top != ctx.profile.layout_top or int(scale) != ctx.profile.dbu_per_um:
        raise ValueError("layout_calibre_scope")
    rules = []
    while not r.peek().startswith("TOTAL RESULTS GENERATED = "):
        key = r.fields(_TOKEN)[0]
        present, reported = r.fields(rf"{_COUNT} +{_COUNT} +1")
        count = _count(reported)
        if int(present) != count:
            raise ValueError("layout_calibre_capped")
        layer = r.fields(r"Layer: ([A-Za-z][A-Za-z0-9_#-]{0,63})")[0]
        markers = tuple(_calibre_marker(r, layer, i + 1) for i in range(count))
        rules.append(DrcRuleResult(rule_id=key, violation_count=count, violations=markers))
    return _summary(r, ctx, rules, "TOTAL RESULTS GENERATED = " + _COUNT, "END CALIBRE DRC")


def _names(r: _Reader, count_pattern: str, record: str) -> tuple[str, ...]:
    count = _count(r.fields(count_pattern)[0])
    return tuple(r.fields(record)[0] for _ in range(count))


def _lvs(r: _Reader, ctx: LayoutReportContext) -> LvsResult:
    profile = ctx.profile
    if profile.schematic is None:
        raise ValueError("layout_report_schematic_missing")
    if profile.engine == "assura":
        r.expect("Assura LVS Comparison Report")
        r.expect("Layout Cell: " + profile.layout_top)
        r.expect("Schematic Cell: " + profile.schematic.top)
        match = r.fields(r"Comparison: (MATCH|MISMATCH)")[0] == "MATCH"
        nets = _names(r, "Unmatched Nets: " + _COUNT, "Net: " + _TOKEN)
        devices = _names(r, "Unmatched Devices: " + _COUNT, "Device: " + _TOKEN)
        r.expect("End of Assura LVS Report")
    elif profile.engine == "pvs":
        r.expect("PVS LVS Summary")
        r.expect("LAYOUT TOP = " + profile.layout_top)
        r.expect("SOURCE TOP = " + profile.schematic.top)
        nets = _names(r, "NET MISMATCHES = " + _COUNT, r"NET \| " + _TOKEN)
        devices = _names(r, "DEVICE MISMATCHES = " + _COUNT, r"DEVICE \| " + _TOKEN)
        match = r.fields(r"LVS RESULT = (PASS|FAIL)")[0] == "PASS"
        r.expect("END PVS LVS")
    else:
        r.expect("CALIBRE LVS REPORT")
        r.expect("LAYOUT NAME: " + profile.layout_top)
        r.expect("SOURCE NAME: " + profile.schematic.top)
        r.expect("OVERALL COMPARISON RESULTS")
        match = r.fields(r"(CORRECT|INCORRECT)")[0] == "CORRECT"
        nets = _names(r, rf"INCORRECT NETS \({_COUNT}\)", r"[-+] " + _TOKEN)
        devices = _names(r, rf"INCORRECT INSTANCES \({_COUNT}\)", r"[-+] " + _TOKEN)
        r.expect("END CALIBRE LVS")
    return LvsResult(context=ctx, matches=match, mismatched_nets=nets, mismatched_devices=devices)


def parse_layout_report(context: LayoutReportContext, raw: bytes) -> ParsedLayoutReport:
    """Normalize a single pinned report. Return fixed error reasons without raw content."""
    try:
        context = LayoutReportContext.model_validate_json(context.model_dump_json())
        if not 0 < len(raw) <= REPORT_LIMIT:
            raise LayoutRejected("layout_report_size")
        if hashlib.sha256(raw).hexdigest() != context.report_sha256:
            raise LayoutRejected("layout_report_hash_mismatch")
        reader = _Reader(raw)
        if context.request.kind == "lvs":
            result = ParsedLayoutReport(result=_lvs(reader, context))
        else:
            parse = {"assura": _assura_drc, "pvs": _pvs_drc, "calibre": _calibre_drc}[
                context.profile.engine
            ]
            result = ParsedLayoutReport(result=parse(reader, context))
        reader.finish()
        return result
    except LayoutRejected:
        raise
    except (ValueError, OverflowError, ArithmeticError):
        raise LayoutRejected("layout_report_invalid_or_incomplete") from None


def read_layout_report(context_file: Path, report_file: Path) -> ParsedLayoutReport:
    try:
        ctx = strict_document(LayoutReportContext, bounded_bytes(context_file, CONTEXT_LIMIT))
        return parse_layout_report(ctx, bounded_bytes(report_file, REPORT_LIMIT))
    except LayoutRejected:
        raise
    except (OSError, ValueError, RecursionError, OverflowError):
        raise LayoutRejected("layout_report_invalid_input") from None
