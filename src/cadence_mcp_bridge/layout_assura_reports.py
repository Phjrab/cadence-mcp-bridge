"""Operator-side reader for one paired Assura text dialect. No execution authority."""

from __future__ import annotations

import hashlib
import re
from decimal import Decimal
from fractions import Fraction
from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator

from cadence_mcp_bridge.layout_assura import AssuraExport, _Violation
from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.layout_models import DBU, ZERO_DIGEST
from cadence_mcp_bridge.layout_reports import REPORT_LIMIT, _um
from cadence_mcp_bridge.layout_verification import (
    Count,
    FixedCheckProfile,
    LayoutCheckRequest,
    RuleId,
)
from cadence_mcp_bridge.schematic_plan import RevisionBinding
from cadence_mcp_bridge.variable_contracts import BindingName, Digest, VariableModel

_Row = Annotated[int, Field(gt=0, le=32768)]
_NUMBER = r"-?[0-9]{1,10}(?:\.[0-9]{1,18})?"
_NAME = r"[A-Za-z][A-Za-z0-9_#-]{0,63}"
_PARAMETER = re.compile(
    r'[A-Za-z_][A-Za-z0-9_]{0,63}=(?:"[A-Za-z0-9_+-][A-Za-z0-9_.+-]{0,63}"'
    r"|[+-]?[0-9]{1,24}(?:\.[0-9]{1,24})?(?:[eE][+-]?[0-9]{1,3})?)"
)
_SEPARATOR = re.compile(r"[-=*]{3,}")
_REDUCTION = re.compile(r"^(?:\*+ *(?:parallel|series)|(?:1st|2nd) device|resulting\s*:)", re.I)
_DIAGNOSTIC = re.compile(
    r"\b(?:total (?:(?:real|flat) )?(?:errors?|violations?)|(?:real|flat) errors? counts?"
    r"|compare errors?|schematic and layout match)\b",
    re.I,
)
_ABNORMAL = re.compile(
    r"\b(?:fatal|aborted|abort|killed|failed|truncated|incomplete|timeout|waived|"
    r"suppressed|omitted|skipped|terminated(?! normally\b))\b|"
    r"\b(?:limit exceeded|timed out|segmentation fault|abnormal termination|"
    r"ended with errors|completed with errors)\b|"
    r"^\** *(?:(?:internal|system|execution|run|tool|assura) +)?(?:error|failure)\b|"
    r"^Mismatch between Schematic and Layout",
    re.I,
)


class AssuraRuleLayer(VariableModel):
    """Reviewed layer for one numbered rule in the exact profile."""

    row: _Row
    rule_id: RuleId
    layer: BindingName


class AssuraR0Terminal(VariableModel):
    """One independently observed terminal on a unique, unrotated PCell placement."""

    binding: RevisionBinding
    layout_sha256: Digest
    layout_library: BindingName
    display_name: Annotated[str, Field(max_length=4096, repr=False)]
    instance_count: Annotated[int, Field(ge=1, le=1)]
    orientation: Literal["R0"]
    origin_dbu: tuple[DBU, DBU]
    layer: BindingName
    local_box_dbu: tuple[DBU, DBU, DBU, DBU]

    @field_validator("display_name")
    @classmethod
    def check_display(cls, value: str) -> str:
        # Preserve order, duplicate assignments and exact number spellings.
        # Never interpret parameters or reduce them to a dictionary.
        parts = value.split()
        if (
            not re.fullmatch(r"[\x20-\x7e\t]+", value)
            or len(parts) < 4
            or not re.fullmatch(_NAME, parts[0])
            or parts[1] != "layout"
            or not re.fullmatch(_NAME, parts[2])
            or not all(_PARAMETER.fullmatch(token) for token in parts[3:])
        ):
            raise ValueError("assura_pcell_display")
        return " ".join(parts)

    @model_validator(mode="after")
    def check_box(self) -> Self:
        x0, y0, x1, y1 = self.local_box_dbu
        if x0 >= x1 or y0 >= y1:
            raise ValueError("assura_pcell_terminal_box")
        return self


