"""Host-only redraw. Never substitute these symbols or connections for an OA plan."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from decimal import Decimal, localcontext
from hashlib import sha256
from typing import Literal

from pydantic import BaseModel, Field, PrivateAttr

from cadence_mcp_bridge.research_circuit import Master, MosGeometry, Name, Numeric
from cadence_mcp_bridge.schematic_placement import width as advance
from cadence_mcp_bridge.schematic_readability import (
    XY,
    Annotation,
    Box,
    Drawing,
    Focus,
    Label,
    Readability,
    Segment,
    StageSlot,
    _bounds,
    _expanded,
    _route_leads,
    _segment_box,
)
from cadence_mcp_bridge.schematic_readability_checks import check_preview_geometry
from cadence_mcp_bridge.variable_contracts import Digest

CLEARANCE = 15
HEIGHT = 16
GATE = 72
PIN = 44
ROW = 208
MOS = {"nmos", "pmos"}
PASSIVE = {"resistor", "capacitor"}


# This read-only projection accepts incomplete links so that a redraw can report
# them. The native Circuit validator still requires every terminal and net.
class Connection(BaseModel):
    terminal: Name
    net: Name | None = None


class Part(BaseModel):
    name: Name
    kind: Name
    links: tuple[Connection, ...] = Field(default=(), max_length=64)
    geometry: MosGeometry | None = None
    master: Master | None = None
    resistance_ohm: Numeric | None = None
    capacitance_f: Numeric | None = None
    dc_a: Numeric | None = None
    branch_current_a: Numeric | None = None

    def signature(self) -> tuple[object, ...]:
        geometry = self.geometry
        return (
            self.kind,
            self.master,
            self.resistance_ohm,
            self.capacitance_f,
            self.dc_a,
            self.branch_current_a,
            (
                geometry.w.metres(),
                geometry.length.metres(),
                geometry.fw.metres(),
                geometry.width_meaning,
                geometry.multiplier,
                geometry.fingers,
            )
            if geometry
            else None,
            sorted((link.terminal, link.net or "") for link in self.links),
        )


class Port(BaseModel):
    name: Name
    net: Name | None = None
    direction: Literal["input", "output", "inputOutput"]


class Sheet(BaseModel):
    _digest: str = PrivateAttr()
    name: Name
    nets: tuple[Name, ...] = Field(max_length=256)
    instances: tuple[Part, ...] = Field(min_length=1, max_length=128)
    ports: tuple[Port, ...] = Field(default=(), max_length=64)
    readability: Readability | None = None


def read_sheet(raw: bytes, cell: str | None) -> Sheet:
    data = json.loads(raw)
    data = data.get("definition", data)
    if "circuits" in data:
        name = cell or data.get("dut")
        matches = [c for c in data["circuits"] if c["name"] == name]
        if len(matches) != 1:
            raise ValueError("select one definition cell")
        data = matches[0]
    elif cell and data["name"] != cell:
        raise ValueError("cell is absent from the definition")
    sheet = Sheet.model_validate_json(json.dumps(data))
    for names in (sheet.nets, [p.name for p in sheet.ports], [i.name for i in sheet.instances]):
        if len(set(names)) != len(names):
            raise ValueError("ambiguous definition names")
    sheet._digest = sha256(raw).hexdigest()
    return sheet


class DocumentationDrawing(Drawing):
    definition_sha256: Digest
    rails: dict[str, int]
    changed: tuple[str, ...]
    compensation: tuple[str, ...]
    input_nets: tuple[str, ...]
    caption: str
    unverified: tuple[str, ...]


def _quantity(raw: str, unit: str) -> str:
    value = Decimal(raw)
    exponent = value.adjusted() // 3 * 3
    prefixes = {
        -18: "a",
        -15: "f",
        -12: "p",
        -9: "n",
        -6: "µ",
        -3: "m",
        0: "",
        3: "k",
        6: "M",
        9: "G",
        12: "T",
    }
    if exponent not in prefixes:
        return f"{value:.2e} {unit}"
    rounded = format(value.scaleb(-exponent), ".2f").rstrip("0").rstrip(".")
    return f"{rounded} {prefixes[exponent]}{unit}"


def _notes(part: Part) -> list[str]:
    notes = [part.name]
    if part.kind in MOS and (g := part.geometry):
        with localcontext() as ctx:
            ctx.prec = 128
            notes.append(f"W/L {g.w.metres().scaleb(6):.2f}/{g.length.metres().scaleb(6):.2f} µm")
    if part.kind == "resistor" and part.resistance_ohm:
        notes.append(_quantity(part.resistance_ohm, "Ω"))
    if part.kind == "capacitor" and part.capacitance_f:
        notes.append(_quantity(part.capacitance_f, "F"))
    current = part.dc_a if part.kind == "current" else part.branch_current_a
    if current is not None:
        notes.append(_quantity(current, "A"))
    return notes


def value_table(sheet: Sheet) -> dict[str, object]:
    """Retain exact decimal strings and their source locations outside the SVG."""
    return {
        "definition_sha256": sheet._digest,
        "cell": sheet.name,
        "values": [
            {
                "source": f"instances[{index}]",
                **part.model_dump(
                    mode="json",
                    exclude_none=True,
                    exclude={
                        "links": True,
                        "master": True,
                        "geometry": {"generation_observation"},
                    },
                ),
            }
            for index, part in enumerate(sheet.instances)
        ],
    }


def _resolve(sheet: Sheet, unverified: list[str]) -> dict[str, dict[str, str]]:
    links: dict[str, dict[str, str]] = {}
    for part in sheet.instances:
        if part.kind not in MOS | PASSIVE | {"current"}:
            unverified.append(f"{part.name} ({part.kind})")
            unverified.extend(f"{part.name}.{link.terminal}" for link in part.links)
            continue
        expected = ("D", "G", "S", "B") if part.kind in MOS else ("PLUS", "MINUS")
        links[part.name] = {}
        for terminal in sorted(set(expected) | {link.terminal for link in part.links}):
            nets = [link.net for link in part.links if link.terminal == terminal]
            if terminal in expected and len(nets) == 1 and nets[0] and nets[0] in sheet.nets:
                links[part.name][terminal] = nets[0]
            else:
                unverified.append(f"{part.name}.{terminal}")
    # A lone terminal has no declared peer. A rail name alone is insufficient.
    counts = Counter(net for pins in links.values() for net in pins.values())
    counts.update(p.net for p in sheet.ports if p.net)
    for name, pins in links.items():
        for terminal, net in list(pins.items()):
            if counts[net] == 1:
                unverified.append(f"{name}.{terminal}")
                del pins[terminal]
    return links


def check_documentation_links(sheet: Sheet, drawing: DocumentationDrawing) -> None:
    """Trace every declared, supported pin through the serialized drawing."""
    links = _resolve(sheet, [])
    if drawing.origins.keys() != links.keys():
        raise ValueError("documentation device set differs from the definition")
    graph: dict[str, dict[XY, set[XY]]] = defaultdict(lambda: defaultdict(set))
    owners: dict[XY, str] = {}
    for s in drawing.segments:
        for point, peer in ((s.start, s.stop), (s.stop, s.start)):
            if owners.setdefault(point, s.net) != s.net:
                raise ValueError("different documentation nets share an endpoint")
            graph[s.net][point].add(peer)
    named: dict[str, set[XY]] = defaultdict(set)
    for label in drawing.labels:
        if label.segment not in drawing.segments or label.at != label.segment.stop:
            raise ValueError("detached documentation net tag")
        named[label.segment.net].add(label.at)
    for port in sheet.ports:
        if port.name in drawing.ports and port.net:
            point = drawing.ports[port.name]
            if owners.get(point) != port.net:
                raise ValueError(f"disconnected documentation port {port.name}")
            named[port.net].add(point)
    for net, y in drawing.rails.items():
        rail = {p for p in graph[net] if p[1] == y}
        if len(rail) < 2:
            raise ValueError("disconnected documentation rail")
        named[net].update(rail)
    for part in sheet.instances:
        if part.name not in links:
            continue
        x, y = drawing.origins[part.name]
        sign = 1 if part.kind == "pmos" else -1
        gate = GATE if drawing.orientations[part.name] == "MY" else -GATE
        pins = (
            {"S": (x, y + sign * PIN), "D": (x, y - sign * PIN), "G": (x + gate, y)}
            if part.kind in MOS
            else {"PLUS": (x, y + PIN), "MINUS": (x, y - PIN)}
        )
        for terminal, point in pins.items():
            if owners.get(point) != links[part.name].get(terminal):
                raise ValueError(f"documentation terminal mismatch at {part.name}.{terminal}")
    # Crossings are interior points. Only explicit tags, named ports and rails
    # may connect separate components of one displayed net.
    for net, adjacent in graph.items():
        remaining = set(adjacent)
        while remaining:
            stack = [next(iter(remaining))]
            component = set()
            while stack:
                point = stack.pop()
                if point in remaining:
                    remaining.remove(point)
                    component.add(point)
                    stack.extend(adjacent[point])
            if len(component) < len(adjacent) and component.isdisjoint(named[net]):
                raise ValueError(f"unlabelled disconnected documentation branch on {net}")


def _arrange(
    profile: Readability,
    slots: dict[str, StageSlot],
    parts: dict[str, Part],
    links: dict[str, dict[str, str]],
    gates: dict[str, list[str]],
    pitch: int,
) -> tuple[dict[str, XY], set[str], set[str]]:
    """Use the profile's branch columns and role rows independently of symbol geometry."""
    origins = {n: (s.column * pitch, -s.row * ROW) for n, s in slots.items() if n in links}
    # A common-source pair identifies the midpoint even with unequal branch spacing.
    for name, pins in links.items():
        if slots[name].group.lower() == "tail":
            net = pins.get("D") or pins.get("PLUS")
            pair = [origins[n] for n, p in links.items() if net and p.get("S") == net]
            if len(pair) == 2:
                origins[name] = ((pair[0][0] + pair[1][0]) // 2, min(p[1] for p in pair) - ROW)
    # Keep the return branch below the forward signal path. Only the profile
    # can identify a feedback element or a compensation component.
    feedback = [n for n in origins if slots[n].group.lower() == "feedback"]
    if feedback:
        base = min((y for n, (_, y) in origins.items() if n not in feedback), default=0)
        offset = max(0, max(origins[n][1] for n in feedback) - base + ROW)
        for n in feedback:
            x, y = origins[n]
            origins[n] = (x, y - offset)
    if len(set(origins.values())) != len(origins):
        raise ValueError("overlapping documentation symbols")
    mirrored = set(profile.mirrored_y)
    distant: set[str] = set()
    for names in gates.values():
        ordered = sorted(names, key=lambda n: origins[n])
        if len(ordered) < 2:
            continue
        if len(ordered) == 2:
            (x1, y1), (x2, y2) = (origins[n] for n in ordered)
            if x1 == x2 and y2 - y1 == ROW:
                continue
        distant.update(ordered)
        for first, second in zip(ordered, ordered[1:], strict=False):
            x, y = origins[first]
            if origins[second] == (x + pitch, y) and parts[first].kind == parts[second].kind:
                mirrored.add(first)
                mirrored.discard(second)
                distant.difference_update((first, second))
                break

    return origins, mirrored, distant


def plan_documentation(
    sheet: Sheet,
    profile: Readability,
    reference: Sheet | None = None,
) -> DocumentationDrawing:
    slots = {slot.instance: slot for slot in profile.slots}
    parts = {i.name: i for i in sheet.instances}
    if (
        set(slots) != set(parts)
        or len(slots) != len(profile.slots)
        or len({(s.column, s.row) for s in slots.values()}) != len(slots)
    ):
        raise ValueError("one distinct display slot required for each instance")
    prior = {i.name: i.signature() for i in reference.instances} if reference else {}
    changed = tuple(n for n, i in parts.items() if reference and prior.get(n) != i.signature())
    unverified: list[str] = []
    links = _resolve(sheet, unverified)
    notes = {n: _notes(parts[n]) for n in links}
    label_width = max(
        (advance(profile, t, HEIGHT) for lines in notes.values() for t in lines), default=0
    )
    tag_width = max((advance(profile, t, HEIGHT) for t in sheet.nets), default=0)
    # Outward-facing inputs reserve two value lanes between the channels.
    pitch = max(320, label_width + tag_width + GATE + 108, 2 * (label_width + 32 + CLEARANCE))
    bodies: dict[str, list[str]] = defaultdict(list)
    gates: dict[str, list[str]] = defaultdict(list)
    for name, pins in links.items():
        if "B" in pins:
            bodies[pins["B"]].append(name)
        if "G" in pins:
            gates[pins["G"]].append(name)
    origins, mirrored, distant = _arrange(profile, slots, parts, links, gates, pitch)
    obstacles: list[Box] = []
    annotations: list[Annotation] = []
    labels: list[Label] = []
    leads: dict[str, list[tuple[XY, XY]]] = defaultdict(list)
    isolated: list[Segment] = []
    ports: dict[str, XY] = {}
    inputs = {p.net for p in sheet.ports if p.direction == "input" and p.net}
    tagged = {pins["G"] for n, pins in links.items() if n in distant}
    for n, pins in links.items():
        if (
            "G" in pins
            and len(gates[pins["G"]]) == 1
            and (pins["G"] in inputs or "bias" in pins["G"].lower())
        ):
            distant.add(n)
            tagged.add(pins["G"])

    def reserve(note: Annotation | Label) -> None:
        obstacles.append(_expanded(note.bounds, CLEARANCE - 1))
        if isinstance(note, Annotation):
            annotations.append(note)
        else:
            labels.append(note)

    def tag(segment: Segment, right: bool) -> None:
        x, y = segment.stop
        width = advance(profile, segment.net, HEIGHT)
        left = x + CLEARANCE if right else x - CLEARANCE - width
        reserve(
            Label(
                segment=segment,
                at=(x, y),
                bounds=(left, y - 10, left + width, y + 10),
                justify="lowerLeft" if right else "lowerRight",
            )
        )

    for n, (x, y) in origins.items():
        part = parts[n]
        mos = part.kind in MOS
        side = 1 if n in mirrored else -1
        obstacles.append(
            (
                x - GATE if mos and side < 0 else x - 18,
                y - PIN,
                x + GATE if mos and side > 0 else x + 18,
                y + PIN,
            )
        )
        for k, text in enumerate(notes[n]):
            width = advance(profile, text, HEIGHT)
            a = x - 32 - width if mos and side == 1 else x + 32
            b = y + len(notes[n]) * 13 - 23 - 26 * k
            reserve(
                Annotation(
                    role="instance"
                    if k == 0
                    else "dimensions"
                    if mos and k == 1 and part.geometry
                    else "value",
                    name=n,
                    text=text,
                    at=(a, b),
                    bounds=(a, b, a + width, b + 20),
                    height=HEIGHT,
                )
            )
        upper_pin, lower_pin = (
            (("S", "D") if part.kind == "pmos" else ("D", "S")) if mos else ("PLUS", "MINUS")
        )
        for terminal, sign in ((upper_pin, 1), (lower_pin, -1)):
            if net := links[n].get(terminal):
                leads[net].append(((x, y + sign * PIN), (x, y + sign * (PIN + 24))))
        if mos and (net := links[n].get("G")):
            gate = (x + side * GATE, y)
            end = (x + side * (GATE + 24), y)
            if n in distant:
                segment = Segment(net=net, start=gate, stop=end)
                isolated.append(segment)
                obstacles.append(_segment_box(gate, end))
                tag(segment, side > 0)
            else:
                leads[net].append((gate, end))

    # Only attach rails to visible declared terminals. A body-only supply stays
    # in the caption. Never give a passive or a switch an implied rail tie.
    left, bottom, right, top = _bounds(obstacles or [(0, 0, 0, 0)], 60)
    if len({pos[0] for pos in origins.values()}) == 1:
        center = next(iter(origins.values()))[0]
        half = max(center - left, right - center)
        left, right = center - half, center + half
    rails: dict[str, int] = {}
    for net in leads:
        if net.lower() == "vdd":
            rails[net] = top + 28
            top += 48
        elif net.lower() in {"vss", "gnd!"}:
            rails[net] = bottom - 28
            bottom -= 48
    buses = {net: ((left, y), (right, y)) for net, y in rails.items()}
    for net, y in rails.items():
        width = advance(profile, net, HEIGHT)
        reserve(
            Annotation(
                role="port",
                name=net,
                at=(left - width - 18, y - 10),
                height=HEIGHT,
                bounds=(left - width - 18, y - 10, left - 18, y + 10),
            )
        )

    named: set[str] = set()
    for port in sheet.ports:
        net = port.net
        if (
            not net
            or net not in sheet.nets
            or (net not in leads and net not in tagged and net not in bodies)
        ):
            unverified.append(port.name)
            continue
        if net in rails or net not in leads:
            continue
        on_right = port.direction == "output" or (
            port.direction == "inputOutput" and profile.port_sides.get(port.name) == "right"
        )
        x = right if on_right else left
        # Put outputs on the inter-row channel, clear of the device name lane.
        ys = [p[1] for _, p in leads[net]]
        y = (min(ys) + max(ys)) // 2
        if net in gates and any(links[n].get("D") == net for n in gates[net]):
            y = max(ys)
        if len(ys) > 2 and len(set(ys)) == 2:
            y = max(ys, key=ys.count)
        if on_right and len(ys) == 1 and sum(p.direction == "output" for p in sheet.ports) > 1:
            y += 32
        while any(px == x and abs(py - y) < 48 for px, py in ports.values()):
            y -= 48
        ports[port.name] = (x, y)
        end_x = x - 24 if on_right else x + 24
        if not on_right and len(gates.get(net, [])) == len(ys) == 2 and len(origins) == 2:
            # Align both branches of an adjacent input pair at the same T.
            tips = {end[0] for _, end in leads[net]}
            if len(tips) == 1 and not mirrored.intersection(gates[net]):
                end_x = min(tips)
        leads[net].append(((x, y), (end_x, y)))
        text = port.name if port.name == net else f"{port.name} ({net})"
        width = advance(profile, text, HEIGHT)
        a = x + 18 if on_right else x - 18 - width
        reserve(
            Annotation(
                role="port",
                name=net,
                text=text,
                at=(a, y - 10),
                height=HEIGHT,
                bounds=(a, y - 10, a + width, y + 10),
            )
        )
        named.add(net)
    for net in sorted(tagged - named - rails.keys()):
        if leads.get(net):
            # Name the driving island too. The distant gates carry the same tag.
            start, end = leads[net][0]
            tag(Segment(net=net, start=start, stop=end), True)
    segments, crossings, junctions = _route_leads(
        leads,
        obstacles,
        CLEARANCE,
        (),
        True,
        {},
        {},
        defaultdict(list),
        buses,
    )
    segments.extend(isolated)
    whole = _bounds(
        obstacles + [_segment_box(s.start, s.stop) for s in segments] or [(0, 0, 0, 0)], 14
    )
    caption = f"Connections declared for {sheet.name}."
    if bodies:
        caption += (
            " Body ties connect "
            + ", ".join(f"{'/'.join(names)} to {net}" for net, names in bodies.items())
            + "."
        )
    drawing = DocumentationDrawing(
        definition_sha256=sheet._digest,
        semantic_sha256=sha256(sheet.model_dump_json(exclude={"readability"}).encode()).hexdigest(),
        origins=origins,
        ports=ports,
        segments=tuple(segments),
        labels=tuple(labels),
        crossings=tuple(sorted(crossings)),
        junctions=tuple(junctions),
        annotations=tuple(annotations),
        rails=rails,
        changed=changed,
        compensation=tuple(
            n
            for n in links
            if parts[n].kind in PASSIVE and slots[n].group.lower() == "compensation"
        ),
        input_nets=tuple(sorted(inputs | {net for net in gates if "bias" in net.lower()})),
        orientations={n: "MY" if n in mirrored else "R0" for n in origins},
        overview=Focus(name="overview", bounds=whole, pixels_per_tick=1),
        details=(),
        screen_fit=True,
        caption=caption,
        unverified=tuple(unverified),
    )
    check_preview_geometry(drawing, CLEARANCE)
    check_documentation_links(sheet, drawing)
    return drawing
