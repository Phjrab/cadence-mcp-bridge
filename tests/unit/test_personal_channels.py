"""Synthetic coverage for channel routing and independent observation checks."""

import unittest
from dataclasses import replace

from cadence_mcp_bridge.personal_channels import (
    Box,
    Landing,
    Metal,
    Net,
    Obstacle,
    Port,
    Problem,
    Registration,
    Review,
    Route,
    Via,
    ViaRule,
    Wire,
    plan_channels,
)
from cadence_mcp_bridge.personal_channels import (
    check_reopened as audit_reopened,
)


def registration() -> Registration:
    return Registration(
        2,
        (Metal("h", "H", 2, 1, 4, 1), Metal("v", "V", 2, 1, 4, 1)),
        ViaRule(2, 1, 1, 2),
        3,
    )


def pin(name: str, net: str, layer: str, x: int, y: int) -> Port:
    return Port(name, net, layer, Box(x - 1, y - 1, x + 1, y + 1), (x, y))


def channel() -> Problem:
    return Problem(
        Box(0, 0, 20, 20),
        (Net("a"),),
        (pin("left", "a", "h", 2, 4), pin("top", "a", "v", 12, 12)),
    )


def codes(review: Review) -> set[str]:
    return {finding.code for finding in review.findings}


def check_reopened(reg: Registration, problem: Problem, route: Route) -> Review:
    pins_in_saved_fixture = tuple(replace(port, box=replace(port.box)) for port in problem.ports)
    return audit_reopened(reg, problem, route, observed_ports=pins_in_saved_fixture)


def elbow() -> Route:
    """Independent saved geometry for channel(), with no calls to the planner."""
    return Route(
        (Wire("a", "h", (2, 4), (12, 4), 2), Wire("a", "v", (12, 4), (12, 12), 2)),
        (
            Via(
                "a",
                (12, 4),
                Box(11, 3, 13, 5),
                Landing("a", Box(10, 2, 14, 6)),
                Landing("a", Box(10, 2, 14, 6)),
            ),
        ),
    )


