"""Synthetic regression tests for common-centroid placement and reopen review."""

import json
import unittest
from dataclasses import replace
from fractions import Fraction

from cadence_mcp_bridge.personal_array import (
    Access,
    ArrayRequest,
    Box,
    Group,
    Registration,
    Review,
    Terminal,
    Unit,
    UnsupportedArray,
    check_reopened,
    plan_array,
)

REGISTRATION = Registration(
    variant="cap_unit",
    grid=2,
    width=4,
    height=4,
    gap_x=2,
    gap_y=4,
    unit_value=3,
    value_unit="quanta",
    terminals=(Access("p", "west", (0, 2)), Access("n", "east", (4, 2))),
    orientation="R0",
    effective_center2=(3, 5),
    max_centroid_delta=0,
)

REQUEST = ArrayRequest(
    rows=2,
    columns=3,
    origin=(-2, 4),
    outline=Box(-4, 0, 30, 34),
    groups=(Group("A", 2, ("a_input", "common")), Group("B", 4, ("b_input", "common"))),
    dummy_nets=("quiet", "quiet"),
)


class ArrayTests(unittest.TestCase):
    def assert_unsupported(
        self, reason: str, reg: Registration = REGISTRATION, request: ArrayRequest = REQUEST
    ) -> None:
        with self.assertRaises(UnsupportedArray) as raised:
            plan_array(reg, request)
        self.assertEqual(raised.exception.reason, reason)

    def test_two_groups_use_same_effective_centroid_and_complete_border(self) -> None:
        units = plan_array(REGISTRATION, REQUEST)
        by_name = {unit.name: unit for unit in units}
        self.assertEqual(len(units), 20)
        self.assertEqual(sum(unit.group is None for unit in units), 14)
        for row in range(4):
            for col in range(5):
                expected_dummy = row in (0, 3) or col in (0, 4)
                self.assertEqual(by_name[f"r{row}c{col}"].group is None, expected_dummy)
        for row in (1, 2):
            for col in (1, 2, 3):
                self.assertEqual(
                    by_name[f"r{row}c{col}"].group,
                    by_name[f"r{3 - row}c{4 - col}"].group,
                )
        report = check_reopened(REGISTRATION, REQUEST, tuple(reversed(units)))
        self.assertTrue(report.passed, report.findings)
        self.assertEqual(report.group_counts, (("A", 2), ("B", 4)))
        self.assertEqual(report.max_centroid_difference, 0)
        expected = (Fraction(23, 2), Fraction(37, 2))
        self.assertEqual(report.centroids, (("A", *expected), ("B", *expected)))

    def test_single_odd_group_owns_center_and_two_other_groups_are_checked(self) -> None:
        request = replace(
            REQUEST,
            rows=3,
            outline=Box(-4, 0, 30, 42),
            groups=(
                Group("A", 2, ("a", "common")),
                Group("B", 3, ("b", "common")),
                Group("C", 4, ("c", "common")),
            ),
        )
        units = plan_array(REGISTRATION, request)
        center = next(unit for unit in units if unit.name == "r2c2")
        self.assertEqual(center.group, "B")
        self.assertTrue(check_reopened(REGISTRATION, request, units).passed)

    def test_unsupported_group_parity_fill_orientation_and_size(self) -> None:
        self.assert_unsupported(
            "multiple_odd_groups_need_another_scheme",
            request=replace(REQUEST, groups=(Group("A", 3, ("a", "n")), Group("B", 3, ("b", "n")))),
        )
        self.assert_unsupported(
            "at_least_two_groups_required",
            request=replace(REQUEST, groups=(Group("A", 6, ("a", "b")),)),
        )
        self.assert_unsupported("active_sites_must_be_filled", request=replace(REQUEST, columns=4))
        self.assert_unsupported(
            "orientation_not_supported", reg=replace(REGISTRATION, orientation="R180")
        )
        self.assert_unsupported("site_limit_exceeded", request=replace(REQUEST, rows=100))
        self.assert_unsupported(
            "array_does_not_fit_outline",
            request=replace(REQUEST, outline=Box(-4, 0, 20, 30)),
        )

    def test_invalid_registration_grid_value_and_terminal_access(self) -> None:
        for reg, reason in (
            (replace(REGISTRATION, width=5), "grid aligned"),
            (replace(REGISTRATION, unit_value=True), "unit value"),
            (replace(REGISTRATION, effective_center2=(9, 3)), "outside"),
            (
                replace(
                    REGISTRATION,
                    terminals=(Access("p", "west", (2, 2)), REGISTRATION.terminals[1]),
                ),
                "grid and side",
            ),
        ):
            with self.subTest(reg=reg), self.assertRaisesRegex(ValueError, reason):
                plan_array(reg, REQUEST)
        self.assert_unsupported(
            "two_distinct_terminals_required",
            reg=replace(REGISTRATION, terminals=(REGISTRATION.terminals[0],)),
        )
        with self.assertRaisesRegex(ValueError, "grid aligned"):
            plan_array(REGISTRATION, replace(REQUEST, origin=(1, 4)))

    def test_reopen_checks_missing_duplicate_unexpected_dummy_and_counts(self) -> None:
        units = plan_array(REGISTRATION, REQUEST)
        skipped = {"r0c0", "r1c1"}
        candidate = tuple(unit for unit in units if unit.name not in skipped)
        bad = replace(candidate[0], name="external", group="Z")
        review = check_reopened(REGISTRATION, REQUEST, (*candidate, candidate[0], bad))
        codes = {finding.code for finding in review.findings}
        self.assertFalse(review.passed)
        self.assertTrue(
            {
                "duplicate_unit",
                "unexpected_unit",
                "missing_dummy",
                "missing_unit",
                "group_count_mismatch",
                "unexpected_group",
            }
            <= codes
        )
        modified = (replace(units[0], group="A"), *units[1:])
        dummy_review = check_reopened(REGISTRATION, REQUEST, modified)
        self.assertIn("dummy_border_mismatch", {finding.code for finding in dummy_review.findings})

    def test_reopen_checks_spacing_overlap_enclosure_and_grid(self) -> None:
        units = plan_array(REGISTRATION, REQUEST)
        shifted = replace(units[0], box=Box(-1, 4, 3, 8))
        review = check_reopened(REGISTRATION, REQUEST, (shifted, *units[1:]))
        self.assertTrue(
            {"off_grid", "spacing", "placement_mismatch"}
            <= {finding.code for finding in review.findings}
        )
        overlap = replace(units[0], box=units[1].box)
        outside = replace(units[-1], box=Box(30, 30, 34, 34))
        review = check_reopened(REGISTRATION, REQUEST, (overlap, *units[1:-1], outside))
        self.assertTrue({"overlap", "outside_outline"} <= {f.code for f in review.findings})

    def test_reopen_checks_effective_value_and_both_terminal_bindings(self) -> None:
        units = plan_array(REGISTRATION, REQUEST)
        index = next(index for index, unit in enumerate(units) if unit.group == "A")
        unit = units[index]
        p, n = unit.terminals
        shifted = replace(
            unit,
            unit_value=4,
            orientation="R180",
            effective_center2=(
                unit.effective_center2[0] + 3,
                unit.effective_center2[1],
            ),
            terminals=(
                replace(p, net=n.net, side="north"),
                replace(n, net=p.net, point=p.point),
            ),
        )
        review = check_reopened(
            REGISTRATION, REQUEST, (*units[:index], shifted, *units[index + 1 :])
        )
        self.assertTrue(
            {
                "unit_value_mismatch",
                "orientation_mismatch",
                "effective_center_mismatch",
                "terminal_direction_mismatch",
                "terminal_position_mismatch",
                "terminal_net_mismatch",
                "centroid_mismatch",
            }
            <= {finding.code for finding in review.findings}
        )
        if review.max_centroid_difference is None:
            self.fail("all observed weights and centers are available")
        self.assertGreater(review.max_centroid_difference, 0)
        # Enumeration order is immaterial when the named connections are identical.
        reversed_terminals = replace(unit, terminals=(n, p))
        self.assertTrue(
            check_reopened(
                REGISTRATION,
                REQUEST,
                (*units[:index], reversed_terminals, *units[index + 1 :]),
            ).passed
        )

    def test_readback_missing_group_center_does_not_look_like_zero_error(self) -> None:
        units = plan_array(REGISTRATION, REQUEST)
        review = check_reopened(
            REGISTRATION, REQUEST, tuple(unit for unit in units if unit.group != "A")
        )
        self.assertIsNone(review.max_centroid_difference)
        self.assertIn("centroid_unavailable", {finding.code for finding in review.findings})

    def test_reject_ambiguous_accesses_and_undeclared_nets(self) -> None:
        p, n = REGISTRATION.terminals
        for pair in (
            (p, replace(n, name=p.name)),
            (p, replace(n, point=(4, 1))),
            (p, replace(n, side="north")),
            (replace(p, point=(0, 0)), replace(n, point=(0, 0), side="south")),
        ):
            with self.subTest(pair=pair), self.assertRaises(ValueError):
                plan_array(replace(REGISTRATION, terminals=pair), REQUEST)
        a, b = REQUEST.groups
        for request in (
            replace(REQUEST, groups=(a, replace(b, name=a.name))),
            replace(REQUEST, groups=(a, replace(b, nets=("loop", "loop")))),
            replace(REQUEST, groups=(a, replace(b, count=True))),
            replace(REQUEST, groups=(a, replace(b, count=6))),
            replace(REQUEST, dummy_nets=("quiet", "")),
            replace(REQUEST, dummy_nets=("quiet", "quiet\nnoise")),
            replace(REQUEST, rows=True),
            replace(REQUEST, origin=(False, 4)),
        ):
            with self.subTest(request=request), self.assertRaises(ValueError):
                plan_array(REGISTRATION, request)

    def test_zero_gap_requires_disjoint_access_or_same_net(self) -> None:
        p, n = REGISTRATION.terminals
        contact = replace(REGISTRATION, gap_x=0)
        self.assert_unsupported("conflicting_terminal_access", reg=contact)
        staggered = replace(contact, terminals=(replace(p, point=(0, 0)), n))
        units = plan_array(staggered, REQUEST)
        self.assertTrue(check_reopened(staggered, REQUEST, units).passed)
        vertical = replace(
            REGISTRATION,
            gap_y=0,
            terminals=(Access("lo", "south", (2, 0)), Access("hi", "north", (2, 4))),
        )
        self.assert_unsupported("conflicting_terminal_access", reg=vertical)

    def test_exact_outline_and_signed_coordinate_limits(self) -> None:
        limit = (1 << 31) - 1
        reg = replace(REGISTRATION, grid=1, unit_value=(1 << 63) - 1)
        origin = (-limit, limit - 28)
        outline = Box(*origin, -limit + 28, limit)
        request = replace(REQUEST, origin=origin, outline=outline)
        units = plan_array(reg, request)
        self.assertEqual(units[0].box.left, -limit)
        self.assertEqual(units[-1].box.top, limit)
        review = check_reopened(reg, request, units)
        self.assertTrue(review.passed, review.findings)
        self.assertEqual(
            review.centroids[0][1:], (-limit + Fraction(27, 2), limit - Fraction(27, 2))
        )
        self.assert_unsupported(
            "array_does_not_fit_outline", reg, replace(request, origin=(-limit, limit - 27))
        )
        for edge in ("left", "bottom", "right", "top"):
            change = 1 if edge in ("left", "bottom") else -1
            smaller = replace(outline, **{edge: getattr(outline, edge) + change})
            with self.subTest(edge=edge):
                self.assert_unsupported(
                    "array_does_not_fit_outline", reg, replace(request, outline=smaller)
                )
        for outside in (limit + 1, -limit - 1):
            with self.subTest(outside=outside), self.assertRaises(ValueError):
                Box(min(0, outside), 0, max(0, outside), 1)
        for invalid in (
            replace(reg, width=limit + 1),
            replace(reg, unit_value=1 << 63),
            replace(reg, max_centroid_delta=limit + 1),
            replace(reg, max_centroid_delta=False),
            replace(reg, effective_center2=(True, 4)),
            replace(reg, gap_y=-1),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                plan_array(invalid, request)

    def test_site_and_readback_limits_include_the_border(self) -> None:
        request = replace(
            REQUEST,
            rows=14,
            columns=14,
            outline=Box(-2, 4, 92, 128),
            groups=tuple(replace(g, count=98) for g in REQUEST.groups),
        )
        units = plan_array(REGISTRATION, request)
        self.assertEqual(len(units), 256)
        self.assertTrue(check_reopened(REGISTRATION, request, units).passed)
        self.assert_unsupported("site_limit_exceeded", request=replace(request, columns=15))
        with self.assertRaisesRegex(UnsupportedArray, "observation_limit_exceeded"):
            check_reopened(REGISTRATION, request, (*units, units[0]))


class ReopenTests(unittest.TestCase):
    def setUp(self) -> None:
        self.units = plan_array(REGISTRATION, REQUEST)
        self.active = next(unit for unit in self.units if unit.name == "r1c1")

    def review(self, changed: Unit, tolerance: int = 0) -> Review:
        observations = tuple(changed if u.name == changed.name else u for u in self.units)
        reg = replace(REGISTRATION, max_centroid_delta=tolerance)
        return check_reopened(reg, REQUEST, observations)

    def test_independent_vertical_access_inventory_and_equal_looking_numbers(self) -> None:
        # Explicit assembly coordinates and observed net order, independent of plan_array.
        reg = Registration(
            variant="tile",
            grid=1,
            width=3,
            height=5,
            gap_x=1,
            gap_y=2,
            unit_value=1,
            value_unit="tokens",
            orientation="R0",
            terminals=(Access("crown", "north", (2, 5)), Access("base", "south", (1, 0))),
            effective_center2=(2, 7),
            max_centroid_delta=0,
        )
        request = ArrayRequest(
            rows=1,
            columns=5,
            origin=(-4, -4),
            outline=Box(-4, -4, 23, 15),
            groups=(
                Group("outer", 2, ("rose", "shared")),
                Group("middle", 1, ("mint", "shared")),
                Group("inner", 2, ("lilac", "shared")),
            ),
            dummy_nets=("shield", "guard"),
        )
        band = (None, "outer", "inner", "middle", "inner", "outer", None)
        crown = ("shield", "rose", "lilac", "mint", "lilac", "rose", "shield")
        measured = []
        for row, y in enumerate((-4, 3, 10)):
            for col, x in enumerate((-4, 0, 4, 8, 12, 16, 20)):
                active = row == 1 and 0 < col < 6
                measured.append(
                    Unit(
                        name=f"r{row}c{col}",
                        group=band[col] if active else None,
                        variant="tile",
                        box=Box(x, y, x + 3, y + 5),
                        orientation="R0",
                        unit_value=1,
                        value_unit="tokens",
                        effective_center2=(2 * x + 2, 2 * y + 7),
                        terminals=(
                            Terminal("base", "south", (x + 1, y), "shared" if active else "guard"),
                            Terminal(
                                "crown", "north", (x + 2, y + 5), crown[col] if active else "shield"
                            ),
                        ),
                    )
                )
        review = check_reopened(reg, request, tuple(reversed(measured)))
        self.assertTrue(review.passed, review.findings)
        self.assertEqual(
            review.centroids,
            tuple((name, Fraction(9), Fraction(13, 2)) for name in ("outer", "middle", "inner")),
        )
        tile = measured[8]
        base, top = tile.terminals
        # True == 1 in Python, but neither a Boolean nor a float is a DBU observation.
        measured[8] = replace(
            tile,
            unit_value=True,
            effective_center2=(json.loads("2.0"), 13),
            terminals=(replace(base, point=(True, 3)), top),
        )
        bad = check_reopened(reg, request, tuple(measured))
        self.assertTrue(
            {"unit_value_mismatch", "terminal_position_mismatch", "effective_center_mismatch"}
            <= {f.code for f in bad.findings}
        )
        self.assertIsNone(bad.max_centroid_difference)

    def test_malformed_records_fail_before_hashing_and_grouping(self) -> None:
        malformed = json.loads('{"name": [], "terminals": null, "box": {}, "count": 2.0}')
        p, n = REGISTRATION.terminals
        for reg in (
            replace(REGISTRATION, terminals=malformed["terminals"]),
            replace(REGISTRATION, terminals=(replace(p, name=malformed["name"]), n)),
            replace(REGISTRATION, terminals=(p, replace(n, side=malformed["name"]))),
        ):
            with self.subTest(reg=reg), self.assertRaises(ValueError):
                plan_array(reg, REQUEST)
        a, b = REQUEST.groups
        with self.assertRaises(ValueError):
            plan_array(
                REGISTRATION, replace(REQUEST, groups=(replace(a, count=malformed["count"]), b))
            )
        for bad in (
            replace(self.active, name=malformed["name"]),
            replace(self.active, group=malformed["name"]),
            replace(self.active, box=malformed["box"]),
            replace(self.active, terminals=malformed["terminals"]),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check_reopened(REGISTRATION, REQUEST, (bad,))

    def test_measured_weight_and_exact_tolerance_are_independent_of_value_mismatch(self) -> None:
        heavier = replace(self.active, unit_value=6)
        observed = self.review(heavier, tolerance=2)
        self.assertEqual(observed.centroids[0], ("A", Fraction(19, 2), Fraction(103, 6)))
        self.assertEqual(observed.max_centroid_difference, 2)
        self.assertEqual([f.code for f in observed.findings], ["unit_value_mismatch"])
        tighter = self.review(heavier, tolerance=1)
        self.assertIn("centroid_mismatch", {f.code for f in tighter.findings})

    def test_partial_or_ambiguous_measurements_cannot_report_zero_error(self) -> None:
        # Dropping an opposite pair from the larger group preserves its apparent center.
        remainder = tuple(u for u in self.units if u.name not in {"r1c2", "r2c2"})
        missing = check_reopened(REGISTRATION, REQUEST, remainder)
        self.assertEqual(missing.group_counts, (("A", 2), ("B", 2)))
        self.assertEqual([row[0] for row in missing.centroids], ["A"])
        self.assertIsNone(missing.max_centroid_difference)
        duplicate = replace(self.active, variant="other")
        extra = check_reopened(REGISTRATION, REQUEST, (*self.units, duplicate))
        self.assertEqual(extra.group_counts, (("A", 3), ("B", 4)))
        self.assertIsNone(extra.max_centroid_difference)
        self.assertTrue(
            {"duplicate_unit", "variant_mismatch", "group_count_mismatch"}
            <= {finding.code for finding in extra.findings}
        )
        for corrupt in (
            replace(self.active, unit_value=True),
            replace(self.active, unit_value=1 << 63),
            replace(self.active, value_unit="other"),
            replace(self.active, effective_center2=(0, 0)),
            replace(self.active, effective_center2=(True, 1)),
        ):
            with self.subTest(corrupt=corrupt):
                review = self.review(corrupt)
                self.assertIsNone(review.max_centroid_difference)
                self.assertEqual([c[0] for c in review.centroids], ["B"])
                self.assertIn("centroid_unavailable", {f.code for f in review.findings})

    def test_group_swap_preserves_counts_but_invalidates_assembly(self) -> None:
        swapped = tuple(
            replace(u, group="A" if u.group == "B" else "B") if u.name in {"r1c1", "r1c2"} else u
            for u in self.units
        )
        review = check_reopened(REGISTRATION, REQUEST, swapped)
        self.assertEqual(review.group_counts, (("A", 2), ("B", 4)))
        self.assertEqual(review.centroids, ())
        self.assertIsNone(review.max_centroid_difference)
        self.assertEqual(sum(f.code == "group_mismatch" for f in review.findings), 2)

    def test_dummy_direction_names_connections_and_excess_terminals(self) -> None:
        dummy = self.units[0]
        p, n = dummy.terminals
        for pins in ((), (p,), (p, p), (p, n, n), (replace(p, name="other"), n)):
            with self.subTest(pins=pins):
                review = self.review(replace(dummy, terminals=pins))
                self.assertIn("terminal_set_mismatch", {f.code for f in review.findings})
        wrong = replace(p, side="south", point=n.point, net="floating")
        review = self.review(replace(dummy, terminals=(n, wrong)))
        self.assertTrue(
            {
                "terminal_direction_mismatch",
                "terminal_position_mismatch",
                "terminal_net_mismatch",
                "terminal_net_conflict",
            }
            <= {f.code for f in review.findings}
        )
        self.assertFalse(review.passed)

    def test_extra_observations_are_checked_even_outside_the_expected_assembly(self) -> None:
        extra = replace(self.units[0], name="surplus", box=Box(31, 32, 35, 36))
        review = check_reopened(REGISTRATION, REQUEST, (*self.units, extra))
        self.assertTrue(
            {"unexpected_unit", "outside_outline", "off_grid"}
            <= {f.code for f in review.findings if f.subject == "surplus"}
        )


if __name__ == "__main__":
    unittest.main()
