"""A bounded, failure-only reader for reduced-device LVS mismatches."""

from __future__ import annotations

import re
from collections import Counter, deque
from typing import Any

from cadence_mcp_bridge.layout_assura_reports import _NAME, _SEPARATOR, _fields, _require

_COUNT = r"(?:[0-9]{1,6}|-)\*?"
_MODEL = _NAME + r"(?::" + _NAME + r")?"
_CELL = rf"\(({_MODEL})(?:, -)?\) (?:MOS|MosBlk)"
_PIN = rf"(?:{_NAME}|\{{{_NAME}(?: {_NAME})+\}})"
_Row = dict[str, Any]
_Links = dict[str, tuple[str, ...]]


class _Rows:
    def __init__(self, lines: list[str]) -> None:
        self.rows = deque(lines)

    def peek(self) -> str:
        return self.rows[0] if self.rows else ""

    def take(self) -> str:
        _require(bool(self.rows))
        return self.rows.popleft()

    def expect(self, row: str) -> None:
        _require(self.take() == row)

    def match(self, expr: str) -> tuple[str, ...]:
        return _fields(expr, self.take())

    def group(self, key: str, index: int) -> None:
        self.match(rf"(?:= )+\({key} {index}\)")


def _counts(rows: _Rows, stop: str) -> dict[str, list[int]]:
    result: dict[str, list[int]] = {}
    while rows.peek() != stop:
        name, *numbers = rows.match(_CELL + rf" ({_COUNT}) ({_COUNT}) ({_COUNT}) ({_COUNT})")
        _require(name not in result and len(result) < 256)
        result[name] = [int(x.rstrip("*").replace("-", "0")) for x in numbers]
    _require(bool(result))
    return result


def _statistics(rows: _Rows, *, mismatch: bool = True) -> tuple[Counter[str], Counter[str]]:
    columns = "Cell/Device schematic layout schematic layout"
    rows.expect("Reduce Statistics")
    rows.match(r"=+ Original Reduced")
    rows.expect(columns)
    reduction = _counts(rows, "Match Statistics")
    rows.expect("Match Statistics")
    rows.match(r"=+ Total Unmatched")
    rows.expect(columns)
    separator = next((s for s in rows.rows if re.fullmatch(r"-+ -+ -+ -+", s)), "")
    _require(bool(separator))
    matches = _counts(rows, separator)
    rows.expect(separator)
    _require(matches.keys() == reduction.keys())
    for name, (s, layout, us, ul) in matches.items():
        _require(
            reduction[name][2:] == [s, layout]
            and us <= s
            and ul <= layout
            and s - us == layout - ul
        )
    totals = [sum(column) for column in zip(*matches.values(), strict=True)]
    rows.expect("Total " + " ".join(map(str, totals)))
    if mismatch:
        _require(0 < totals[2] <= 128 and 0 < totals[3] <= 128)
    else:
        _require(totals[0] == totals[1] > 0 and totals[2:] == [0, 0])
    a, b = rows.match(r"Match Statistics for Nets ([0-9]{1,6}) ([0-9]{1,6}) 0 0")
    _require(a == b and int(a) > 0)
    return Counter({k: v[2] for k, v in matches.items()}), Counter(
        {k: v[3] for k, v in matches.items()}
    )


def _connections(rows: _Rows, side: str, *, marked: bool) -> tuple[str, ...]:
    pins = []
    while rows.peek().startswith(side + " ") and not rows.peek().startswith(side + " ?"):
        star = r"\*?" if marked else ""
        count, model, pin = rows.match(rf"{side} {star}([1-9][0-9]{{0,4}}) of ({_MODEL}) ({_PIN})")
        pins.append(f"{count} {model} {pin}")
    _require(bool(pins))
    return tuple(sorted(pins))


def _nets(rows: _Rows) -> tuple[_Links, _Links]:
    schematic: _Links = {}
    layout: _Links = {}
    while rows.peek().startswith("= "):
        rows.group("badbind", len(schematic) + 1)
        for title, side, nets in (("Schematic", "S", schematic), ("Layout", "L", layout)):
            (name,) = rows.match(rf"{title} Net: ({_NAME})")
            _require(name not in nets and len(nets) < 256)
            nets[name] = _connections(rows, side, marked=True)
    _require(bool(schematic) and len(schematic) == len(layout))
    return schematic, layout


