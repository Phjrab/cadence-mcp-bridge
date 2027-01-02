"""Presentation choices made only while preparing a new definition."""

from decimal import Decimal
from typing import Literal

from cadence_mcp_bridge.generic_schematic_display import profile_from_slots
from cadence_mcp_bridge.research_circuit import Circuit, Mos, ResearchCircuit, VoltageSource
from cadence_mcp_bridge.schematic_readability import (
    Side,
    StageSlot,
    SymbolFrame,
    _master,
    prepare_readable_circuit,
    render_routes,
)

type WiringMode = Literal["routed", "label_only"]


class RoutingError(ValueError):
    """Bounded diagnostic for the local planning interfaces."""


def wiring_by_cell(cells: tuple[Circuit, ...]) -> dict[str, WiringMode]:
    return {c.name: "routed" if c.readability else "label_only" for c in cells}


def _automatic(
    cell: Circuit, catalog: dict[str, SymbolFrame], vsin: bool, *, compact_v2: bool
) -> Circuit:
    # Stable slots preserve the original left-to-right order within each row.
    # Put complementary devices with the same drain in corresponding columns.
    rows: dict[int, list[str]] = {}
    for i in cell.instances:
        row = {"pmos": 0, "nmos": 2}.get(i.kind, 1)
        rows.setdefault(row, []).append(i.name)
    devices = {i.name: i for i in cell.instances}
    slots = []
    for row, names in sorted(rows.items()):
        for column, name in enumerate(
            sorted(
                names,
                key=lambda n: (
                    devices[n].connections.get("D", ""),
                    Decimal(devices[n].placement.origin.x),
                    n,
                ),
            )
        ):
            inst = devices[name]
            source: Literal["vdc", "vsin"] | None = None
            if isinstance(inst, VoltageSource) and not inst.pulse:
                source = "vsin" if vsin and Decimal(inst.ac_magnitude_v) else "vdc"
            slot = StageSlot(
                instance=name, group="Stage", row=row, column=column, source_symbol=source
            )
            master = _master(inst, slot)
            frame = catalog.get(master)
            if frame is None or not frame.evidence_sha256:
                raise RoutingError(
                    f"{cell.name}/{name}: measured geometry and digest required for {master}"
                )
            if set(inst.connections) != {pin.terminal for pin in frame.pins}:
                raise RoutingError(
                    f"{cell.name}/{name}: terminal names differ from measured symbol"
                )
            slots.append(slot)
    port_frame = catalog.get("basic/iopin/symbol")
    if cell.ports and (not port_frame or not port_frame.evidence_sha256):
        raise RoutingError(
            f"{cell.name}: measured geometry and digest required for basic/iopin/symbol"
        )
    rails: dict[str, Side] = {}
    for inst in cell.instances:
        if isinstance(inst, Mos) and inst.connections["B"] == inst.connections["S"]:
            rails[inst.connections["S"]] = "top" if inst.kind == "pmos" else "bottom"
    sides: dict[str, Side] = {
        p.name: rails.get(p.net, "right" if p.direction == "output" else "left") for p in cell.ports
    }
    profile = profile_from_slots(
        cell,
        tuple(catalog.values()),
        slots=tuple(slots),
        port_sides=sides,
        port_frame=port_frame,
        mirrored_y=tuple(i.name for i in cell.instances if i.placement.orientation == "MY"),
    )
    if compact_v2:
        # The pinned research renderer supplies v3 contact helpers only when
        # a DUT uses v3. Keep its program unchanged for earlier DUT profiles.
        profile = profile.model_copy(
            update={"schema_version": 2, "passive_values": False, "prefer_direct_wires": False}
        )
    return prepare_readable_circuit(cell, profile)


def plan_new_sheets[T: ResearchCircuit](
    definition: T,
    frames: tuple[SymbolFrame, ...],
    *,
    mode: WiringMode = "routed",
    include_bench: bool = True,
    vsin: bool = False,
    research_writer: bool = False,
) -> T:
    """Keep validation, rehydration and registered program rendering policy-free."""
    catalog = {f.master: f for f in frames}
    if len(catalog) != len(frames):
        raise RoutingError("Duplicate measured master. Supply one frame per symbol.")
    older_dut = research_writer and all(
        c.readability and c.readability.schema_version < 3
        for c in definition.circuits
        if c.name != definition.bench
    )
    cells = []
    for cell in definition.circuits:
        if not include_bench and cell.name == definition.bench:
            cells.append(cell)
            continue
        if mode == "label_only":
            if cell.readability or cell.wires:
                raise RoutingError(
                    "label_only cannot replace an existing display or explicit wires"
                )
            cells.append(cell)
            continue
        try:
            planned = (
                cell
                if cell.readability
                else _automatic(
                    cell, catalog, vsin, compact_v2=older_dut and cell.name == definition.bench
                )
            )
            draw, _ = render_routes(planned)
            if not any(line.startswith("rdWire(") for line in draw):
                raise RoutingError(f"{cell.name}: no drawable conductors")
        except RoutingError:
            raise
        except ValueError as exc:
            # Do not echo a validation dump or input document to the client.
            reason = str(exc).splitlines()[0][:160]
            raise RoutingError(
                f"{cell.name}: {reason}. Review the measured frames or supply readability."
            ) from exc
        cells.append(planned)
    return type(definition).model_validate_json(
        definition.model_copy(update={"circuits": tuple(cells)}).model_dump_json()
    )