class AssuraReportContext(VariableModel):
    """Protected job record, independent of the three retained byte streams."""

    request: LayoutCheckRequest
    profile: FixedCheckProfile
    layout_library: BindingName
    schematic_library: BindingName | None
    stdout_sha256: Digest
    totals_sha256: Digest
    detail_sha256: Digest
    exit_code: int
    completed: bool
    truncated: bool
    waived: Count
    drc_rows: _Row | None
    rule_layers: Annotated[tuple[AssuraRuleLayer, ...], Field(max_length=4096)] = ()
    r0_terminal: AssuraR0Terminal | None = None

    @model_validator(mode="after")
    def scope(self) -> Self:
        drc = self.request.kind == "drc"
        child = self.r0_terminal
        if child is not None and (
            not drc
            or child.binding != self.request.binding
            or child.layout_sha256 != self.request.expected_layout_sha256
            or child.layout_library != self.layout_library
        ):
            raise ValueError("assura_pcell_scope")
        if (
            self.profile.engine != "assura"
            or self.request.kind != self.profile.kind
            or self.request.expected_profile_sha256 != self.profile.sha256
            or ZERO_DIGEST in (self.stdout_sha256, self.totals_sha256, self.detail_sha256)
            or (self.schematic_library is None) != drc
            or (self.drc_rows is not None) != drc
            or any(r.row > (self.drc_rows or 0) for r in self.rule_layers)
            or len({r.row for r in self.rule_layers}) != len(self.rule_layers)
        ):
            raise ValueError("assura_report_scope")
        return self


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError("assura_report_invalid")


def _lines(raw: bytes, digest: str, *, allow_empty: bool = False) -> list[str]:
    _require(type(raw) is bytes and len(raw) <= REPORT_LIMIT)
    _require(hashlib.sha256(raw).hexdigest() == digest)
    if not raw and allow_empty:
        return []
    text = raw.decode("ascii").replace("\r\n", "\n")
    _require(text.endswith("\n") and text.count("\n") <= 32768)
    _require(not re.search(r"[^\x20-\x7e\t\n]", text))
    rows = text.splitlines()
    _require(all(len(row) <= 4096 for row in rows))
    lines = [" ".join(row.split()) for row in rows if row.strip()]
    _require(bool(lines))
    return lines


def _position(lines: list[str], pattern: str) -> int:
    rx = re.compile(pattern)
    (index,) = (i for i, line in enumerate(lines) if rx.fullmatch(line))
    return index


def _fields(pattern: str, line: str) -> tuple[str, ...]:
    match = re.fullmatch(pattern, line)
    if match is None:
        raise ValueError("assura_report_record")
    return match.groups()


def _termination(lines: list[str], *, lvs: bool) -> list[int]:
    phases = ["aveng", "avnx", "Assura LVS", "Assura"] if lvs else ["aveng", "Assura"]
    found: list[int] = []
    for i, line in enumerate(lines):
        if _ABNORMAL.search(line):
            raise LayoutRejected("assura_process_unverified")
        if "terminated" in line.lower():
            _require(len(found) < len(phases))
            _require(line.strip("* .") == phases[len(found)] + " terminated normally")
            found.append(i)
    _require(len(found) == len(phases) and found[-1] == len(lines) - 1)
    return found


def _check_diagnostics(lines: list[str], *expected: int) -> None:
    # Only the exact rows validated by the dialect may state totals or a comparison.
    _require(all(i in expected or not _DIAGNOSTIC.search(line) for i, line in enumerate(lines)))


