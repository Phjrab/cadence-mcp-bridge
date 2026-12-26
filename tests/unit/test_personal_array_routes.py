"""Fictional plate contacts, obstacles and independent measured channel traces."""

import unittest
from dataclasses import replace

from cadence_mcp_bridge import personal_array as a
from cadence_mcp_bridge import personal_array_routes as ar
from cadence_mcp_bridge import personal_channels as c


def inventory() -> tuple[tuple[a.Unit, ...], tuple[ar.Contact, ...], tuple[c.Obstacle, ...]]:
    units: list[a.Unit] = []
    contacts: list[ar.Contact] = []
    blocks: list[c.Obstacle] = []
    band = (None, "A", "B", "B", "A", None)
    for row, y in enumerate((8, 20, 32)):
        for col, x in enumerate((8, 20, 32, 44, 56, 68)):
            name = f"r{row}c{col}"
            group = band[col] if row == 1 else None
            high = "jade" if group == "B" else "edge"
            p = a.Terminal("p", "north", (x + 4, y + 8), high)
            n = a.Terminal("n", "south", (x + 4, y), "base")
            units.append(
                a.Unit(
                    name,
                    group,
                    "tile",
                    a.Box(x, y, x + 8, y + 8),
                    "R0",
                    1,
                    "tokens",
                    (2 * x + 8, 2 * y + 8),
                    (n, p),
                )
            )
            crown = c.Port(name + "_p", high, "across", c.Box(x + 3, y + 6, x + 5, y + 8), p.point)
            base = c.Port(name + "_n", "base", "across", c.Box(x + 3, y, x + 5, y + 2), n.point)
            contacts.extend(
                (ar.Contact(name, "p", "positive", crown), ar.Contact(name, "n", "negative", base))
            )
            blocks.append(c.Obstacle(name, "across", c.Box(x + 1, y + 3, x + 3, y + 5)))
    return tuple(units), tuple(contacts), tuple(blocks)


def registration() -> ar.Registration:
    _, contacts, blocks = inventory()
    return ar.Registration(
        source_sha256="1" * 64,
        rule_pack_sha256="2" * 64,
        array_rules=a.Registration(
            "tile",
            4,
            8,
            8,
            4,
            4,
            1,
            "tokens",
            (a.Access("p", "north", (4, 8)), a.Access("n", "south", (4, 0))),
            "R0",
            (8, 8),
            0,
        ),
        request=a.ArrayRequest(
            1,
            4,
            (8, 8),
            a.Box(8, 8, 76, 40),
            (a.Group("A", 2, ("edge", "base")), a.Group("B", 2, ("jade", "base"))),
            ("edge", "base"),
        ),
        channel_rules=c.Registration(
            4,
            (c.Metal("across", "H", 2, 1, 4, 1), c.Metal("up", "V", 2, 1, 4, 1)),
            c.ViaRule(2, 0, 0, 1),
            2,
        ),
        outline=c.Box(0, 0, 84, 48),
        positive_terminal="p",
        negative_terminal="n",
        contacts=contacts,
        obstacles=blocks,
        max_states=1800,
        external_ports=(
            c.Port("out_edge", "edge", "across", c.Box(3, 15, 5, 17), (4, 16)),
            c.Port("out_base", "base", "across", c.Box(3, 7, 5, 9), (4, 8)),
            c.Port("out_jade", "jade", "up", c.Box(35, 43, 37, 45), (36, 44)),
        ),
        signals=(
            ar.Signal("jade", "sensitive"),
            ar.Signal("edge", "control"),
            ar.Signal("base", "signal"),
        ),
    )


def observed_route() -> c.Route:
    # Recorded runs in a different enumeration and traversal order from the planner.
    wires: list[c.Wire] = []
    vias: list[c.Via] = []
    for net, y, x0, x1 in (
        ("base", 8, 4, 72),
        ("base", 20, 12, 72),
        ("base", 32, 12, 72),
        ("edge", 16, 4, 72),
        ("edge", 28, 12, 24),
        ("edge", 28, 60, 72),
        ("edge", 40, 12, 36),
        ("edge", 40, 48, 72),
        ("jade", 28, 36, 48),
        ("jade", 44, 36, 40),
    ):
        wires.extend(c.Wire(net, "across", (x + 4, y), (x, y), 2) for x in range(x0, x1, 4))
    for net, x, y0, y1 in (
        ("base", 16, 8, 32),
        ("edge", 12, 16, 40),
        ("edge", 60, 16, 40),
        ("jade", 40, 28, 44),
    ):
        wires.extend(c.Wire(net, "up", (x, y + 4), (x, y), 2) for y in range(y0, y1, 4))
    for net, x, ys in (
        ("base", 16, (8, 20, 32)),
        ("edge", 12, (16, 28, 40)),
        ("edge", 60, (16, 28, 40)),
        ("jade", 40, (28, 44)),
        ("jade", 36, (44,)),
    ):
        for y in ys:
            cut = c.Box(x - 1, y - 1, x + 1, y + 1)
            vias.append(c.Via(net, (x, y), cut, c.Landing(net, cut), c.Landing(net, cut)))
    return c.Route(tuple(wires), tuple(vias))


