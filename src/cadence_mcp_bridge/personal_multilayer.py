"""Two-plane measured geometry. The isolated process gets no placement or net hints on wires."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import combinations
from typing import Any

type Data = dict[str, Any]
type Box = tuple[int, ...]
type Point = tuple[int, ...]
METALS = ("Metal1", "Metal2")


def check(value: object) -> None:
    if not value:
        raise ValueError("unsupported_or_ambiguous_geometry")


def rect(v: Any) -> Box:
    check(len(v) == 4 and all(type(n) is int for n in v) and v[0] < v[2] and v[1] < v[3])
    return tuple(v)


def pad(p: Point, r: int) -> Box:
    x, y = p
    return (x - r, y - r, x + r, y + r)


def overlap(a: Box, b: Box, i: int) -> int:
    return min(a[i + 2], b[i + 2]) - max(a[i], b[i])


def intersects(a: Box, b: Box) -> bool:
    return all(overlap(a, b, i) >= 0 for i in (0, 1))


def dist2(a: Box, b: Box) -> int:
    return sum(min(0, overlap(a, b, i)) ** 2 for i in (0, 1))


def area(boxes: list[Box]) -> int:
    xs = sorted({x for b in boxes for x in (b[0], b[2])})
    total = 0
    for left, right in zip(xs, xs[1:], strict=False):
        intervals = sorted((b[1], b[3]) for b in boxes if b[0] <= left and b[2] >= right)
        if not intervals:
            continue
        top = intervals[0][0]
        for a, b in intervals:
            total += (right - left) * max(0, b - max(a, top))
            top = max(top, b)
    return total


@dataclass(frozen=True)
class Metal:
    layer: str
    box: Box
    net: str | None = None
    port: bool = False


@dataclass(frozen=True)
class Board:
    wires: tuple[Metal, ...]
    anchors: tuple[Metal, ...]
    vias: tuple[Point, ...]
    rules: Data


@dataclass(frozen=True)
class Issue:
    kind: str
    layer: str
    indices: tuple[int, ...]
    severity: int
    net: str = ""


@dataclass
class State:
    board: Board
    metal: tuple[Metal, ...]
    roots: list[int]
    labels: dict[int, set[str]]
    issues: list[Issue]

    def flags(self) -> dict[str, int]:
        # Sorted deficits preserve multiplicity. Defect motion is checked against
        # exact official marker sets by the campaign after each physical recheck.
        result: dict[str, int] = {}
        for f in sorted(self.issues, key=lambda d: -d.severity):
            key = f"{f.kind}:{f.layer}:{f.net}"
            n = 0
            while f"{key}:{n}" in result:
                n += 1
            result[f"{key}:{n}"] = f.severity
        return result


def read(layout: Data, schematic: Data, rules: Data) -> Board:
    check(
        set(layout) == {"wires", "vias", "device_contacts", "ports"}
        and set(schematic) == {"terminals", "ports"}
    )
    check(
        set(schematic["terminals"]) == set(layout["device_contacts"])
        and set(schematic["ports"]) == set(layout["ports"])
    )
    anchors = []
    for name, pins in sorted(layout["device_contacts"].items()):
        terms = schematic["terminals"][name]
        check(set(terms) == set(pins))
        for key, v in sorted(pins.items()):
            anchors.append(Metal("Metal1", rect(v), terms[key]))
    for key, row in sorted(layout["ports"].items()):
        check(set(row) == {"layer", "box"})
        anchors.append(Metal(row["layer"], rect(row["box"]), schematic["ports"][key], True))
    check(all(a.layer in METALS and a.net for a in anchors))
    check(0 < len(layout["wires"]) <= 512 and len(layout["vias"]) <= 128)
    check(all(set(w) == {"layer", "box"} and w["layer"] in METALS for w in layout["wires"]))
    wires = tuple(Metal(w["layer"], rect(w["box"])) for w in layout["wires"])
    vias = tuple(tuple(p) for p in layout["vias"])
    check(len(wires) == len(set(wires)) and len(vias) == len(set(vias)))
    grid = rules["grid"]
    check(all(not v % grid for w in wires for v in w.box))
    check(all(len(p) == 2 and all(type(v) is int and not v % grid for v in p) for p in vias))
    return Board(wires, tuple(anchors), vias, rules)


def measure(board: Board) -> State:
    wire, anchors, vias, rules = board.wires, board.anchors, board.vias, board.rules
    cut = rules["via"]["cut"] // 2
    radius = cut + rules["via"]["enclosure"]
    n = len(wire) + len(anchors)
    metal = wire + anchors + tuple(Metal(plane, pad(p, radius)) for p in vias for plane in METALS)
    roots = list(range(len(metal)))

    def root(i: int) -> int:
        while roots[i] != i:
            roots[i] = roots[roots[i]]
            i = roots[i]
        return i

    def join(i: int, j: int) -> None:
        a, b = root(i), root(j)
        roots[max(a, b)] = min(a, b)

    issues = []
    for k, w in enumerate(wire):
        x1, y1, x2, y2 = w.box
        deficit = rules[w.layer]["width"] - min(x2 - x1, y2 - y1)
        if deficit > 0:
            issues.append(Issue("width", w.layer, (k,), deficit))
    for k, anchor in enumerate(anchors, len(wire)):
        if anchor.port and not any(
            w.layer == anchor.layer
            and all(
                w.box[t] <= anchor.box[t] and w.box[t + 2] >= anchor.box[t + 2] for t in range(2)
            )
            for w in wire
        ):
            issues.append(Issue("pin_coverage", anchor.layer, (k,), 1, anchor.net or ""))
    neighbors = []
    for layer in METALS:
        indices = sorted(
            (i for i, w in enumerate(metal) if w.layer == layer), key=lambda i: metal[i].box[0]
        )
        gap = rules[layer]["gap"]
        for pos, i in enumerate(indices):
            a = metal[i].box
            for j in indices[pos + 1 :]:
                b = metal[j].box
                if b[0] - a[2] >= gap:
                    break
                if intersects(a, b) and max(overlap(a, b, 0), overlap(a, b, 1)) > 0:
                    join(i, j)
                elif dist2(a, b) < gap * gap:
                    neighbors.append((i, j, gap * gap - dist2(a, b)))
    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(len(metal)):
        groups[root(i)].append(i)
    for group in groups.values():
        layer = metal[group[0]].layer
        missing = rules[layer]["area"] - area([metal[i].box for i in group])
        if missing > 0:
            issues.append(Issue("area", layer, tuple(group), missing))
    for i, j, deficit in neighbors:
        if root(i) != root(j):
            issues.append(Issue("spacing", metal[i].layer, (i, j), deficit))
    for k, p in enumerate(vias):
        join(n + k * 2, n + k * 2 + 1)
        box = pad(p, radius)
        for layer in METALS:
            # Check external landing metal separately from the via's own pads.
            near = [
                (i, w.box)
                for i, w in enumerate(metal[:n])
                if w.layer == layer and dist2(box, w.box) == 0
            ]
            pieces = [
                (max(a, box[0]), max(b, box[1]), min(c, box[2]), min(d, box[3]))
                for _, (a, b, c, d) in near
            ]
            loss = 4 * radius * radius - area([b for b in pieces if b[2] > b[0] and b[3] > b[1]])
            if loss:
                issues.append(Issue("enclosure", layer, (n + 2 * k, *(i for i, _ in near)), loss))
    for i, j in combinations(range(len(vias)), 2):
        loss = rules["via"]["gap"] ** 2 - dist2(pad(vias[i], cut), pad(vias[j], cut))
        if loss > 0:
            issues.append(Issue("via_spacing", "Via", (n + 2 * i, n + 2 * j), loss))
    labels: dict[int, set[str]] = defaultdict(set)
    by_net: dict[str, set[int]] = defaultdict(set)
    for i, shape in enumerate(metal):
        if shape.net:
            labels[root(i)].add(shape.net)
            by_net[shape.net].add(root(i))
    roots = [root(i) for i in range(len(metal))]
    for r, nets in labels.items():
        if len(nets) > 1:
            issues.append(
                Issue(
                    "short",
                    "Via",
                    tuple(i for i, a in enumerate(roots) if r == a),
                    len(nets) - 1,
                    "+".join(sorted(nets)),
                )
            )
    for net, components in by_net.items():
        if len(components) > 1:
            issues.append(
                Issue(
                    "open",
                    "Via",
                    tuple(i for i, r in enumerate(roots) if r in components),
                    len(components) - 1,
                    net,
                )
            )
    for r in set(roots) - set(labels):
        issues.append(Issue("floating", "Via", tuple(i for i, v in enumerate(roots) if v == r), 1))
    return State(board, metal, roots, labels, issues)


def wire_row(w: Metal) -> Data:
    return {"layer": w.layer, "box": list(w.box)}


def proposals(s: State, f: Issue, marker: Box | None) -> Iterator[tuple[Board, Data]]:
    b = s.board
    step = b.rules["grid"]
    r = b.rules["via"]["cut"] // 2 + b.rules["via"]["enclosure"]
    count = len(b.wires)
    base = count + len(b.anchors)

    def wire_change(i: int, box: Box | None) -> Iterator[tuple[Board, Data]]:
        w = b.wires[i]
        new = Metal(w.layer, box) if box else None
        if (
            new
            and box
            and (
                new in b.wires or min(box[2] - box[0], box[3] - box[1]) < b.rules[w.layer]["width"]
            )
        ):
            return
        wires = b.wires[:i] + ((new,) if new else ()) + b.wires[i + 1 :]
        if wires:
            yield (
                Board(wires, b.anchors, b.vias, b.rules),
                dict(target="wire", old=wire_row(w), new=wire_row(new) if new else None),
            )

    def via_change(i: int | None, p: Point | None, net: str = "") -> Iterator[tuple[Board, Data]]:
        if p in b.vias:
            return
        old = b.vias[i] if i is not None else None
        vias = tuple(v for v in b.vias if v != old) + ((p,) if p else ())
        yield (
            Board(b.wires, b.anchors, vias, b.rules),
            dict(target="via", old=list(old) if old else None, new=list(p) if p else None, net=net),
        )

    def landing(a: Box, c: Box) -> Iterator[Point]:
        coords = []
        for dim in range(2):
            lo = max(a[dim], c[dim]) + r
            hi = min(a[dim + 2], c[dim + 2]) - r
            low = -(-lo // step) * step
            high = hi // step * step
            if low > high:
                return
            coords.append(sorted({low, high, (low + high) // (2 * step) * step}))
        for x in coords[0]:
            for y in coords[1]:
                yield (x, y)

    if f.kind == "area":
        # Rejoin a tiny orphaned contact to the other island of its measured net.
        for other in s.issues:
            if other.kind == "open" and not set(other.indices).isdisjoint(f.indices):
                yield from proposals(s, other, None)
    if f.kind == "open":
        for i, j in combinations(f.indices, 2):
            if s.roots[i] == s.roots[j]:
                continue
            one, two = s.metal[i], s.metal[j]
            if one.layer != two.layer:
                if i < base and j < base:
                    for pt in landing(one.box, two.box):
                        yield from via_change(None, pt, f.net)
                continue
            for k, t in ((i, j), (j, i)):
                if k >= count:
                    continue
                x, y = s.metal[k].box, s.metal[t].box
                for dim in (0, 1):
                    if overlap(x, y, 1 - dim) <= 0 or overlap(x, y, dim) >= 0:
                        continue
                    z = list(x)
                    if x[dim + 2] < y[dim]:
                        z[dim + 2] = y[dim + 2] if s.metal[t].port else y[dim] + step
                    else:
                        z[dim] = y[dim] if s.metal[t].port else y[dim + 2] - step
                    yield from wire_change(k, tuple(z))
        return
    if f.kind in ("enclosure", "via_spacing", "short"):
        for k in sorted({(i - base) // 2 for i in f.indices if i >= base}):
            p = b.vias[k]
            if marker and f.kind == "short" and not intersects(marker, pad(p, r)):
                continue
            if f.kind in ("via_spacing", "short"):
                yield from via_change(k, None)
            if f.kind == "short":
                continue
            for i, w in enumerate(b.wires):
                if dist2(w.box, pad(p, r)) > (4 * r) ** 2:
                    continue
                if f.kind == "enclosure" and w.layer == f.layer:
                    z = list(w.box)
                    for dim in range(2):
                        z[dim] = min(z[dim], p[dim] - r)
                        z[dim + 2] = max(z[dim + 2], p[dim] + r)
                    yield from wire_change(i, tuple(z))
                if w.layer != "Metal1":
                    continue
                for v in b.wires:
                    if v.layer != "Metal2" or not intersects(w.box, v.box):
                        continue
                    for pt in landing(w.box, v.box):
                        if max(abs(pt[j] - p[j]) for j in range(2)) <= 4 * r:
                            yield from via_change(k, pt)
        if f.kind != "short":
            return
    for i in f.indices:
        if i >= count:
            continue
        w = b.wires[i]
        a = w.box
        width = b.rules[w.layer]["width"]
        gap = b.rules[w.layer]["gap"]
        if f.kind == "short":
            if marker and not intersects(marker, a):
                continue
            yield from wire_change(i, None)
        for dim in (0, 1):
            transverse = a[3 - dim] - a[1 - dim]
            for e in (dim, dim + 2):
                if f.kind in ("width", "area"):
                    grow = (
                        (width - a[dim + 2] + a[dim])
                        if f.kind == "width"
                        else -(-f.severity // transverse)
                    )
                    if grow <= 0:
                        continue
                    z = list(a)
                    z[e] += (-1 if e < 2 else 1) * (-(-grow // step) * step)
                    yield from wire_change(i, tuple(z))
                elif f.kind in ("spacing", "short"):
                    for j in f.indices:
                        v = s.metal[j]
                        if i == j or v.layer != w.layer:
                            continue
                        z = list(a)
                        z[e] = v.box[dim + 2] + gap if e < 2 else v.box[dim] - gap
                        if a[dim] < z[e] < a[dim + 2]:
                            yield from wire_change(i, tuple(z))


def _bound_issue(current: State, schematic: Data, lvs: Data) -> Issue:
    """Correlate the report to one physical component without guessing extracted names."""
    merged = bool(lvs["unbound_pins"])
    expected = {"unbound_pins", "net_mismatches", "unmatched_instances"}
    if merged:
        expected.update(("unmatched_pins", "unmatched_nets"))
    check(set(lvs) == expected and bool(lvs["net_mismatches"]))
    known = set(schematic["ports"].values()) | {
        v for table in schematic["terminals"].values() for v in table.values()
    }
    named: set[str] = set()
    for row in lvs["net_mismatches"]:
        check(set(row) == {"schematic", "layout"})
        net = row["schematic"]
        check(net == row["layout"] and net in known and net not in named)
        named.add(net)
    affected: dict[str, set[str]] = {"S": set(), "L": set()}
    for dev in lvs["unmatched_instances"]:
        check(set(dev) == {"side", "instance", "device", "pins"} and dev["side"] in affected)
        check(isinstance(dev["pins"], dict) and len(dev["pins"]) >= 2)
        affected[dev["side"]].update(dev["pins"].values())
    if merged:
        check(lvs["unmatched_pins"] == lvs["unbound_pins"] and len(lvs["unbound_pins"]) == 2)
        check(all(set(d) == {"side", "pin"} and d["side"] == "S" for d in lvs["unmatched_pins"]))
        ports = {d["pin"] for d in lvs["unmatched_pins"]}
        check(len(ports) == 2 and ports <= affected["S"] and ports.isdisjoint(named))
        check(len(lvs["unmatched_nets"]) == 1)
        internal = lvs["unmatched_nets"][0]
        check(set(internal) == {"side", "net"} and internal["side"] == "L")
        check(internal["net"] in affected["L"] and internal["net"] not in known)
        check(len(current.issues) == 1)
        fault = current.issues[0]
        labels = {schematic["ports"][name] for name in ports}
        check(fault.kind == "short" and set(fault.net.split("+")) == labels)
        return fault
    # A collapsed series group can omit the intermediate net. The common boundary
    # still has to occur in both terminal lists and on exactly one measured fault.
    common = named & affected["S"] & affected["L"]
    candidates = [issue for issue in current.issues if common.intersection(issue.net.split("+"))]
    check(len(candidates) == 1 and len(current.issues) == 1)
    return candidates[0]


def calculate(d: Data) -> Data:
    check(set(d) == {"layout", "schematic", "result", "rules"})
    current = measure(read(d["layout"], d["schematic"], d["rules"]))
    findings = d["result"]
    check(set(findings) == {"drc", "lvs"})
    targets: list[tuple[Issue, Box | None]] = []
    if findings["drc"]:
        check(findings["lvs"] is None)
        for m in findings["drc"]:
            check(set(m) == {"layer", "rule", "box"})
            box = rect(m["box"])
            kind = m["rule"]
            matches = [
                f
                for f in current.issues
                if f.kind == kind
                and (
                    f.layer == m["layer"]
                    or kind in {"short", "open"}
                    or (kind == "enclosure" and m["layer"] == "Via")
                )
                and any(
                    intersects(current.metal[i].box, box)
                    and (m["layer"] == "Via" or current.metal[i].layer == m["layer"])
                    for i in f.indices
                )
            ]
            check(matches)
            targets.extend((f, box) for f in matches)
    else:
        # A named port alone cannot overrule a local geometry violation.
        check(all(f.kind in {"open", "short"} for f in current.issues))
        lvs = findings["lvs"]
        if set(lvs) == {"unbound_pins"}:
            check(lvs["unbound_pins"])
        else:
            targets.append((_bound_issue(current, d["schematic"], lvs), None))
        for row in lvs["unbound_pins"]:
            check(set(row) == {"side", "pin"} and row["side"] == "S")
            pin = d["schematic"]["ports"][row["pin"]]
            matches = [
                f for f in current.issues if f.kind in {"open", "short"} and pin in f.net.split("+")
            ]
            check(len(matches) == 1)
            targets.append((matches[0], None))
    prior = current.flags()
    seen: set[str] = set()
    best: tuple[tuple[int, int, int, str], Data] | None = None
    for f, marker in targets:
        for alternative, edit in proposals(current, f, marker):
            key = str(edit)
            if key in seen:
                continue
            seen.add(key)
            check(len(seen) <= 4096)
            after = measure(alternative).flags()
            if len(after) >= len(prior) or any(v > prior.get(k, 0) for k, v in after.items()):
                continue
            if edit["target"] == "wire":
                old = edit["old"]["box"]
                new = edit["new"]["box"] if edit["new"] else [old[0], old[1], old[0], old[1]]
                cost = sum(abs(x - y) for x, y in zip(old, new, strict=True))
            else:
                cost = (
                    sum(abs(x - y) for x, y in zip(edit["old"], edit["new"], strict=True))
                    if edit["old"] and edit["new"]
                    else 1
                )
            score = (len(after), int(edit["new"] is None), cost, key)
            if best is None or score < best[0]:
                best = (score, edit)
    if best is None:
        raise ValueError("no_safe_edit")
    return best[1]


if __name__ == "__main__":
    import hashlib
    import json
    import sys

    check(len(sys.argv) == 1 and sys.flags.isolated and sys.flags.no_site)
    payload = sys.stdin.buffer.read(1048577)
    check(len(payload) <= 1048576)
    print(
        json.dumps(
            {"input": hashlib.sha256(payload).hexdigest(), "edit": calculate(json.loads(payload))}
        )
    )