def _summary(lines: list[str]) -> None:
    start = _position(lines, "Assura Summary Report")
    database = _position(lines, "Time Summary - Database")
    tasks = _position(lines, "Time Summary - Rules")
    final = _position(lines, "Run Summary")
    cells = _position(lines, r"Total cells checked = [1-9][0-9]*")
    rules = _position(lines, r"Total rules checked = [1-9][0-9]*")
    end = _position(lines, "End of Summary Report")
    _require(start < database < tasks < final and final + 1 == cells and cells + 1 == rules < end)
    _require(all(_SEPARATOR.fullmatch(line) for line in lines[end + 1 :]))
    for line in lines[rules + 1 : end]:
        _fields(
            r"(?:Run time|CPU time|VM HWM|Disk HWM|Disk end|Eman HWM) = "
            r"[0-9]+(?:\.[0-9]+)? (?:seconds|Mbytes)",
            line,
        )
    times = [line for line in lines if "task sum:" in line]
    _require(len(times) == int(lines[rules].split()[-1]))
    _require(times == [line for line in lines[tasks:final] if "task sum:" in line])
    for line in times:
        _fields(rf"cpu: {_NUMBER} elapsed: {_NUMBER} virtual: {_NUMBER}M task sum: [0-9]+", line)
    # Timing and task counters can be nonzero on a clean design.
    _require(not any(_ABNORMAL.search(line) for line in lines))
    _check_diagnostics(lines)


def _drc_counts(ctx: AssuraReportContext, lines: list[str]) -> list[tuple[AssuraRuleLayer, str]]:
    return _count_rows(
        ctx.layout_library, ctx.profile.layout_top, ctx.drc_rows, ctx.rule_layers, lines
    )


def _count_rows(
    library: str,
    top: str,
    row_count: int | None,
    layers: tuple[AssuraRuleLayer, ...],
    lines: list[str],
    *,
    repeated: bool = False,
    grouped: dict[int, int] | None = None,
) -> list[tuple[AssuraRuleLayer, str]]:
    engine, end = _termination(lines, lvs=False)
    for field, value in (
        ("Library Name", library),
        ("Cell Name", top),
        ("View Name", "layout"),
    ):
        row = _position(lines, field + r" *:.*")
        _require(row < engine and lines[row].split(":", 1)[1].strip() == value)
    executed = _position(lines, r"Finished running rules\..*")
    begin = _position(lines, r"Creating Error Database .+")
    header = _position(lines, "Rule Message FlatCount RealCount")
    total = _position(lines, r"(?i)Total errors\b.*")
    finish = _position(lines, r"Finished creating Error Database.*")
    _require(executed < engine < begin < header < total < finish < end)
    _check_diagnostics(lines, total)
    _require(not any(re.match(r"\( *[0-9]+\) ", s) for s in lines[:header] + lines[total + 1 :]))
    flat, real = _fields(r"Total errors: ([0-9]+) ([0-9]+)", lines[total])
    rows = lines[header + 1 : total]
    _require(bool(rows) and all(_SEPARATOR.fullmatch(row) for row in (rows[0], rows[-1])))
    _require(len(rows) == (row_count or 0) + 2)
    lookup = {binding.row: binding for binding in layers}
    active: list[tuple[AssuraRuleLayer, str]] = []
    ids = set()
    for serial, line in enumerate(rows[1:-1], 1):
        index, message, first, second = _fields(r"\( *([0-9]+)\) (.+) ([0-9]+) ([0-9]+)", line)
        _require(int(index) == serial and max(len(first), len(second)) <= 4)
        if first != second:
            # A single real child error may be shared by identical placements.
            # Only the caller that proves each placement can request this form.
            if grouped is None or not repeated or second != "1":
                raise ValueError
            _require(2 <= int(first) <= 8 and first == str(int(first)))
            grouped[serial] = int(first)
        count = int(second)
        _require(second == str(count) and (repeated or count <= 1) and len(active) + count <= 4096)
        if serial in lookup:
            _require(message.startswith(lookup[serial].rule_id + ":"))
        if count:
            binding = lookup[serial]
            _require(binding.rule_id not in ids)
            ids.add(binding.rule_id)
            active.extend([(binding, message)] * count)
    _require(int(real) == len(active))
    _require(int(flat) == len(active) + sum(n - 1 for n in (grouped or {}).values()))
    return active