class ArrayRouteTests(unittest.TestCase):
    reg: ar.Registration
    plan: ar.Plan
    image: ar.Readback

    @classmethod
    def setUpClass(cls) -> None:
        cls.reg = registration()
        cls.plan = ar.plan_array_routes(cls.reg, trusted_registration_sha256=cls.reg.sha256)
        units, contacts, blocks = inventory()
        read = registration()
        cls.image = ar.Readback(
            cls.plan.sha256,
            "3" * 64,
            "3" * 64,
            "4" * 64,
            "5" * 64,
            units[::-1],
            contacts[::-1],
            read.external_ports[::-1],
            read.signals[::-1],
            blocks[::-1],
            observed_route(),
        )

    def review(self, observed: ar.Readback) -> ar.Review:
        return ar.check_reopened(
            self.reg,
            self.plan,
            observed,
            trusted_plan_sha256=self.plan.sha256,
            trusted_saved_layout_sha256=self.image.saved_layout_sha256,
            trusted_readback_sha256=observed.sha256,
        )

    def test_explicit_controls_and_guarded_external_ports(self) -> None:
        self.assertNotEqual(self.image.route, self.plan.route)
        result = self.review(self.image)
        self.assertTrue(result.ok, result)
        self.assertEqual(result.array_review.max_centroid_difference, 0)
        self.assertEqual(sum(item.vias for item in result.channel_review.lengths), 12)

    def test_sensitive_switching_requires_positive_registration(self) -> None:
        sensitive, control, base = self.reg.signals
        for switching in (control, replace(control, role="clock")):
            for spacing in (0, -1, True):
                signals = (sensitive, switching, base)
                rules = replace(self.reg.channel_rules, sensitive_clock_spacing=spacing)
                reg = replace(self.reg, signals=signals, channel_rules=rules)
                with self.assertRaisesRegex(ValueError, "missing_control_isolation"):
                    ar.plan_array_routes(reg, trusted_registration_sha256=reg.sha256)
                # Even a retained plan and readback from an older registration
                # cannot make zero isolation valid for this pair of roles.
                plan = replace(self.plan, registration_sha256=reg.sha256)
                image = replace(self.image, plan_sha256=plan.sha256, signals=signals)
                with self.assertRaisesRegex(ValueError, "missing_control_isolation"):
                    ar.check_reopened(
                        reg,
                        plan,
                        image,
                        trusted_plan_sha256=plan.sha256,
                        trusted_saved_layout_sha256=image.saved_layout_sha256,
                        trusted_readback_sha256=image.sha256,
                    )

    def test_control_without_sensitive_net_requires_no_extra_clearance(self) -> None:
        sensitive, control, base = self.reg.signals
        reg = replace(
            self.reg,
            signals=(replace(sensitive, role="signal"), control, base),
            channel_rules=replace(self.reg.channel_rules, sensitive_clock_spacing=0),
        )
        self.assertTrue(
            ar.plan_array_routes(reg, trusted_registration_sha256=reg.sha256).route.wires
        )

    def test_reversed_wire_is_equivalent_but_an_added_copy_is_not(self) -> None:
        route = self.image.route
        first, *others = route.wires
        reverse = replace(first, start=first.end, end=first.start)
        flipped = replace(route, wires=(*others, reverse))
        self.assertTrue(self.review(replace(self.image, route=flipped)).ok)
        duplicate = replace(route, wires=(*route.wires, reverse))
        review = self.review(replace(self.image, route=duplicate))
        self.assertTrue(review.channel_review.ok)
        self.assertFalse(review.route_matches)
        self.assertFalse(review.ok)

    def test_no_guessed_plate_or_dummy_connections(self) -> None:
        r = self.reg
        first, *others = r.contacts
        self.assertEqual(first.unit, "r0c0")
        for wrong in (
            replace(r, contacts=tuple(others)),
            replace(r, contacts=(*r.contacts, first)),
            replace(r, negative_terminal="p"),
            replace(r, external_ports=r.external_ports[1:]),
            replace(r, signals=r.signals[1:]),
            replace(r, signals=(*r.signals, r.signals[0])),
            replace(r, max_states=1),
        ):
            with self.assertRaises(ValueError):
                ar.plan_array_routes(wrong, trusted_registration_sha256=wrong.sha256)
        for wrong_port in (
            replace(first.port, net="base"),
            replace(first.port, layer="unknown"),
            replace(first.port, access=(12, 12)),
            replace(first.port, box=c.Box(11, 14, 13, 18)),
        ):
            wrong = replace(r, contacts=(replace(first, port=wrong_port), *others))
            with self.assertRaises(ValueError):
                ar.plan_array_routes(wrong, trusted_registration_sha256=wrong.sha256)

    def test_independent_provenance_required(self) -> None:
        image = self.image
        with self.assertRaises(ValueError):
            ar.plan_array_routes(
                replace(self.reg, rule_pack_sha256="d" * 64),
                trusted_registration_sha256=self.reg.sha256,
            )
        for changed in (
            replace(image, plan_sha256="e" * 64),
            replace(image, reopened_layout_sha256="e" * 64),
            replace(image, saved_layout_sha256="9" * 64, reopened_layout_sha256="9" * 64),
            replace(image, reopen_receipt_sha256=image.save_receipt_sha256),
            replace(image, save_receipt_sha256="0" * 64),
        ):
            with self.assertRaises(ValueError):
                self.review(changed)
        for reg, plan, observed in (
            (replace(self.reg, source_sha256="7" * 64), self.plan, image),
            (self.reg, replace(self.plan, route=c.Route()), image),
            (self.reg, self.plan, replace(image, save_receipt_sha256="7" * 64)),
        ):
            with self.assertRaises(ValueError):
                ar.check_reopened(
                    reg,
                    plan,
                    observed,
                    trusted_plan_sha256=self.plan.sha256,
                    trusted_saved_layout_sha256=image.saved_layout_sha256,
                    trusted_readback_sha256=image.sha256,
                )

    def test_valid_receipt_cannot_hide_contact_or_role_drift(self) -> None:
        image = self.image
        terminal, *others = image.contacts
        base, control, quiet = image.signals
        for tampered in (
            replace(image, signals=(base, replace(control, role="clock"), quiet)),
            replace(image, contacts=(replace(terminal, polarity="positive"), *others)),
            replace(image, contacts=(replace(terminal, terminal="wrong"), *others)),
            replace(image, contacts=tuple(others)),
            replace(image, contacts=(*image.contacts, terminal)),
            replace(image, external_ports=image.external_ports[:-1]),
            replace(image, obstacles=image.obstacles[1:]),
        ):
            result = self.review(tampered)
            self.assertFalse(result.bindings_match)
            self.assertFalse(result.ok)
        port = replace(terminal.port, layer="up")
        moved = replace(image, contacts=(replace(terminal, port=port), *others))
        self.assertFalse(self.review(moved).channel_review.ok)

    def test_observed_plate_binding_cannot_be_supplied_by_the_channel_plan(self) -> None:
        first, *others = self.image.units
        n, p = first.terminals
        for wrong in ((p,), (n, n), (replace(n, net=p.net), p)):
            result = self.review(
                replace(self.image, units=(replace(first, terminals=wrong), *others))
            )
            self.assertTrue(result.channel_review.ok)
            self.assertFalse(result.array_review.passed)
            self.assertFalse(result.ok)

    def test_assembly_and_conductor_multiplicity_are_both_measured(self) -> None:
        image = self.image
        self.assertFalse(self.review(replace(image, units=image.units[1:])).array_review.passed)
        route = image.route
        double = replace(route, wires=(*route.wires, route.wires[0]))
        duplicated = self.review(replace(image, route=double))
        self.assertTrue(duplicated.channel_review.ok)
        self.assertFalse(duplicated.route_matches)
        self.assertFalse(duplicated.ok)
        for damaged in (
            replace(route, wires=route.wires[1:]),
            replace(route, vias=route.vias[1:]),
            replace(route, vias=(*route.vias, route.vias[0])),
            replace(route, wires=(replace(route.wires[0], layer="up"), *route.wires[1:])),
        ):
            self.assertFalse(self.review(replace(image, route=damaged)).channel_review.ok)
