"""Deterministic one-edit proposals from current metal, anchors and official findings.

All units are integer DBU or square DBU. No I/O, design defaults or fault model.
Only rectilinear conductor edge moves. Refuse unsupported and ambiguous inputs.
"""

from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from itertools import combinations
from typing import Any

Box = tuple[int, ...]
Pair = tuple[int, int]
Doc = dict[str, Any]


def need(value: object, reason: str) -> None:
    if not value:
        raise ValueError(reason)


def fields(obj: Any, keys: str) -> None:
    need(isinstance(obj, dict) and set(obj) == set(keys.split()), "schema")


def rectangle(box: Sequence[int]) -> Box:
    need(
        len(box) == 4 and all(type(v) is int for v in box) and box[0] < box[2] and box[1] < box[3],
        "invalid_box",
    )
    return tuple(box)


def distance(a: Box, b: Box) -> Box:
    return tuple(max(a[i] - b[i + 2], b[i] - a[i + 2]) for i in (0, 1))


def connected(a: Box, b: Box) -> bool:
    d = distance(a, b)
    return max(d) <= 0 and min(d) < 0


def union_area(boxes: list[Box]) -> int:
    # Count overlapping shapes only once, including terminal and port overlaps.
    xs = sorted({x for b in boxes for x in (b[0], b[2])})
    area = 0
    for x, xx in zip(xs, xs[1:], strict=False):
        ranges = sorted((b[1], b[3]) for b in boxes if b[0] <= x and b[2] >= xx)
        if ranges:
            end = ranges[0][0]
            for lo, hi in ranges:
                area += (xx - x) * max(0, hi - max(end, lo))
                end = max(end, hi)
    return area


@dataclass(frozen=True)
class Shape:
    box: Box
    net: str | None = None
    port: bool = False


@dataclass
class State:
    gaps: dict[Pair, int]
    small: dict[int, int]
    opens: set[Pair]
    labels: list[str | None]
    roots: list[int]
    covered: set[Pair]

    def improves(self, earlier: "State") -> bool:
        # Keep object identities stable during the speculative edit. A lower
        # total cannot compensate for a new or deeper defect anywhere else.
        return (
            self.labels == earlier.labels
            and self.covered >= earlier.covered
            and self.opens <= earlier.opens
            and all(v <= earlier.gaps.get(k, 0) for k, v in self.gaps.items())
            and all(v <= earlier.small.get(k, 0) for k, v in self.small.items())
        )


def measure(parts: list[Shape], rules: dict[str, int]) -> State:
    roots = list(range(len(parts)))
    pairs = list(combinations(range(len(parts)), 2))
    covered = set()
    for i, j in pairs:
        a, b = parts[i], parts[j]
        if connected(a.box, b.box):
            x, y = roots[i], roots[j]
            if x != y:
                roots = [x if r == y else r for r in roots]
            if (
                b.port
                and a.net is None
                and all(a.box[k] <= b.box[k] and b.box[k + 2] <= a.box[k + 2] for k in (0, 1))
            ):
                covered.add((i, j))
    groups: dict[int, list[int]] = {}
    for i, r in enumerate(roots):
        groups.setdefault(r, []).append(i)
    labels: list[str | None] = [None] * len(parts)
    small = {}
    for group in groups.values():
        nets = {parts[i].net for i in group if parts[i].net is not None}
        need(len(nets) == 1, "short_or_floating_component")
        (net,) = nets
        area = union_area([parts[i].box for i in group])
        for i in group:
            labels[i] = net
            if area < rules["area"]:
                small[i] = rules["area"] - area
    opens, gaps = set(), {}
    for i, j in pairs:
        if roots[i] == roots[j]:
            continue
        if labels[i] == labels[j] and parts[i].net and parts[j].net:
            opens.add((i, j))
        squared = sum(max(x, 0) ** 2 for x in distance(parts[i].box, parts[j].box))
        if squared < rules["gap"] ** 2:
            gaps[i, j] = rules["gap"] ** 2 - squared
    return State(gaps, small, opens, labels, roots, covered)