def _markers(
    active: list[tuple[AssuraRuleLayer, str]],
    errors: list[str],
    target: str,
    scale: int,
    r0_terminal: AssuraR0Terminal | None = None,
) -> tuple[_Violation, ...]:
    if r0_terminal is not None:
        _require(len(active) == 2)
    if not active:
        _require(not errors)
        return ()
    # The only supported hierarchy is a top record followed by one R0 terminal.
    records = [s for s in errors if not _SEPARATOR.fullmatch(s)]
    _require(len(records) == 10 * len(active))
    markers = []
    for index, (binding, prefix) in enumerate(active):
        offset = 10 * index
        block = records[offset : offset + 10]
        row, message = _fields(r"Rule No\. ([0-9]+) : (.+)", block[0])
        _require(int(row) == binding.row and message.startswith(prefix))
        _require(block[1] == "Real Error Count : 1; Flat Error Count : 1")
        child = r0_terminal if index == 1 else None
        name = target if child is None else child.display_name
        _require(block[2] == f"Cell Name : {name}")
        _require(block[3] == "Cell Errors Real Errors Cell Placements Environments")
        _require(block[4] == "1 1 1 1")
        _require(
            not _ABNORMAL.search(block[5])
            and bool(re.search("[A-Za-z]", block[5]))
            and not block[5].startswith(("Cell Name", "Rule No.", "Total errors"))
        )
        box = " ".join([f"({_NUMBER})"] * 4)
        first = _fields("1 1 " + box, block[6])
        _require(block[7] == "Shape Environments Status & Error Marker")
        _require(block[8] == "1 X1 Y1 X2 Y2")
        second = _fields("1 X " + box, block[9])
        absolute = tuple(_um(value, scale) for value in first)
        local = tuple(_um(value, scale) for value in second)
        if child is None:
            _require(absolute == local)
        else:
            _require(binding.layer == child.layer and local == child.local_box_dbu)
            dx, dy = child.origin_dbu
            _require(absolute == (local[0] + dx, local[1] + dy, local[2] + dx, local[3] + dy))
        x0, y0, x1, y1 = absolute
        _require(x0 < x1 and y0 < y1)
        markers.append(
            _Violation(rule_id=binding.rule_id, layer=binding.layer, box=(x0, y0, x1, y1))
        )
    return tuple(markers)


def _lvs_detail(lines: list[str], source: str, target: str) -> tuple[str, ...]:
    rows = [line for line in lines if not _SEPARATOR.fullmatch(line)]
    _require(rows[0].lstrip("* ") == f"{source} <vs> {target}")
    _require(rows[1] == "Reduce Statistics")
    _fields(r"=+ Original Reduced", rows[2])
    columns = "Cell/Device schematic layout schematic layout"
    _require(rows[3] == columns)
    match = _position(rows, "Match Statistics")
    _require(match > 4)
    reduced = {}
    for row in rows[4:match]:
        model, _, _, lhs, rhs = _fields(
            r"(\([^)]+\) [^ ]+) ([0-9]+) ([0-9]+) ([0-9]+) ([0-9]+)", row
        )
        _require(model not in reduced and lhs == rhs)
        reduced[model] = lhs
    _fields(r"=+ Total Unmatched", rows[match + 1])
    _require(rows[match + 2] == columns)
    summary = _position(rows, r"Total [0-9]+ [0-9]+ 0 0")
    consumed = 0
    for line in rows[match + 3 : summary - 1]:
        model, lhs, rhs = _fields(r"(\([^)]+\) [^ ]+) ([0-9]+) ([0-9]+) 0 0", line)
        _require(reduced.pop(model) == lhs == rhs)
        consumed += int(lhs)
    _require(not reduced)
    _fields(r"-+ -+ -+ -+", rows[summary - 1])
    _require(consumed > 0 and rows[summary] == f"Total {consumed} {consumed} 0 0")
    sn, ln = _fields(r"Match Statistics for Nets ([0-9]+) ([0-9]+) 0 0", rows[summary + 1])
    _require(sn == ln and int(sn) > 0)
    cell = re.escape(source.split()[0])
    _fields(r"=+\[" + cell + r"\]", rows[summary + 2])
    _fields(r"=+ Unbound Pin =+", rows[summary + 3])
    side, pin = _fields(r"(S|L) ([^ ]+)", rows[summary + 4])
    _fields(r"=+\[" + cell + r"\]", rows[summary + 5])
    _fields(r"=+ Summary of Errors =+", rows[summary + 6])
    _require(rows[summary + 7] == "Schematic Layout Error Type")
    _fields(r"-+ -+ -+", rows[summary + 8])
    count = "1 -" if side == "S" else "- 1"
    _require(rows[summary + 9 :] == [count + " Unbound Pin"])
    return (pin,)