def _problems(rows: _Rows, side: str, nets: _Links) -> None:
    seen: set[str] = set()
    while rows.peek() == side:
        rows.expect(side)
        names = rows.take().split(" ")
        _require(names.pop(0) == side and bool(names))
        if len(names) > 1:
            rows.expect(f"{side} (total {len(names)}) with:")
        connections = _connections(rows, side, marked=False)
        for ref in names:
            (name,) = _fields(rf"\?({_NAME})", ref)
            _require(name not in seen and nets.get(name) == connections)
            seen.add(name)
    _require(nets.keys() == seen)


def _instances(rows: _Rows, side: str, models: Counter[str]) -> list[_Row]:
    title, key = ("Schematic", "schinst") if side == "S" else ("Layout", "layinst")
    found = []
    seen: set[str] = set()
    for index in range(1, models.total() + 1):
        rows.group(key, index)
        name, device = rows.match(rf"{title} Instance: ({_NAME}) ({_MODEL})")
        _require(name not in seen and models[device] > 0)
        models[device] -= 1
        seen.add(name)
        rows.expect(side + " Pin Net")
        rows.match(rf"{side} -+ -+")
        pins: dict[str, str] = {}
        while rows.peek().startswith(side + " "):
            pin, net = rows.match(rf"{side} ({_NAME}) ({_NAME})")
            _require(pin not in pins and len(pins) < 64)
            pins[pin] = net
        if ":" in device:
            _require(bool(re.fullmatch(_NAME + r":(?:Ser|Par)Mos2#[0-9]+", device)))
            _require(set(pins) == {"IN1", "IN2", "OUT", "OUT2", "TERM4"})
        else:
            _require(set(pins) == {"D", "G", "S", "B"})
        found.append(dict(side=side, instance=name, device=device, pins=pins))
    _require(not +models)
    return found


def grouped_pin(lines: list[str], source: str, target: str) -> tuple[str, str]:
    """A pin-only comparison may also reduce multiple devices to one group."""
    rows = _Rows([line for line in lines if not _SEPARATOR.fullmatch(line)])
    _require(rows.take().lstrip("* ") == f"{source} <vs> {target}")
    _statistics(rows, mismatch=False)
    cell = re.escape(source.split()[0])
    rows.match(r"=+\[" + cell + r"\]")
    rows.match(r"=+ Unbound Pin =+")
    side, pin = rows.match(rf"(S|L) ({_NAME})")
    rows.match(r"=+\[" + cell + r"\]")
    rows.match(r"=+ Summary of Errors =+")
    rows.expect("Schematic Layout Error Type")
    rows.match(r"-+ -+ -+")
    rows.expect(("1 -" if side == "S" else "- 1") + " Unbound Pin")
    _require(not rows.rows)
    return side, pin


def parse(lines: list[str], source: str, target: str) -> dict[str, list[_Row]]:
    """Require a complete paired net/device report. No success path exists here."""
    rows = _Rows([line for line in lines if not _SEPARATOR.fullmatch(line)])
    _require(rows.take().lstrip("* ") == f"{source} <vs> {target}")
    schema, layout = _statistics(rows)
    cell = re.escape(source.split()[0])

    def section(title: str) -> None:
        rows.match(r"=+\[" + cell + r"\]")
        rows.match(r"=+ " + re.escape(title) + r" =+")

    section("Bad Initial Net Bindings (nets don't match)")
    left, right = _nets(rows)
    section("Problem Schematic Nets (no exact match in layout)")
    _problems(rows, "S", left)
    section("Problem Layout Nets (no exact match in schematic)")
    _problems(rows, "L", right)
    section("Unmatched Schematic Instances")
    sch = _instances(rows, "S", schema)
    section("Unmatched Layout Instances")
    lay = _instances(rows, "L", layout)
    section("Summary of Errors")
    rows.expect("Schematic Layout Error Type")
    rows.match(r"-+ -+ -+")
    rows.expect(f"{len(left)} {len(right)} Bad Initial Net Bindings")
    rows.expect(f"{len(sch)} {len(lay)} Unmatched Instances")
    _require(not rows.rows)
    return {
        "net_mismatches": [dict(schematic=a, layout=b) for a, b in zip(left, right, strict=True)],
        "unmatched_instances": sch + lay,
    }