class ChannelTests(unittest.TestCase):
    def require_route(self, route: Route | None) -> Route:
        if route is None:
            self.fail("expected a complete route")
        return route

    def test_routes_two_layers_and_independently_measures_observation(self) -> None:
        reg, problem = registration(), channel()
        plan = plan_channels(reg, problem)
        self.assertEqual(plan.reason, "routed")
        route = self.require_route(plan.route)
        observed = elbow()
        result = check_reopened(reg, problem, observed)
        self.assertTrue(result.ok, result.findings)
        self.assertTrue(check_reopened(reg, problem, route).ok)
        self.assertEqual(result.lengths[0].centerline_by_layer, (("h", 10), ("v", 8)))
        self.assertEqual(result.lengths[0].vias, 1)

    def test_multiterminal_and_overlap_deduplicated(self) -> None:
        reg, problem = registration(), channel()
        problem = replace(problem, ports=(*problem.ports, pin("middle", "a", "h", 8, 4)))
        plan = plan_channels(reg, problem)
        self.assertEqual(plan.reason, "routed")
        route = self.require_route(plan.route)
        expected = check_reopened(reg, problem, route)
        duplicate = replace(route, wires=(*route.wires, Wire("a", "h", (4, 4), (10, 4), 2)))
        actual = check_reopened(reg, problem, duplicate)
        self.assertTrue(actual.ok, actual.findings)
        self.assertEqual(actual.lengths, expected.lengths)

    def test_hard_obstacle_detour(self) -> None:
        reg = registration()
        problem = Problem(
            Box(0, 0, 20, 16),
            (Net("a"),),
            (pin("left", "a", "h", 2, 6), pin("right", "a", "h", 16, 6)),
            (Obstacle("wall", "h", Box(8, 5, 11, 7)),),
        )
        plan = plan_channels(reg, problem)
        self.assertEqual(plan.reason, "routed", plan)
        audit = check_reopened(reg, problem, self.require_route(plan.route))
        self.assertTrue(audit.ok, audit.findings)
        self.assertGreater(dict(audit.lengths[0].centerline_by_layer)["v"], 0)
        self.assertTrue(
            codes(check_reopened(reg, problem, Route((Wire("a", "h", (2, 6), (16, 6), 2),))))
            >= {"obstacle_clearance"}
        )

    def test_finite_search_and_fixed_order_failure_are_distinct(self) -> None:
        problem = replace(channel(), max_states=1)
        stopped = plan_channels(registration(), problem)
        self.assertEqual((stopped.reason, stopped.states, stopped.route), ("search_limit", 1, None))
        tiny = Problem(
            Box(0, 0, 10, 4),
            (Net("a"),),
            (pin("left", "a", "h", 2, 2), pin("right", "a", "h", 8, 2)),
            (
                Obstacle("wall", "h", Box(4, 0, 6, 4)),
                Obstacle("other_wall", "v", Box(4, 0, 6, 4)),
            ),
        )
        denied = plan_channels(registration(), tiny)
        self.assertEqual(denied.reason, "no_accepted_path_in_fixed_order")
        self.assertIsNone(denied.route)

    def test_missing_landing_and_bad_enclosure_cannot_bridge_layers(self) -> None:
        reg, problem = registration(), channel()
        route = self.require_route(plan_channels(reg, problem).route)
        via = route.vias[0]
        for upper, reason in [
            (None, "via_landing"),
            (Landing("a", via.cut), "via_enclosure"),
        ]:
            with self.subTest(reason=reason):
                observed = replace(route, vias=(replace(via, upper=upper),))
                self.assertTrue(
                    codes(check_reopened(reg, problem, observed))
                    >= {reason, "open_net", "disconnected_metal"}
                )

    def test_wire_geometry_area_and_pin_reach(self) -> None:
        reg, problem = registration(), channel()
        reg = replace(reg, layers=(replace(reg.layers[0], min_area=30), reg.layers[1]))
        observed = Route(
            (
                Wire("a", "h", (2, 4), (6, 4), 2),
                Wire("a", "h", (4, 4), (8, 4), 2),
                Wire("a", "h", (2, 4), (6, 4), 2),
                Wire("a", "h", (16, 3), (16, 7), 4),
                Wire("a", "h", (12, 12), (14, 14), 2),
            )
        )
        review = check_reopened(reg, problem, observed)
        self.assertTrue(
            codes(review)
            >= {
                "open_net",
                "pin_unreached",
                "metal_min_area",
                "metal_direction",
                "metal_width",
                "wire_grid",
                "unsupported_wire_geometry",
            }
        )
        area = [item for item in review.findings if item.code == "metal_min_area"]
        self.assertIn(("wire:0",), [item.objects for item in area])

    def test_sensitive_clock_spacing_on_other_layer_and_same_layer_short(self) -> None:
        reg = registration()
        problem = Problem(
            Box(0, 0, 24, 24),
            (Net("quiet", "sensitive"), Net("tick", "clock")),
            (
                pin("ql", "quiet", "h", 2, 6),
                pin("qr", "quiet", "h", 20, 6),
                pin("cb", "tick", "v", 12, 2),
                pin("ct", "tick", "v", 12, 16),
            ),
        )
        quiet = Wire("quiet", "h", (2, 6), (20, 6), 2)
        crossing = Wire("tick", "v", (12, 2), (12, 16), 2)
        audit = check_reopened(reg, problem, Route((quiet, crossing)))
        self.assertEqual(codes(audit), {"sensitive_clock_spacing"})
        self.assertIn(
            "short",
            codes(
                check_reopened(
                    reg,
                    problem,
                    Route(
                        (
                            quiet,
                            crossing,
                            Wire("tick", "h", (8, 6), (12, 6), 2),
                        )
                    ),
                )
            ),
        )

    def test_metal_spacing_and_via_cut_spacing(self) -> None:
        reg = registration()
        reg = replace(reg, layers=(replace(reg.layers[0], spacing=3), reg.layers[1]))
        problem = Problem(
            Box(0, 0, 24, 24),
            (Net("a"), Net("b")),
            (
                pin("al", "a", "h", 2, 6),
                pin("ar", "a", "h", 20, 6),
                pin("bl", "b", "h", 2, 10),
                pin("br", "b", "h", 20, 10),
            ),
        )
        observation = Route(
            (Wire("a", "h", (2, 6), (20, 6), 2), Wire("b", "h", (2, 10), (20, 10), 2)),
            (
                Via("a", (8, 6), Box(7, 5, 9, 7), None, None),
                Via("a", (10, 6), Box(9, 5, 11, 7), None, None),
            ),
        )
        self.assertTrue(
            codes(check_reopened(reg, problem, observation)) >= {"metal_spacing", "via_spacing"}
        )

    def test_invalid_registered_access_and_unsupported_layer(self) -> None:
        reg, problem = registration(), channel()
        with self.assertRaisesRegex(ValueError, "Invalid port"):
            plan_channels(
                reg,
                replace(
                    problem,
                    ports=(replace(problem.ports[0], access=(3, 4)), problem.ports[1]),
                ),
            )
        with self.assertRaisesRegex(ValueError, "horizontal and vertical"):
            plan_channels(
                replace(reg, layers=(reg.layers[0], replace(reg.layers[1], direction="H"))),
                problem,
            )

    def test_invalid_fixed_geometry_and_observation_cap(self) -> None:
        reg, problem = registration(), channel()
        obstacle = Obstacle("covered_pin", "h", problem.ports[0].box)
        self.assertEqual(
            plan_channels(reg, replace(problem, obstacles=(obstacle,))).reason,
            "invalid_fixed_geometry",
        )
        wire = Wire("a", "h", (2, 4), (6, 4), 2)
        review = check_reopened(reg, problem, Route((wire,) * 1025))
        self.assertEqual(codes(review), {"observation_limit"})
        self.assertFalse(review.ok)

    def test_reopened_inventory_rejects_a_moved_or_missing_pin(self) -> None:
        reg, problem = registration(), channel()
        plan = plan_channels(reg, problem)
        route = self.require_route(plan.route)
        pin0, pin1 = problem.ports
        moved = replace(pin0, box=pin0.box.expand(1))
        audit = audit_reopened(reg, problem, route, observed_ports=(moved,))
        self.assertEqual(codes(audit), {"missing_observed_port", "observed_port_mismatch"})
        self.assertEqual(audit.lengths, ())
        swapped = audit_reopened(reg, problem, route, observed_ports=(pin1, pin0))
        self.assertTrue(swapped.ok)

    def test_via_can_physically_short_different_landing_nets(self) -> None:
        reg, problem = registration(), channel()
        problem = replace(
            problem,
            nets=(*problem.nets, Net("b")),
            ports=(
                *problem.ports,
                pin("bl", "b", "h", 2, 16),
                pin("br", "b", "h", 16, 16),
            ),
        )
        cut = Box(11, 3, 13, 5)
        observation = Route(
            vias=(
                Via(
                    "a",
                    (12, 4),
                    cut,
                    Landing("a", cut.expand(1)),
                    Landing("b", cut.expand(1)),
                ),
            )
        )
        review = check_reopened(reg, problem, observation)
        self.assertTrue(codes(review) >= {"via_landing_net", "short", "open_net"})

    def test_only_via_slot_is_reused_for_both_branches(self) -> None:
        reg = registration()
        src = pin("source", "ink", "h", 2, 8)
        north, south = pin("north", "ink", "v", 6, 14), pin("south", "ink", "v", 6, 2)
        problem = Problem(
            Box(0, 0, 8, 16),
            (Net("ink"),),
            (src, north, south),
            (Obstacle("block", "v", Box(0, 0, 3, 16)),),
        )
        for pins in ((src, north, south), (src, south, north)):
            trial = replace(problem, ports=pins)
            plan = plan_channels(reg, trial)
            route = self.require_route(plan.route)
            self.assertEqual([v.at for v in route.vias], [(6, 8)])
            audit = check_reopened(reg, trial, route)
            self.assertTrue(audit.ok, audit)
            self.assertEqual(audit.lengths[0].centerline_by_layer, (("h", 4), ("v", 12)))
        first = plan_channels(reg, replace(problem, ports=(src, north)))
        self.require_route(first.route)
        limited = plan_channels(reg, replace(problem, max_states=first.states))
        self.assertEqual(
            (limited.reason, limited.states, limited.route), ("search_limit", first.states, None)
        )

    def test_cut_can_short_crossing_wires_even_with_an_incomplete_landing(self) -> None:
        reg = registration()
        problem = Problem(
            Box(0, 0, 20, 20),
            (Net("river"), Net("trail")),
            (
                pin("l", "river", "h", 2, 8),
                pin("r", "river", "h", 18, 8),
                pin("d", "trail", "v", 10, 2),
                pin("u", "trail", "v", 10, 18),
            ),
        )
        crossing = Route(
            (Wire("river", "h", (2, 8), (18, 8), 2), Wire("trail", "v", (10, 2), (10, 18), 2))
        )
        self.assertTrue(check_reopened(reg, problem, crossing).ok)
        cut = Box(9, 7, 11, 9)
        incomplete = Via("river", (10, 8), cut, Landing("river", cut), None)
        damaged = replace(crossing, vias=(incomplete,))
        self.assertTrue(
            {"via_landing", "via_enclosure", "short"}
            <= codes(check_reopened(reg, problem, damaged))
        )
        self.assertIn("open_net", codes(check_reopened(reg, channel(), replace(elbow(), vias=()))))

    def test_floating_pad_bad_cut_and_missing_via_side_are_distinct(self) -> None:
        reg, problem, route = registration(), channel(), elbow()
        cut = Box(1, 3, 3, 5)
        pad = Landing("a", cut.expand(1))
        stub = Via("a", (2, 4), cut, pad, pad)
        audit = check_reopened(reg, problem, replace(route, vias=(*route.vias, stub)))
        self.assertEqual(codes(audit), {"unconnected_via_landing"})
        self.assertEqual(audit.findings[0].objects, ("via:1:v",))
        via = route.vias[0]
        for changed, reason in (
            (replace(via, at=(11, 4)), "via_cut"),
            (replace(via, cut=Box(11, 3, 13, 4)), "via_cut"),
            (replace(via, lower=None), "via_landing"),
            (replace(via, upper=Landing("a", via.cut)), "via_enclosure"),
            (replace(via, net="absent"), "unknown_via_binding"),
        ):
            with self.subTest(changed=changed):
                result = check_reopened(reg, problem, replace(route, vias=(changed,)))
                self.assertTrue({reason, "open_net"} <= codes(result), result)

    def test_corner_only_contact_is_not_an_electrical_path(self) -> None:
        reg = registration()
        first = Wire("a", "h", (2, 4), (6, 4), 2)
        for y, connected in ((4, True), (6, False)):
            problem = Problem(
                Box(0, 0, 18, 10),
                (Net("a"),),
                (pin("start", "a", "h", 2, 4), pin("end", "a", "h", 14, y)),
            )
            route = Route((first, Wire("a", "h", (14, y), (8, y), 2)))
            result = check_reopened(reg, problem, route)
            self.assertEqual(result.ok, connected)
            if not connected:
                self.assertTrue({"open_net", "disconnected_metal"} <= codes(result))

    def test_clock_spacing_measures_landing_edges_on_both_layers(self) -> None:
        problem = replace(
            channel(),
            nets=(Net("a", "sensitive"), Net("tick", "clock")),
            ports=(*channel().ports, pin("t0", "tick", "h", 2, 10), pin("t1", "tick", "h", 6, 10)),
        )
        route = replace(elbow(), wires=(*elbow().wires, Wire("tick", "h", (2, 10), (6, 10), 2)))
        self.assertTrue(check_reopened(registration(), problem, route).ok)
        reg = replace(registration(), sensitive_clock_spacing=4)
        too_close = check_reopened(reg, problem, route)
        self.assertEqual(codes(too_close), {"sensitive_clock_spacing"})
        touched = {o for f in too_close.findings for o in f.objects if o.startswith("via:")}
        self.assertEqual(touched, {"via:0:h", "via:0:v"})
        detour = self.require_route(plan_channels(reg, problem).route)
        self.assertNotIn((12, 4), {via.at for via in detour.vias})
        self.assertTrue(check_reopened(reg, problem, detour).ok)
        blocked = plan_channels(replace(reg, sensitive_clock_spacing=5), problem)
        self.assertEqual(
            (blocked.reason, blocked.route, blocked.states), ("invalid_fixed_geometry", None, 0)
        )
        self.assertIn("sensitive_clock_spacing", {f.code for f in blocked.findings})

    def test_zero_keepout_still_forbids_touching_an_obstacle(self) -> None:
        reg = registration()
        reg = replace(reg, layers=(replace(reg.layers[0], obstacle_spacing=0), reg.layers[1]))
        problem = Problem(
            Box(0, 0, 18, 10),
            (Net("a"),),
            (pin("l", "a", "h", 2, 4), pin("r", "a", "h", 14, 4)),
            (Obstacle("wall", "h", Box(6, 5, 10, 7)),),
        )
        route = Route((Wire("a", "h", (2, 4), (14, 4), 2),))
        self.assertIn("obstacle_clearance", codes(check_reopened(reg, problem, route)))
        other_layer = replace(problem, obstacles=(replace(problem.obstacles[0], layer="v"),))
        self.assertTrue(check_reopened(reg, other_layer, route).ok)
        # The via landing, not the narrow vertical wire, meets this obstruction.
        edge = replace(channel(), obstacles=(Obstacle("edge", "v", Box(9, 2, 10, 4)),))
        errors = check_reopened(reg, edge, elbow()).findings
        self.assertIn(
            ("via:0:v", "edge"), [e.objects for e in errors if e.code == "obstacle_clearance"]
        )

    def test_observed_inventory_checks_numeric_types_and_rejects_aliasing(self) -> None:
        reg, problem, route = registration(), channel(), elbow()
        source, target = problem.ports
        alias = replace(source, box=replace(source.box, x0=True))
        self.assertEqual(source, alias)
        result = audit_reopened(reg, problem, route, observed_ports=(alias, target))
        self.assertEqual(codes(result), {"observed_port_mismatch"})
        self.assertEqual(result.lengths, ())
        duplicate = audit_reopened(reg, problem, route, observed_ports=(source, target, source))
        self.assertEqual(codes(duplicate), {"invalid_observed_port_inventory"})
        self.assertEqual(duplicate.lengths, ())
        for wire, reason in (
            (replace(route.wires[0], layer="absent"), "unknown_wire_binding"),
            (replace(route.wires[0], start=(True, 4)), "wire_coordinates"),
            (replace(route.wires[0], end=(1 << 31, 4)), "wire_coordinates"),
            (replace(route.wires[0], start=(0, 4)), "outside_outline"),
        ):
            with self.subTest(reason=reason, wire=wire):
                changed = replace(route, wires=(wire, route.wires[1]))
                self.assertIn(reason, codes(check_reopened(reg, problem, changed)))

    def test_bounded_grid_outline_and_integer_rule_limits(self) -> None:
        reg, problem = registration(), channel()
        for bad in (
            replace(reg, grid=True),
            replace(reg, sensitive_clock_spacing=1 << 31),
            replace(reg, via=replace(reg.via, cut_size=3)),
            replace(reg, via=replace(reg.via, upper_enclosure=False)),
            replace(reg, layers=(reg.layers[0], replace(reg.layers[1], min_area=1 << 62))),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                plan_channels(bad, problem)
        for invalid in (
            replace(problem, outline=Box(0, 0, 128, 126)),
            replace(problem, outline=Box(-(1 << 31), 0, 20, 20)),
            replace(problem, max_states=50_001),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                plan_channels(reg, invalid)
        exact = replace(problem, outline=Box(0, 0, 126, 126), max_states=50_000)
        route = self.require_route(plan_channels(reg, exact).route)
        self.assertTrue(check_reopened(reg, exact, route).ok)


if __name__ == "__main__":
    unittest.main()