def candidates(
    parts: list[Shape], state: State, rules: dict[str, int], targets: list[tuple[str, Box]]
) -> Iterator[tuple[int, Box]]:
    g = rules["grid"]
    for kind, indices in targets:
        if kind == "gap":
            pairs = [(indices[0], indices[1])]
        else:
            pairs = [
                (i, j)
                for i, j in combinations(range(len(parts)), 2)
                if state.roots[i] != state.roots[j]
                and state.labels[i] == state.labels[j]
                and (state.roots[i] in indices or state.roots[j] in indices)
            ]
        for i, j in pairs:
            for k, t in ((i, j), (j, i)):
                if parts[k].net is not None:
                    continue
                a, b = parts[k].box, parts[t].box
                delta = distance(a, b)
                for axis in (0, 1):
                    if delta[axis] <= 0 or delta[1 - axis] >= 0:
                        continue
                    end = a[axis + 2] < b[axis]
                    edge = axis + 2 * int(end)
                    sign = 1 if end else -1
                    # Opposite nets separate. Same-net pieces can instead
                    # close an open and a spacing/area violation together.
                    if state.labels[i] != state.labels[j]:
                        shift = delta[axis] - rules["gap"]
                    else:
                        shift = delta[axis] + g
                    steps = (abs(shift) + g - 1) // g
                    box = list(a)
                    box[edge] += sign * (1 if shift > 0 else -1) * steps * g
                    yield k, tuple(box)
        if kind == "area":
            for k, p in enumerate(parts):
                if state.roots[k] not in indices or p.net is not None:
                    continue
                for edge in range(4):
                    transverse = p.box[3 - edge % 2] - p.box[1 - edge % 2]
                    steps = (state.small[k] + g * transverse - 1) // (g * transverse)
                    box = list(p.box)
                    box[edge] += (1 if edge >= 2 else -1) * g * steps
                    yield k, tuple(box)


def calculate(d: Doc) -> dict[str, Box]:
    fields(d, "layout schematic result rules")
    view, sch, r, rules = (d[k] for k in ("layout", "schematic", "result", "rules"))
    fields(view, "layer conductors device_contacts ports")
    fields(sch, "terminals ports")
    fields(r, "drc lvs")
    fields(rules, "grid width gap area")
    need(all(type(v) is int and v > 0 for v in rules.values()), "rules")
    need(
        view["layer"] == "Metal1"
        and set(view["ports"]) == set(sch["ports"])
        and set(view["device_contacts"]) == set(sch["terminals"]),
        "layer_or_anchor",
    )
    parts = [Shape(b) for b in sorted(map(rectangle, view["conductors"]))]
    need(0 < len(parts) == len(set(parts)), "ambiguous_conductors")
    for name, pins in sorted(view["device_contacts"].items()):
        need(set(pins) == set(sch["terminals"][name]), "terminal_binding")
        for term, b in sorted(pins.items()):
            parts.append(Shape(rectangle(b), sch["terminals"][name][term]))
    for key, b in sorted(view["ports"].items()):
        parts.append(Shape(rectangle(b), sch["ports"][key], True))
    need(
        len(parts) <= 96
        and all(isinstance(p.net, str) and p.net for p in parts[len(view["conductors"]) :]),
        "anchor_net_or_size",
    )
    for p in parts:
        if p.net is None:
            need(
                all(v % rules["grid"] == 0 for v in p.box)
                and min(p.box[2] - p.box[0], p.box[3] - p.box[1]) >= rules["width"],
                "width_or_grid",
            )
    before = measure(parts, rules)
    targets: list[tuple[str, Box]] = []
    need(isinstance(r["drc"], list) and len(r["drc"]) <= 128, "markers")
    if r["drc"]:
        need(r["lvs"] is None, "premature_lvs")
        for marker in r["drc"]:
            fields(marker, "layer rule box")
            need(marker["layer"] == view["layer"], "wrong_layer")
            box = rectangle(marker["box"])
            if marker["rule"] == "spacing":
                pairs = [
                    pair
                    for pair in before.gaps
                    if all(max(distance(parts[i].box, box)) <= 0 for i in pair)
                ]
                need(len(pairs) == 1, "unbound_or_ambiguous_spacing")
                targets.append(("gap", pairs[0]))
            elif marker["rule"] == "area":
                ids = {before.roots[i] for i in before.small if connected(parts[i].box, box)}
                need(len(ids) == 1, "unbound_or_ambiguous_area")
                targets.append(("area", tuple(ids)))
            else:
                raise ValueError("unknown_marker")
    else:
        fields(r["lvs"], "unbound_pins")
        need(not before.gaps and not before.small, "drc_disagrees")
        for issue in r["lvs"]["unbound_pins"]:
            fields(issue, "side pin")
            need(issue["side"] == "S" and issue["pin"] in sch["ports"], "unsupported_pin")
            net = sch["ports"][issue["pin"]]
            ids = {before.roots[i] for i, v in enumerate(before.labels) if v == net}
            need(len(ids) == 2, "unconfirmed_open")
            targets.append(("open", tuple(sorted(ids))))
    need(targets and len(set(targets)) == len(targets), "empty_or_repeated_finding")
    options = []
    for k, box in set(candidates(parts, before, rules, targets)):
        x, y = box[2] - box[0], box[3] - box[1]
        if min(x, y) < rules["width"] or x * y < rules["area"]:
            continue
        if any(p.box == box and p.net is None for p in parts):
            continue
        trial = parts.copy()
        trial[k] = replace(parts[k], box=box)
        try:
            after = measure(trial, rules)
        except ValueError:
            continue
        if not after.improves(before):
            continue
        resolved = 0
        for kind, key in targets:
            if kind == "gap":
                resolved += (key[0], key[1]) not in after.gaps
            elif kind == "area":
                resolved += all(
                    i not in after.small for i, a in enumerate(before.roots) if a in key
                )
            else:
                resolved += after.roots[key[0]] == after.roots[key[1]]
        if resolved:
            old = parts[k].box
            cost = abs(x * y - (old[2] - old[0]) * (old[3] - old[1]))
            score = (-resolved, len(after.opens), len(after.small), len(after.gaps), cost, old, box)
            options.append(score)
    need(options, "no_nonregressing_edit")
    *_, old, new = min(options)
    return dict(old=old, new=new)


