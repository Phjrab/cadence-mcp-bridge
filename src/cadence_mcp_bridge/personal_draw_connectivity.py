"""Electrical review of a structurally validated draw expansion in integer DBU.

Only the registered access boxes, metal segments and via landings conduct.
External pin labels cannot bridge an open. Spacing is the maximum of the two
edge gaps, including across layers for clock and sensitive signals. No native
observation or process verification is performed here.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import chain

from .personal_draw_data import (
    check_rectangle_limit,
    enclosure_layers,
    substrate_contact,
    transform,
)
from .personal_registration import Data, Refused, require

type Box = tuple[int, int, int, int]
_LIMIT = 100_000_000
_FAR = 2 * _LIMIT + 1


def _inside(a: Box, b: Box) -> bool:
    return a[0] <= b[0] < b[2] <= a[2] and a[1] <= b[1] < b[3] <= a[3]


def _box(raw: list[int], spec: Data) -> Box:
    grid = spec["grid"]
    require(
        type(raw) is list
        and len(raw) == 4
        and all(type(n) is int and abs(n) <= _LIMIT and n % grid == 0 for n in raw),
        "draw_wiring_box",
    )
    box = raw[0], raw[1], raw[2], raw[3]
    require(_inside(spec["outline"], box), "draw_wiring_box")
    return box


def _gap(a: Box, b: Box) -> int:
    return max(a[0] - b[2], b[0] - a[2], a[1] - b[3], b[1] - a[3])


def _touch(a: Box, b: Box) -> bool:
    # Positive area or a shared edge. A common corner cannot carry a net.
    dx, dy = max(a[0] - b[2], b[0] - a[2]), max(a[1] - b[3], b[1] - a[3])
    return max(dx, dy) <= 0 and min(dx, dy) < 0


def _bounds(a: Box, b: Box) -> Box:
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


class _Index:
    """Balanced rectangle index. Remove each reached conductor once during a flood."""

    def __init__(self, rows: list[tuple[int, Box]]) -> None:
        self.first, self.box = rows[0]
        self.children: tuple[_Index, _Index] | None = None
        if len(rows) > 1:
            for _, box in rows[1:]:
                self.box = _bounds(self.box, box)
            axis = int(self.box[3] - self.box[1] > self.box[2] - self.box[0])
            rows.sort(key=lambda item: item[1][axis] + item[1][axis + 2])
            mid = len(rows) // 2
            self.children = _Index(rows[:mid]), _Index(rows[mid:])

    def consume(self, box: Box, found: list[int]) -> _Index | None:
        if not _touch(box, self.box):
            return self
        if self.children is None:
            found.append(self.first)
            return None
        a = self.children[0].consume(box, found)
        b = self.children[1].consume(box, found)
        if a is None:
            return b
        if b is None:
            return a
        self.children = a, b
        self.first, self.box = a.first, _bounds(a.box, b.box)
        return self

    def nearest(self, box: Box, limit: int) -> int:
        """Return the nearest nonnegative clearance capped at the supplied limit."""
        gap = _gap(box, self.box)
        if limit == 0 or gap >= limit:
            return limit
        if self.children is None:
            return max(gap, 0)
        a, b = self.children
        if _gap(box, a.box) > _gap(box, b.box):
            a, b = b, a
        return b.nearest(box, a.nearest(box, limit))


def check_terminal_metal(member: Data) -> None:
    """Each local conductor must reach its own real contact on the same layer."""
    seeds: dict[tuple[str, str], list[Box]] = defaultdict(list)
    copper: dict[tuple[str, str], list[Box]] = defaultdict(list)
    for row in member["access"]:
        x, y, u, v = row["box"]
        seeds[row["terminal"], row["layer"]].append((x, y, u, v))
    for row in member["terminal_metal"]:
        x, y, u, v = row["box"]
        copper[row["terminal"], row["layer"]].append((x, y, u, v))
    for key, shapes in copper.items():
        by_id = list(dict.fromkeys(shapes))
        tree: _Index | None = _Index(list(enumerate(by_id)))
        reached: list[int] = []
        for window in seeds[key]:
            if tree is not None:
                tree = tree.consume(window, reached)
        for i in reached:
            if tree is not None:
                tree = tree.consume(by_id[i], reached)
        require(tree is None, "draw_terminal_metal")


def _area(boxes: list[Box]) -> int:
    """Exact union area with compressed coordinates and a covered-length tree."""
    if len(boxes) < 2:
        if not boxes:
            return 0
        x, y, u, v = boxes[0]
        return (u - x) * (v - y)
    ys = sorted({y for box in boxes for y in (box[1], box[3])})
    index = {y: i for i, y in enumerate(ys)}
    count = [0] * (4 * len(ys))
    length = [0] * len(count)

    def update(i: int, lo: int, hi: int, start: int, end: int, delta: int) -> None:
        if start <= lo and hi <= end:
            count[i] += delta
        else:
            mid = (lo + hi) // 2
            if start < mid:
                update(i * 2, lo, mid, start, end, delta)
            if mid < end:
                update(i * 2 + 1, mid, hi, start, end, delta)
        if count[i]:
            length[i] = ys[hi] - ys[lo]
        elif hi == lo + 1:
            length[i] = 0
        else:
            length[i] = length[i * 2] + length[i * 2 + 1]

    events = sorted(
        (edge, index[y], index[v], sign) for x, y, u, v in boxes for edge, sign in ((x, 1), (u, -1))
    )
    total, previous = 0, events[0][0]
    for edge, start, end, sign in events:
        total += (edge - previous) * length[1]
        update(1, 0, len(ys) - 1, start, end, sign)
        previous = edge
    return total


@dataclass(frozen=True, slots=True)
class _Metal:
    net: str
    layer: str
    box: Box


@dataclass
class _Board:
    metal: list[_Metal] = field(default_factory=list)
    terminals: dict[tuple[str, str], list[int]] = field(default_factory=dict)
    vias: list[tuple[int, int]] = field(default_factory=list)
    cuts: dict[str, list[tuple[Box, int]]] = field(default_factory=dict)
    masks: dict[str, list[tuple[Box, int]]] = field(default_factory=dict)
    blocked: dict[str, list[Box]] = field(default_factory=dict)
    internal: list[_Metal] = field(default_factory=list)
    wires: int = 0
    centerline: int = 0
    substrate: tuple[str, str] | None = None
    substrate_top: int | None = None

    def add(self, spec: Data, row: Data, box: Box) -> int:
        layer, net = row["layer"], row["net"]
        require(layer in spec["layers"] and net in spec["nets"], "draw_wiring_binding")
        width = spec["layers"][layer]["width"]
        require(
            type(width) is int and 0 < width <= min(box[2] - box[0], box[3] - box[1]),
            "draw_metal_width",
        )
        self.metal.append(_Metal(net, layer, box))
        return len(self.metal) - 1


def _fixed(spec: Data, placed: list[Data], board: _Board) -> None:
    sources = spec["instances"]
    require(
        len(placed) == len(sources) <= 512 and {p["id"] for p in placed} == sources.keys(),
        "draw_instance_inventory",
    )
    fixed_layers = set(spec["layers"]) | {v["cut_layer"] for v in spec["vias"].values()}
    fixed_layers.update(enclosure_layers(spec))
    remaining = 8192
    for pose in placed:
        name, at, orientation = pose["id"], pose["at"], pose["orientation"]
        member = sources[name]
        require(orientation in member["orientations"], "draw_orientation")
        leads = member.get("terminal_metal", [])
        remaining -= len(member["access"]) + len(member["blockages"]) + len(leads)
        require(remaining >= 0, "draw_wiring_limit")
        for row in member["access"]:
            box = _box(transform(row["box"], at, orientation), spec)
            site = board.add(spec, row, box)
            contacts = board.terminals.setdefault((name, row["terminal"]), [])
            require(
                not contacts or board.metal[contacts[0]].net == row["net"],
                "draw_terminal_net",
            )
            contacts.append(site)
        if leads:
            check_terminal_metal(member)
            for row in leads:
                sites = board.terminals[name, row["terminal"]]
                net = board.metal[sites[0]].net
                box = _box(transform(row["box"], at, orientation), spec)
                board.internal.append(_Metal(net, row["layer"], box))
        for row in member["blockages"]:
            layer = row["layer"]
            require(layer in fixed_layers, "draw_blockage_layer")
            box = _box(transform(row["box"], at, orientation), spec)
            board.blocked.setdefault(layer, []).append(box)


def _substrate_landing(
    board: _Board, bottom: Data, top: Data, cut: Data, a: Box, b: Box, masks: list[Box]
) -> None:
    stem = f"V{len(board.vias)}_"
    require(
        board.substrate_top is None
        and masks
        and bottom["id"] == stem + "bottom"
        and top["id"] == stem + "top"
        and cut["id"] == stem + "cut",
        "draw_substrate_template",
    )
    # All wires precede the stacks. No fixed terminal or earlier stack may use
    # this dedicated net, so neither a label nor a second pad can be its wire.
    runs = [m for m in board.metal if m.net == cut["net"]]
    lower = [m.box for m in runs if m.layer == bottom["layer"]]
    require(
        len(lower) == 1
        and _inside(lower[0], a)
        and all(_inside(mask, lower[0]) for mask in masks)
        and any(m.layer == top["layer"] and _inside(m.box, b) for m in runs),
        "draw_substrate_landing",
    )


def _via(spec: Data, board: _Board, bottom: Data, top: Data, cut: Data, masks: list[Data]) -> None:
    require(
        (bottom["kind"], top["kind"], cut["kind"]) == ("bottom", "top", "cut")
        and bottom["net"] == top["net"] == cut["net"]
        and bottom["layer"] != top["layer"]
        and cut["layer"] not in spec["layers"],
        "draw_via_binding",
    )
    a, b, c = (_box(row["box"], spec) for row in (bottom, top, cut))
    require(_inside(a, c) and _inside(b, c), "draw_via_enclosure")
    boxes = [_box(row["box"], spec) for row in masks]
    for j, (row, box) in enumerate(zip(masks, boxes, strict=True)):
        require(
            row["id"] == f"V{len(board.vias)}_enclosure{j}"
            and row["net"] == cut["net"]
            and spec["nets"][row["net"]] == "ground"
            and row["layer"] not in spec["layers"]
            and _inside(box, a),
            "draw_mask_binding",
        )
    # Every box, including all masks in registration order, must be one
    # translation of the same stack with unambiguous per-layer spacings.
    spaces: set[tuple[int, ...]] = set()
    dedicated = board.substrate is not None and board.substrate[0] == cut["net"]
    matches: list[str] = []
    for key, rule in spec["vias"].items():
        if (rule["lower"], rule["upper"], rule["cut_layer"]) != (
            bottom["layer"],
            top["layer"],
            cut["layer"],
        ):
            continue
        x, y = c[0] - rule["cut"][0], c[1] - rule["cut"][1]
        if x % spec["grid"] or y % spec["grid"] or max(abs(x), abs(y)) > _LIMIT:
            continue
        registered = rule.get("enclosures", [])
        if len(registered) != len(masks):
            continue
        # Only for alias detection, align the two distinct mask layers of a
        # competing template. Keep the selected template and observed rows ordered.
        if (
            dedicated
            and board.substrate != (cut["net"], key)
            and len(masks) == 2
            and registered[0]["layer"] != masks[0]["layer"]
        ):
            registered = registered[::-1]
        if any(
            (r["layer"], r["net"]) != (m["layer"], m["net"])
            for r, m in zip(registered, masks, strict=True)
        ):
            continue
        pairs = [(rule["bottom"], a), (rule["top"], b), (rule["cut"], c)]
        pairs.extend((r["box"], box) for r, box in zip(registered, boxes, strict=True))
        if all(
            (local[0] + x, local[1] + y, local[2] + x, local[3] + y) == world
            for local, world in pairs
        ):
            require(type(rule["space"]) is int and rule["space"] >= 0, "draw_via_spacing")
            gaps = tuple(r["space"] for r in registered)
            require(all(type(n) is int and n > 0 for n in gaps), "draw_mask_spacing")
            spaces.add((rule["space"], *gaps))
            if dedicated:
                matches.append(key)
    require(len(spaces) == 1, "draw_via_template")
    if dedicated:
        require(
            board.substrate is not None and matches == [board.substrate[1]],
            "draw_substrate_template",
        )
        _substrate_landing(board, bottom, top, cut, a, b, boxes)
    board.vias.append((board.add(spec, bottom, a), board.add(spec, top, b)))
    if dedicated:
        board.substrate_top = board.vias[-1][1]
    cut_gap, *mask_gaps = spaces.pop()
    board.cuts.setdefault(cut["layer"], []).append((c, cut_gap))
    for row, box, gap in zip(masks, boxes, mask_gaps, strict=True):
        board.masks.setdefault(row["layer"], []).append((box, gap))


def _drawn(spec: Data, rows: list[Data], board: _Board) -> None:
    check_rectangle_limit(rows, "draw_wiring_limit")
    require(len({row["id"] for row in rows}) == len(rows), "draw_duplicate_rectangle")
    while board.wires < len(rows) and rows[board.wires]["kind"] == "wire":
        row = rows[board.wires]
        box = _box(row["box"], spec)
        board.add(spec, row, box)
        dx, dy = box[2] - box[0], box[3] - box[1]
        require(dx != dy and min(dx, dy) % (2 * spec["grid"]) == 0, "draw_wire_geometry")
        board.centerline += abs(dx - dy)
        board.wires += 1
    require(board.wires <= 4096, "draw_via_inventory")
    i = board.wires
    while i < len(rows):
        require(len(board.vias) < 1024 and i + 3 <= len(rows), "draw_via_inventory")
        end = i + 3
        while end < len(rows) and rows[end]["kind"] == "enclosure":
            require(end < i + 5, "draw_via_inventory")
            end += 1
        _via(spec, board, rows[i], rows[i + 1], rows[i + 2], rows[i + 3 : end])
        i = end


def _spacing(
    layers: dict[str, list[tuple[Box, int]]], blocked: dict[str, _Index], reason: str
) -> None:
    for layer, shapes in layers.items():
        shapes.sort()
        largest = max(space for _, space in shapes)
        for i, (box, space) in enumerate(shapes):
            if layer in blocked:
                limit = max(space, 1)
                require(blocked[layer].nearest(box, limit) == limit, "draw_blockage")
            for j in range(i + 1, len(shapes)):
                other, gap = shapes[j]
                if other[0] - box[2] > largest:
                    break
                require(_gap(box, other) >= max(1, space, gap), reason)


def _clearances(spec: Data, board: _Board) -> int | None:
    blocked = {layer: _Index(list(enumerate(boxes))) for layer, boxes in board.blocked.items()}
    _spacing(board.cuts, blocked, "draw_via_spacing")
    _spacing(board.masks, blocked, "draw_mask_spacing")
    clocks, sensitive = [], []
    for metal in chain(board.metal, board.internal):
        if metal.layer in blocked:
            limit = max(1, spec["layers"][metal.layer]["space"])
            require(blocked[metal.layer].nearest(metal.box, limit) == limit, "draw_blockage")
        kind = spec["nets"][metal.net]
        if kind == "clock":
            clocks.append(metal.box)
        elif kind == "sensitive":
            sensitive.append(metal.box)
    if not clocks or not sensitive:
        return None
    minimum = spec["separation"]
    require(type(minimum) is int and minimum > 0, "draw_missing_isolation")
    tree = _Index(list(enumerate(clocks)))
    distance = _FAR
    for box in sensitive:
        distance = tree.nearest(box, distance)
        require(distance >= minimum, "draw_clock_sensitive")
    return distance


class _Components:
    def __init__(self, size: int) -> None:
        self.parent = list(range(size))

    def root(self, i: int) -> int:
        while i != self.parent[i]:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def link(self, a: int, b: int) -> None:
        self.parent[self.root(a)] = self.root(b)


def _islands(metals: list[_Metal], rows: list[tuple[int, Box]], gap: int) -> list[list[int]]:
    """Find touching metal and check the space between distinct planar islands."""
    islands: list[list[int]] = []
    tree: _Index | None = _Index(rows)
    while tree is not None:
        seed = metals[tree.first]
        reached: list[int] = []
        tree = tree.consume(seed.box, reached)
        # Each successful search appends only previously unseen rectangles.
        for i in reached:
            metal = metals[i]
            require(metal.net == seed.net, "draw_short")
            if tree is not None:
                tree = tree.consume(metal.box, reached)
        if tree is not None:
            for i in reached:
                distance = tree.nearest(metals[i].box, max(gap, 1))
                require(distance > 0, "draw_corner_contact")
                require(distance >= gap, "draw_metal_spacing")
        islands.append(reached)
    return islands


def _planes(spec: Data, board: _Board, groups: _Components) -> int:
    """Check each touching island before granting any via or internal terminal links."""
    by_layer: dict[str, list[tuple[int, Box]]] = defaultdict(list)
    for i, metal in enumerate(board.metal):
        by_layer[metal.layer].append((i, metal.box))
    pads = {i for pair in board.vias for i in pair}
    total = 0
    for layer, rows in by_layer.items():
        rule = spec["layers"][layer]
        gap, area = rule["space"], rule["area"]
        require(type(gap) is int and gap >= 0 and type(area) is int and area > 0, "draw_rule")
        for reached in _islands(board.metal, rows, gap):
            start = reached[0]
            require(len(reached) > 1 or start not in pads, "draw_via_open")
            for i in reached[1:]:
                groups.link(i, start)
            footprint = _area([board.metal[i].box for i in reached])
            require(footprint >= area, "draw_metal_area")
            total += footprint
    return total


def _internal_spacing(spec: Data, board: _Board) -> None:
    """Include the child conductors only for physical clearance on affected layers."""
    layers = {row.layer for row in board.internal}
    metals = list(dict.fromkeys(m for m in chain(board.metal, board.internal) if m.layer in layers))
    by_layer: dict[str, list[tuple[int, Box]]] = defaultdict(list)
    for i, metal in enumerate(metals):
        by_layer[metal.layer].append((i, metal.box))
    for layer, rows in by_layer.items():
        _islands(metals, rows, spec["layers"][layer]["space"])


def _connected(spec: Data, board: _Board, groups: _Components, pins: list[Data]) -> None:
    endpoints: Counter[str] = Counter()
    for sites in board.terminals.values():
        endpoints[board.metal[sites[0]].net] += 1
        for site in sites[1:]:
            groups.link(site, sites[0])
    for bottom, top in board.vias:
        groups.link(bottom, top)
    roots: dict[str, int] = {}
    metal: dict[tuple[str, str], list[Box]] = defaultdict(list)
    for i, shape in enumerate(board.metal):
        root = groups.root(i)
        require(roots.setdefault(shape.net, root) == root, "draw_open_net")
        metal[shape.net, shape.layer].append(shape.box)
    require(
        len(pins) == len(spec["pins"]) <= 256 and {p["id"] for p in pins} == spec["pins"].keys(),
        "draw_pin_inventory",
    )
    labels: dict[tuple[str, str], list[Box]] = defaultdict(list)
    for pin in pins:
        rule = spec["pins"][pin["id"]]
        net, layer = pin["net"], pin["layer"]
        require(net == rule["net"] and layer in rule["layers"], "draw_pin_binding")
        labels[net, layer].append(_box(pin["box"], spec))
        endpoints[net] += 1
    # Positive-area rectangles are covered iff adding every label to that
    # layer's union adds no area. This avoids a full sweep per port.
    for key, boxes in labels.items():
        require(_area(metal[key]) == _area(metal[key] + boxes), "draw_pin_open")
    if board.substrate is not None:
        net, _ = board.substrate
        contact = board.substrate_top
        require(
            contact is not None
            and endpoints[net] == 1
            and board.metal[contact].net == net
            and groups.root(contact) == roots.get(net),
            "draw_substrate_open",
        )
        # Count one physical contact, leaving the instance terminal inventory intact.
        endpoints[net] += 1
    require(
        roots.keys() == spec["nets"].keys() and all(endpoints[net] >= 2 for net in roots),
        "draw_missing_terminal",
    )


def check_wiring(spec: Data, expanded: Data) -> Data:
    """Check a registered expansion without inferring geometry or filling missing pins.

    Wire length sums submitted square-ended segment centerlines. Area counts
    the union on each layer including registered access and via metal once.
    Clock separation is reported only when both signal classes are present.
    """
    try:
        require(
            type(spec["grid"]) is int
            and spec["grid"] > 0
            and 0 < len(spec["nets"]) <= 2048
            and 0 < len(spec["layers"]) <= 128
            and len(spec["vias"]) <= 128,
            "draw_wiring_limit",
        )
        board = _Board(substrate=substrate_contact(spec))
        _fixed(spec, expanded["instances"], board)
        _drawn(spec, expanded["rectangles"], board)
        distance = _clearances(spec, board)
        groups = _Components(len(board.metal))
        footprint = _planes(spec, board, groups)
        _connected(spec, board, groups, expanded["pins"])
        if board.internal:
            _internal_spacing(spec, board)
        result: Data = {
            "nets": len(spec["nets"]),
            "terminals": len(board.terminals),
            "pins": len(expanded["pins"]),
            "wires": board.wires,
            "vias": len(board.vias),
            "conductor_area_dbu2": footprint,
            "wire_centerline_dbu": board.centerline,
        }
        if distance is not None:
            result["min_clock_sensitive_dbu"] = distance
        return result
    except (KeyError, TypeError, IndexError, AttributeError):
        raise Refused("draw_wiring_input") from None
