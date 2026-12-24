"""All figures and units are fictional. Model a fresh measurement after each move."""

import copy
import random
import unittest
from typing import Any

from cadence_mcp_bridge.personal_solver import Shape, accept, calculate, measure, union_area

R = dict(grid=2, width=4, gap=6, area=32)


def marker(box: Any, rule: Any = "SP.1.1") -> Any:
    return dict(layer="Metal1", rule="METAL1." + rule, box=list(box))


def doc(wires: Any, terminals: Any, markers: Any) -> Any:
    labels = {k: k.split("_")[0] for k in terminals}
    return dict(
        layout=dict(
            layer="Metal1", conductors=list(wires), ports={}, device_contacts={"x": terminals}
        ),
        schematic=dict(ports={}, terminals={"x": labels}),
        rules=R,
        result=dict(drc=markers, lvs=None),
    )


def record(markers: Any) -> Any:
    return dict(
        complete=True,
        markers=markers,
        total=len(markers),
        verdict="VIOLATIONS" if markers else "CLEAN",
    )


class Cases(unittest.TestCase):
    def test_coupled(self) -> None:
        # Same conductor's left end violates spacing, right end leaves
        # an isolated low-area same-net terminal. Resolve both serially.
        rng = random.Random(133)
        for i in range(128):
            ox, oy = (2 * rng.randrange(-1000, 1000) for _ in range(2))
            sx, sy = (-1 if i & 1 else 1), (-1 if i & 2 else 1)

            def box(
                x: Any,
                y: Any,
                u: Any,
                v: Any,
                ox: int = ox,
                oy: int = oy,
                sx: int = sx,
                sy: int = sy,
                i: int = i,
            ) -> Any:
                a, b = sorted((ox + sx * x, ox + sx * u))
                c, d = sorted((oy + sy * y, oy + sy * v))
                return [a, c, b, d] if i & 4 else [c, a, d, b]

            # Twice the same rule, one coupled with a second rule.
            wires = [box(2, 0, 28, 4), box(2, 30, 18, 34)]
            terminals = dict(
                p=box(-12, 0, 0, 4),
                q=box(-12, 30, 0, 34),
                x_a=box(10, 0, 18, 4),
                x_b=box(36, 0, 40, 4),
                y=box(8, 30, 16, 34),
            )

            def findings(wires: Any) -> Any:
                out = []
                for y, end in ((0, 28), (30, 18)):
                    if box(2, y, end, y + 4) in wires or box(2, y, 38, y + 4) in wires:
                        out.append(marker(box(0, y, 2, y + 4)))
                if box(6, 0, 38, 4) not in wires and box(2, 0, 38, 4) not in wires:
                    out.append(marker(box(36, 0, 40, 4), "A.1"))
                rng.shuffle(out)
                return out

            for n in (3, 2, 1):
                rng.shuffle(wires)
                markers = findings(wires)
                self.assertEqual(len(markers), n)
                d = doc(wires, terminals, markers)
                snapshot = copy.deepcopy(d)
                move = calculate(d)
                self.assertEqual(snapshot, d)
                wires[wires.index(list(move["old"]))] = list(move["new"])
                self.assertTrue(accept(record(markers), record(findings(wires)), [], []))
            self.assertEqual(sorted(wires), sorted([box(6, 0, 38, 4), box(6, 30, 18, 34)]))

    def test_shared_gap_and_area(self) -> None:
        d = doc(
            [[0, 0, 14, 4]],
            dict(c_0=[0, 0, 4, 4], c_1=[16, 0, 20, 4]),
            [marker([14, 0, 16, 4]), marker([16, 0, 20, 4], "A.1")],
        )
        self.assertEqual(calculate(d)["new"], (0, 0, 18, 4))

    def test_blocked_bridge(self) -> None:
        d = doc(
            [[0, 0, 14, 4]],
            dict(c_0=[0, 0, 4, 4], c_1=[48, 0, 52, 4], b=[22, 0, 30, 4]),
            [marker([48, 0, 52, 4], "A.1")],
        )
        with self.assertRaises(ValueError):
            calculate(d)
        d["layout"]["device_contacts"]["x"]["b"] = [22, 8, 30, 12]
        with self.assertRaises(ValueError):
            calculate(d)

    def test_multi_lvs(self) -> None:
        d = doc(
            [[0, 0, 14, 4], [0, 30, 14, 34]],
            dict(c_0=[0, 0, 4, 4], c_1=[22, 0, 32, 4], b_0=[0, 30, 4, 34], b_1=[26, 30, 36, 34]),
            [],
        )
        d["schematic"]["ports"] = dict(b="b", c="c")
        d["layout"]["ports"] = dict(b=[0, 30, 4, 34], c=[0, 0, 4, 4])
        d["result"]["lvs"] = dict(unbound_pins=[dict(side="S", pin=k) for k in ("b", "c")])
        self.assertEqual(calculate(d)["new"], (0, 0, 24, 4))

    def test_measured_regressions(self) -> None:
        a, b, c = (marker([i, 2, i + 4, 6]) for i in [2, 20, 40])
        full = record([a, b, c])
        self.assertTrue(accept(full, record([a]), ["a"], []))
        for bad in (
            record([a, a]),
            record([marker([12, 2, 16, 6])]),
            record([a, b, c]),
            dict(record([]), complete=False),
            dict(record([]), total=1),
        ):
            self.assertFalse(accept(full, bad, [], []))
        self.assertFalse(accept(full, record([]), ["a"], ["b"]))
        mismatch = dict(
            complete=True, total=1, verdict="MISMATCH", unbound_pins=[dict(side="S", pin="x")]
        )
        match = dict(complete=True, total=0, verdict="MATCH", unbound_pins=[])
        self.assertTrue(accept(record([]), record([]), ["a"], [], old_lvs=mismatch, new_lvs=match))
        self.assertFalse(
            accept(record([]), record([a]), ["a"], [], old_lvs=mismatch, new_lvs=match)
        )

    def test_area_and_deficit(self) -> None:
        self.assertEqual(union_area([(0, 0, 4, 4), (2, 2, 6, 6)]), 28)
        self.assertEqual(union_area([(0, 0, 4, 4), (0, 0, 4, 4)]), 16)

        def state(x: Any) -> Any:
            return measure([Shape((0, 0, 10, 4), "a"), Shape((x, 0, x + 10, 4), "b")], R)

        self.assertFalse(state(12).improves(state(14)))
        self.assertTrue(state(16).improves(state(14)))


if __name__ == "__main__":
    unittest.main()