def _csm_columns(line: str) -> tuple[str, str, str]:
    # A field that fills its column can touch the separator on either side.
    left, right, status = (field.strip() for field in line.split("|"))
    return left, right, status


def _lvs(
    ctx: AssuraReportContext, output: list[str], summary: list[str], detail: list[str]
) -> tuple[str, ...]:
    ref = ctx.profile.schematic
    if ref is None:
        raise ValueError("assura_missing_reference")
    source = f"{ref.top} schematic {ctx.schematic_library}"
    target = f"{ctx.profile.layout_top} layout {ctx.layout_library}"
    return _compare(source, target, output, summary, detail)


def _area_reduction(rows: list[str], value: str) -> None:
    """This dialect prints two input areas and one result with unit multiplicity."""
    (first,) = _fields("1st device: AREA = " + value, rows[1])
    (second,) = _fields("2nd device: AREA = " + value, rows[2])
    (combined,) = _fields("Resulting: AREA = " + value + " m = 1", rows[3])
    a, b = Fraction(first), Fraction(second)
    _require(a > 0 and b > 0 and a + b == Fraction(combined))


def _parallel_reduction(
    rows: list[str], *, area_model: str | None = None, area_limit: int = 0
) -> None:
    """Validate each four-line group without changing the MOS limit."""
    _require(0 < len(rows) <= 4 * (8 + area_limit) and len(rows) % 4 == 0)
    value = r"([0-9]{1,9}(?:\.[0-9]{1,12})?(?:[eE][+-]?[0-9]{1,2})?)"
    mos = areas = 0
    for i in range(0, len(rows), 4):
        if area_model is not None and rows[i] == f"** Parallel {area_model} combined":
            areas += 1
            _require(areas <= area_limit)
            _area_reduction(rows[i : i + 4], value)
            continue
        mos += 1
        _require(mos <= 8 and rows[i] == "** Parallel MOS combined:")
        devices = []
        for offset, prefix in enumerate(("1st device", "2nd device", "Resulting"), 1):
            length, width, mult = _fields(
                prefix + ": L = " + value + " W = " + value + r" m = ([1-9][0-9]?)",
                rows[i + offset],
            )
            _require(Decimal(length) > 0 and Decimal(width) > 0)
            devices.append((Decimal(length), Fraction(width) * int(mult)))
        first, second, combined = devices
        _require(first[0] == second[0] == combined[0] and first[1] + second[1] == combined[1])