def markers(report: Doc) -> Counter[tuple[str, str, Box]]:
    # Comparing the full box is conservative. A moved violation is not accepted.
    return Counter((d["layer"], d["rule"], tuple(d["box"])) for d in report["markers"])


def lvs_findings(report: Doc) -> Counter[tuple[Any, ...]]:
    """Keep pin, net and device findings distinct in repeat and regression checks."""
    result: Counter[tuple[Any, ...]] = Counter(
        ("pin", d["side"], d["pin"]) for d in report["unbound_pins"]
    )
    result.update(
        ("binding", d["schematic"], d["layout"]) for d in report.get("net_mismatches", ())
    )
    result.update(
        ("instance", d["side"], d["instance"], d["device"], tuple(sorted(d["pins"].items())))
        for d in report.get("unmatched_instances", ())
    )
    result.update(("unmatched_pin", d["side"], d["pin"]) for d in report.get("unmatched_pins", ()))
    result.update(("internal", d["side"], d["net"]) for d in report.get("unmatched_nets", ()))
    return result


def accept(
    previous: Doc,
    child: Doc,
    before_flags: list[str],
    after_flags: list[str],
    *,
    old_lvs: Doc | None = None,
    new_lvs: Doc | None = None,
) -> bool:
    if not set(after_flags) <= set(before_flags):
        return False
    for report in (previous, child):
        if not report["complete"] or report["total"] != len(report["markers"]):
            return False
        if report["verdict"] != ("VIOLATIONS" if report["markers"] else "CLEAN"):
            return False
    if markers(previous):
        return old_lvs is None and new_lvs is None and markers(child) < markers(previous)
    if markers(child) or not old_lvs or not new_lvs:
        return False

    for report in (old_lvs, new_lvs):
        findings = lvs_findings(report)
        if not report["complete"] or report["total"] != findings.total() or report.get("markers"):
            return False
        if report["verdict"] != ("MISMATCH" if findings else "MATCH"):
            return False
    return lvs_findings(new_lvs) < lvs_findings(old_lvs)


if __name__ == "__main__":
    import hashlib
    import json
    import sys

    if len(sys.argv) != 1 or not sys.flags.isolated or not sys.flags.no_site:
        raise SystemExit(2)
    payload = sys.stdin.buffer.read(1048577)
    if len(payload) > 1048576:
        raise SystemExit(2)
    result = calculate(json.loads(payload))
    print(json.dumps({"input": hashlib.sha256(payload).hexdigest(), "edit": result}))
