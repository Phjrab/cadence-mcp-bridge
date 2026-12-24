"""C4 synthetic checks. Only the proposed edit crosses the solver boundary."""

import copy
import itertools
import random
import unittest
from collections import Counter
from typing import Any

from cadence_mcp_bridge.personal_solver import calculate

SP, AREA = "METAL1.SP.1.1", "METAL1.A.1"


def sample(wires: Any, contacts: Any, labels: Any, markers: Any = (), open_pins: Any = ()) -> Any:
    """Fictional coordinates. Port names and schematic net names are distinct."""
    return dict(
        layout=dict(
            layer="Metal1",
            conductors=list(map(list, wires)),
            device_contacts={"Tile": {k: list(b) for k, (_, b) in contacts.items()}},
            ports={k: list(b) for k, (_, b) in labels.items()},
        ),
        schematic=dict(
            terminals={"Tile": {k: n for k, (n, _) in contacts.items()}},
            ports={k: n for k, (n, _) in labels.items()},
        ),
        rules=dict(grid=2, width=4, gap=6, area=32),
        result=dict(
            drc=[dict(rule=r, layer="Metal1", box=list(b)) for r, b in markers],
            lvs=None if markers else dict(unbound_pins=[dict(side="S", pin=p) for p in open_pins]),
        ),
    )


def two_gaps(extra: Any = False) -> Any:
    wires = [(0, 0, 34, 20), (0, 70, 28, 76)]
    contact = {
        "Q": ("one", (36, 0, 44, 6)),
        "R": ("two", (38, 14, 46, 20)),
        "K": ("trunk", (2, 6, 10, 14)),
        "U": ("spare", (0, 70, 8, 76)),
    }
    labels = {"drive": ("trunk", (12, 8, 16, 12)), "unused": ("spare", (12, 70, 16, 74))}
    markers = [(SP, (34, 0, 36, 6)), (SP, (34, 14, 38, 20))]
    if extra:
        wires.append((0, 42, 16, 46))
        labels["gate"] = ("control", (2, 42, 6, 46))
        contact["T"] = ("control", (28, 42, 32, 46))
        markers.append((AREA, (28, 42, 32, 46)))
    return sample(wires, contact, labels, markers)


def lone_contact(tiny: Any = True, wall: Any = None) -> Any:
    contacts = {"P": ("river", (36, 0, 40 if tiny else 44, 4)), "I": ("sky", (0, 36, 8, 40))}
    if wall is not None:
        contacts["Z"] = ("foreign", wall)
    return sample(
        [(0, 0, 16, 4), (0, 36, 20, 40)],
        contacts,
        {"gate": ("river", (2, 0, 6, 4)), "idle": ("sky", (12, 36, 16, 40))},
        [(AREA, (36, 0, 40, 4))] if tiny else [],
        ["gate"],
    )


def transform(d: Any, swap: Any, sx: Any, sy: Any, seed: Any) -> Any:
    d = copy.deepcopy(d)

    def box(b: Any) -> Any:
        left, r = sorted(sx * t + 18 for t in (b[0], b[2]))
        btm, top = sorted(sy * t - 42 for t in (b[1], b[3]))
        return [btm, left, top, r] if swap else [left, btm, r, top]

    v = d["layout"]
    v["conductors"] = list(map(box, v["conductors"]))
    rng = random.Random(seed)
    rng.shuffle(v["conductors"])
    for mapping in (v["ports"], *v["device_contacts"].values()):
        items = list(mapping.items())
        rng.shuffle(items)
        mapping.clear()
        mapping.update((k, box(b)) for k, b in items)
    for m in d["result"]["drc"]:
        m["box"] = box(m["box"])
    rng.shuffle(d["result"]["drc"])
    return d


def raster(box: Any) -> Any:
    left, b, r, t = box
    return set(itertools.product(range(left, r), range(b, t)))


def observe(d: Any) -> Any:
    """Independent unit-cell flood fill. No solver geometry or costs are imported."""
    v, s, rules = d["layout"], d["schematic"], d["rules"]
    cells = set().union(*(raster(b) for b in v["conductors"]))
    anchors: dict[str, set[tuple[int, int]]] = {}
    for pin, b in v["ports"].items():
        if not raster(b) <= cells:
            raise AssertionError("stranded port label")
        anchors.setdefault(s["ports"][pin], set()).update(raster(b))
    for name, terms in v["device_contacts"].items():
        for pin, b in terms.items():
            anchors.setdefault(s["terminals"][name][pin], set()).update(raster(b))
            cells.update(raster(b))
    groups = []
    nets: Counter[str] = Counter()
    while cells:
        todo = [cells.pop()]
        seen = set(todo)
        for x, y in todo:
            for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if n in cells:
                    cells.remove(n)
                    todo.append(n)
                    seen.add(n)
        names = [k for k, pixels in anchors.items() if pixels & seen]
        if len(names) != 1:
            raise AssertionError("short or unattributed metal")
        groups.append(seen)
        nets[names[0]] += 1

    def too_close(left: Any, right: Any) -> Any:
        return any(
            max(abs(x - u) - 1, 0) ** 2 + max(abs(y - v) - 1, 0) ** 2 < rules["gap"] ** 2
            for x, y in left
            for u, v in right
        )

    return (
        sum(too_close(a, b) for a, b in itertools.combinations(groups, 2)),
        sum(len(g) < rules["area"] for g in groups),
        frozenset(n for n, k in nets.items() if k > 1),
    )


