"""Compare native read-only OA and effective CDF observations with the declared revision."""

from __future__ import annotations

import re
from decimal import Decimal

from cadence_mcp_bridge.generic_schematic_display import prepare_sheet
from cadence_mcp_bridge.operator_locations import design_library_name
from cadence_mcp_bridge.research_circuit import (
    Child,
    Instance,
    Mos,
    ResearchCircuit,
    VoltageSource,
    passive_mapping,
)


def _device(i: Instance, design_library: str | None) -> tuple[str, str, dict[str, str]]:
    if isinstance(i, Child):
        return design_library_name(design_library), i.circuit, {}
    if isinstance(i, Mos):
        g = i.geometry
        if g.generation_observation is None or i.spectre is None:
            raise ValueError("unbound MOS")
        props = dict(
            w=str(g.w.metres()),
            fw=str(g.fw.metres()),
            l=str(g.length.metres()),
            m=str(g.multiplier),
            fingers=str(g.fingers),
            model=i.spectre.model,
            **g.generation_observation.junctions.model_dump(by_alias=True),
        )
        return i.master.library, i.master.cell, props
    if isinstance(i, VoltageSource):
        props = {"vdc": i.dc_v}
        if Decimal(i.ac_magnitude_v):
            props["acm"] = i.ac_magnitude_v
        if Decimal(i.ac_phase_deg):
            props["acp"] = i.ac_phase_deg
        if i.pulse:
            p = i.pulse
            props.update(
                v1=p.low_v,
                v2=p.high_v,
                td=p.delay_s,
                tr=p.rise_s,
                tf=p.fall_s,
                pw=p.width_s,
                per=p.period_s,
            )
        return "analogLib", ("vpulse" if i.pulse else "vdc"), props
    master, _, key, _, _, value = passive_mapping(i)
    return "analogLib", master, {key: value}


def _scalar(token: str) -> Decimal:
    match = re.fullmatch(
        r"([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)([afpnumkKM]?)", token
    )
    if match is None or len(token) > 64:
        raise ValueError("invalid native scalar")
    scale = {"a": -18, "f": -15, "p": -12, "n": -9, "u": -6, "m": -3, "": 0, "k": 3, "K": 3, "M": 6}
    return Decimal(match[1]).scaleb(scale[match[2]])


def expected_rows(
    definition: ResearchCircuit, *, design_library: str | None
) -> dict[tuple[str, ...], tuple[str, ...]]:
    rows: dict[tuple[str, ...], tuple[str, ...]] = {}
    for declared in definition.circuits:
        cell = prepare_sheet(declared).cell
        name = cell.name
        rows["VIEW", name, "schematic"] = ()
        ports = {p.name: p for p in cell.ports}
        for port in cell.ports:
            rows["PORT", name, port.name] = port.direction, port.net
        if cell.symbol is not None:
            rows["VIEW", name, "symbol"] = ()
            for pin in cell.symbol.pins:
                rows["SYMBOL_PIN", name, pin.port] = (
                    ports[pin.port].direction,
                    pin.origin.x,
                    pin.origin.y,
                )
        for inst in cell.instances:
            lib, master, props = _device(inst, design_library)
            at = inst.placement
            rows["INSTANCE", name, inst.name] = (
                lib,
                master,
                "symbol",
                at.orientation,
                at.origin.x,
                at.origin.y,
            )
            for key, value in props.items():
                rows["PROPERTY", name, inst.name, key] = value, value
            for link in inst.links:
                rows["TERMINAL", name, inst.name, link.terminal] = (link.net,)
    return rows


def retained_library(definition: ResearchCircuit, raw: bytes) -> str | None:
    """Recover the original child library from a previously verified, hash-bound frame.

    This is for local journal replay only. It cannot bind a new acquisition.
    The full readback verifier below still checks every row and child master.
    """
    children = {
        (cell.name, instance.name)
        for cell in definition.circuits
        for instance in cell.instances
        if isinstance(instance, Child)
    }
    if not children:
        return None
    observed: set[str] = set()
    for line in raw.decode("ascii").splitlines():
        fields = line.split("|", 4)
        if (
            len(fields) == 5
            and fields[0] == "INSTANCE"
            and (fields[1], fields[2]) in children
        ):
            observed.add(design_library_name(fields[3]))
    if len(observed) != 1:
        raise ValueError("missing or ambiguous retained child library")
    return observed.pop()


def verify_readback(
    definition: ResearchCircuit, operation_id: str, raw: bytes, *, design_library: str | None
) -> None:
    lines = raw.decode("ascii").splitlines()
    if len(lines) < 3 or lines[0] != "GENERIC_READBACK|" + operation_id or lines[-1] != "COMPLETE":
        raise ValueError("incomplete native OA readback")
    remaining = expected_rows(definition, design_library=design_library)
    for line in lines[1:-1]:
        fields = tuple(line.split("|"))
        tag = fields[0]
        count = 4 if tag in ("PROPERTY", "TERMINAL") else 3
        key = fields[:count]
        target = remaining.pop(key, None)
        observed = fields[count:]
        if target is None or len(target) != len(observed):
            raise ValueError(f"unexpected or duplicate native row {key}")
        for index, (actual, expected) in enumerate(zip(observed, target, strict=True)):
            numeric = (
                (tag == "PROPERTY" and key[-1] != "model")
                or (tag == "INSTANCE" and index >= 4)
                or (tag == "SYMBOL_PIN" and index >= 1)
            )
            same = _scalar(actual) == _scalar(expected) if numeric else actual == expected
            if not same:
                raise ValueError(f"native OA or effective CDF differs at {key}")
    if remaining:
        raise ValueError(f"missing native OA observation {next(iter(remaining))}")