def _comparison_status(
    source: str,
    target: str,
    output: list[str],
    summary: list[str],
    detail: list[str],
    *,
    allow_reduced_match: bool = False,
    area_model: str | None = None,
    area_limit: int = 0,
) -> str:
    engine, extract, compare, _ = _termination(output, lvs=True)
    total = _position(output, r"(?i)Total errors\b.*")
    top = _position(output, r"Top cell .+")
    _require(engine < total < extract < top < compare)
    _require(
        output[total] == "Total errors: 0 0" and output[top] == f"Top cell {source} vs {target}"
    )
    phrase = "Schematic and Layout Match"
    result = _position(output, r"(?:Schematic and Layout Match|Compare errors.*)")
    _require(top < result < compare)
    # A reduction can explain a comparison only inside its own top-cell section.
    for i, line in enumerate(output):
        if _REDUCTION.match(line):
            _require(top < i < result)
    if result != top + 1:
        if output[result] == phrase:
            _require(allow_reduced_match is True)
        else:
            _require(_csm_columns(summary[2])[2] == "errors, *")
        _parallel_reduction(
            output[top + 1 : result],
            area_model=area_model if allow_reduced_match and output[result] == phrase else None,
            area_limit=area_limit,
        )
    _check_diagnostics(output, total, result)
    _require(_csm_columns(summary[0]) == ("Schematic", "Layout", "Status"))
    _fields("-+", summary[1])
    row = _csm_columns(summary[2])
    if output[result] == phrase:
        _require(row == (source, target, "matched"))
        _require(summary[3:] == [phrase] and detail == [phrase])
        return "matched"
    _fields(r"Compare errors, please see [^ ]+\.csm and [^ ]+\.cls files\.", output[result])
    _require(row[:2] == (source, target))
    if row[2] == "errors, *":
        _require(len(summary) == 6 and _csm_columns(summary[3]) == ("", "", "fatal pin errs *"))
        _require(summary[4:] == ["Mismatch between Schematic and Layout", "1 cell with errors"])
        return "fatal_pins"
    if row[2] == "errors *":
        _require(summary[3:] == ["Mismatch between Schematic and Layout", "1 cell with errors"])
        return "errors"
    _require(row[2] == "matched, pin errs *")
    _require(
        summary[3:]
        == [
            "Mismatch between Schematic and Layout",
            "1 cell matched with pin errors",
        ]
    )
    return "pins"


def _compare(
    source: str, target: str, output: list[str], summary: list[str], detail: list[str]
) -> tuple[str, ...]:
    status = _comparison_status(source, target, output, summary, detail)
    if status == "matched":
        return ()
    _require(status == "pins")
    return _lvs_detail(detail, source, target)


def parse_assura_reports(
    context: AssuraReportContext, *, stdout: bytes, stderr: bytes, totals: bytes, detail: bytes
) -> AssuraExport:
    """Decode one pinned DRC or LVS pair. Never grant authority or claim a verified run."""
    try:
        ctx = AssuraReportContext.model_validate(context.model_dump())
        if ctx.exit_code or not ctx.completed or type(stderr) is not bytes or stderr:
            raise LayoutRejected("assura_process_unverified")
        _require(not ctx.truncated and ctx.waived == 0)
        drc = ctx.request.kind == "drc"
        output = _lines(stdout, ctx.stdout_sha256)
        summary = _lines(totals, ctx.totals_sha256)
        details = _lines(detail, ctx.detail_sha256, allow_empty=drc)
        markers: tuple[_Violation, ...] = ()
        pins: tuple[str, ...] = ()
        if drc:
            _summary(summary)
            active = _drc_counts(ctx, output)
            target = f"{ctx.profile.layout_top} layout {ctx.layout_library}"
            markers = _markers(active, details, target, ctx.profile.dbu_per_um, ctx.r0_terminal)
        else:
            pins = _lvs(ctx, output, summary, details)
        return AssuraExport(
            request=ctx.request,
            layout_top=ctx.profile.layout_top,
            schematic_top=ctx.profile.schematic.top if ctx.profile.schematic else None,
            dbu_per_um=ctx.profile.dbu_per_um,
            complete=True,
            truncated=False,
            waived=0,
            verdict=("VIOLATIONS" if markers else "CLEAN")
            if drc
            else ("MISMATCH" if pins else "MATCH"),
            counts=(len(markers), 0, 0, len(pins)),
            markers=markers,
            mismatched_nets=(),
            mismatched_devices=(),
            mismatched_pins=pins,
        )
    except LayoutRejected:
        raise
    except (ValueError, IndexError, KeyError, ArithmeticError, TypeError, AttributeError):
        raise LayoutRejected("assura_report_invalid_or_incomplete") from None