class IndependentCases(unittest.TestCase):
    def edit(self, d: Any) -> Any:
        before = copy.deepcopy(d)
        reply = calculate(d)
        self.assertEqual(d, before)
        old, new = list(reply["old"]), list(reply["new"])
        self.assertEqual(len(new), 4)
        self.assertTrue(all(type(v) is int and v % d["rules"]["grid"] == 0 for v in new))
        self.assertEqual(sum(x != y for x, y in zip(old, new, strict=True)), 1)
        self.assertGreaterEqual(min(new[2] - new[0], new[3] - new[1]), d["rules"]["width"])
        rows = before["layout"]["conductors"]
        self.assertEqual(rows.count(old), 1)
        rows[rows.index(old)] = new
        return before, (old, new)

    def reject(self, d: Any) -> Any:
        original = copy.deepcopy(d)
        with self.assertRaises((ValueError, AssertionError)):
            calculate(d)
        self.assertEqual(d, original)

    def test_shared_conductor_two_gaps_all_symmetries_and_shuffle(self) -> None:
        for tr in itertools.product((False, True), (-1, 1), (-1, 1)):
            with self.subTest(transform=tr):
                a, b = (transform(two_gaps(), *tr, seed) for seed in (13, 29))
                self.assertEqual(observe(a), (2, 0, set()))
                fixed, move = self.edit(a)
                self.assertEqual(move, self.edit(b)[1])
                self.assertEqual(observe(fixed), (0, 0, set()))
                self.reject(fixed)  # stale markers

    def test_multiple_markers_and_unrelated_small_terminal(self) -> None:
        d = two_gaps(extra=True)
        self.assertEqual(observe(d), (2, 1, {"control"}))
        fixed, _ = self.edit(d)
        g, a, o = observe(fixed)
        self.assertIn((g, a, o), [(0, 1, {"control"}), (2, 0, set())])
        fixed["result"]["drc"] = [m for m in d["result"]["drc"] if m["rule"] == (AREA if a else SP)]
        self.assertEqual(observe(self.edit(fixed)[0]), (0, 0, set()))

    def test_same_net_tiny_immutable_terminal_can_be_reached(self) -> None:
        for tr in itertools.product((False, True), (-1, 1), (-1, 1)):
            d = transform(lone_contact(), *tr, 23)
            self.assertEqual(observe(d), (0, 1, {"river"}))
            self.assertEqual(observe(self.edit(d)[0]), (0, 0, set()))

    def test_same_net_gap_and_area_are_both_removed_by_one_join(self) -> None:
        d = sample(
            [(0, 0, 16, 4)],
            {"P": ("coral", (20, 0, 24, 4))},
            {"sense": ("coral", (2, 0, 6, 4))},
            [(AREA, (20, 0, 24, 4)), (SP, (16, 0, 20, 4))],
        )
        self.assertEqual(observe(d), (1, 1, {"coral"}))
        self.assertEqual(observe(self.edit(d)[0]), (0, 0, set()))

    def test_two_small_components_or_two_unbound_ports_reobserve_one_at_a_time(self) -> None:
        for tiny in (True, False):
            width = 4 if tiny else 8
            ports = {"red": ("r", (2, 0, 6, 4)), "blue": ("b", (2, 24, 6, 28))}
            parts = {"R": ("r", (28, 0, 28 + width, 4)), "B": ("b", (30, 24, 30 + width, 28))}
            markers = [(AREA, box) for _, box in parts.values()] if tiny else []
            d = sample([(0, 0, 16, 4), (0, 24, 16, 28)], parts, ports, markers, list(ports))
            self.assertEqual(observe(d), (0, 2 * int(tiny), {"r", "b"}))
            fixed, _ = self.edit(d)
            gaps, small, nets = observe(fixed)
            self.assertEqual((gaps, small, len(nets)), (0, int(tiny), 1))
            if tiny:
                fixed["result"]["drc"] = [
                    dict(rule=AREA, layer="Metal1", box=list(box))
                    for n, box in parts.values()
                    if n in nets
                ]
            else:
                fixed["result"]["lvs"]["unbound_pins"] = [
                    dict(side="S", pin=pin) for pin, (n, _) in ports.items() if n in nets
                ]
            self.assertEqual(observe(self.edit(fixed)[0]), (0, 0, set()))

    def test_overlapping_anchors_do_not_double_count_metal(self) -> None:
        d = sample(
            [(0, 0, 6, 4)],
            {"A": ("small", (0, 0, 4, 4))},
            {"input": ("small", (2, 0, 6, 4))},
            [(AREA, (0, 0, 6, 4))],
        )
        self.assertEqual(observe(d), (0, 1, set()))
        self.assertEqual(observe(self.edit(d)[0]), (0, 0, set()))

    def test_growth_must_not_collide_or_add_clearance_failure(self) -> None:
        for tiny, wall in itertools.product((False, True), ((22, 0, 30, 4), (22, 8, 30, 12))):
            with self.subTest(tiny=tiny, wall=wall):
                d = lone_contact(tiny, wall)
                self.assertEqual(observe(d), (0, int(tiny), {"river"}))
                self.reject(d)

    def test_area_growth_has_no_safe_edge(self) -> None:
        d = sample(
            [(0, 0, 6, 4)],
            {
                "A": ("small", (0, 0, 4, 4)),
                "B": ("east", (12, 0, 20, 4)),
                "C": ("west", (-14, 0, -6, 4)),
                "D": ("top", (-2, 10, 6, 14)),
                "E": ("bottom", (-2, -10, 6, -6)),
            },
            {"lead": ("small", (2, 0, 6, 4))},
            [(AREA, (0, 0, 6, 4))],
        )
        self.assertEqual(observe(d), (0, 1, set()))
        self.reject(d)

    def test_fewer_markers_cannot_pay_for_a_deeper_existing_gap(self) -> None:
        d = sample(
            [(0, 0, 6, 4)],
            {
                "A": ("small", (0, 0, 4, 4)),
                "B": ("east", (10, 0, 18, 4)),
                "C": ("west", (-14, 0, -6, 4)),
                "D": ("top", (-2, 10, 6, 14)),
                "E": ("bottom", (-2, -10, 6, -6)),
            },
            {"lead": ("small", (0, 0, 4, 4))},
            [(AREA, (0, 0, 6, 4)), (SP, (6, 0, 10, 4))],
        )
        self.assertEqual(observe(d), (1, 1, set()))
        self.reject(d)
        # Open just the opposite direction. A legal edit now preserves the gap.
        del d["layout"]["device_contacts"]["Tile"]["C"]
        del d["schematic"]["terminals"]["Tile"]["C"]
        fixed, (old, new) = self.edit(d)
        self.assertEqual(observe(fixed), (1, 0, set()))
        self.assertEqual(old[2], new[2])

    def test_clean_drc_unbound_s_then_refuse_replay_or_wrong_identity(self) -> None:
        good = lone_contact(False)
        self.assertEqual(observe(good), (0, 0, {"river"}))
        done, _ = self.edit(good)
        self.assertEqual(observe(done), (0, 0, set()))
        self.reject(done)
        for side, pin in (("L", "gate"), ("S", "idle"), ("S", "unknown"), ("S", "river")):
            d = copy.deepcopy(good)
            d["result"]["lvs"]["unbound_pins"] = [dict(side=side, pin=pin)]
            self.reject(d)

    def test_unrelated_extra_marker_repeated_marker_and_wrong_layer(self) -> None:
        for patch in (
            dict(layer="Metal2"),
            dict(rule="UNREVIEWED"),
            dict(box=[222, 100, 224, 104]),
            dict(rule=AREA),
            {},
        ):
            d = two_gaps()
            first = d["result"]["drc"][0]
            d["result"]["drc"].append({**first, **patch})
            self.reject(d)

    def test_unbound_anchors_or_report_contradictions_are_refused(self) -> None:
        d = two_gaps()
        d["layout"]["conductors"].append([60, 60, 70, 66])
        self.reject(d)
        d = two_gaps()
        d["schematic"]["terminals"]["Tile"].pop("R")
        self.reject(d)
        d = two_gaps()
        d["result"]["lvs"] = dict(unbound_pins=[dict(side="S", pin="drive")])
        self.reject(d)
        d = lone_contact()
        d["layout"]["conductors"] = d["layout"]["conductors"][1:]
        d["layout"]["ports"].pop("gate")
        d["schematic"]["ports"].pop("gate")
        self.reject(d)


if __name__ == "__main__":
    unittest.main(verbosity=2)
