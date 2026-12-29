import unittest

from pydantic import ValidationError

from cadence_mcp_bridge.layout_models import LayoutBBox, LayoutPoint, Orientation
from cadence_mcp_bridge.personal_analog import (
    Anchor,
    Connection,
    Direction,
    Instance,
    MirrorPair,
    PairMembers,
    Parameter,
    PlacementRequest,
    Pose,
    Registry,
    Terminal,
    UnsupportedLayout,
    Variant,
    check_analog,
    plan_analog,
)


def box(x0: int, y0: int, x1: int, y1: int) -> LayoutBBox:
    return LayoutBBox(lower_left=LayoutPoint(x=x0, y=y0), upper_right=LayoutPoint(x=x1, y=y1))


def terminal(
    name: str, bounds: LayoutBBox, direction: Direction, pin: LayoutBBox | None = None
) -> Terminal:
    return Terminal(name=name, boundary=bounds, pin=pin or bounds, direction=direction)


def anchor(name: str, x: int, y: int, orientation: Orientation = "R0") -> Anchor:
    return Anchor(instance=name, pose=Pose(origin=LayoutPoint(x=x, y=y), orientation=orientation))


def instance(name: str, variant: Variant, nets: tuple[str, ...]) -> Instance:
    return Instance(
        name=name,
        variant=variant.key,
        parameters=variant.parameters,
        connections=tuple(
            Connection(terminal=pin.name, net=net)
            for pin, net in zip(variant.terminals, nets, strict=True)
        ),
    )


def fixture() -> tuple[Registry, PlacementRequest]:
    passive_pins = (
        terminal("P", box(0, 0, 2, 4), "west", box(0, 2, 2, 4)),
        terminal("N", box(6, 0, 8, 4), "east"),
    )
    resistor = Variant(
        key="r-demo",
        kind="resistor",
        parameters=(Parameter(name="r", value="11.00", unit="ohm"),),
        boundary=box(0, 0, 8, 4),
        terminals=passive_pins,
        orientations=("R0", "R90"),
    )
    capacitor = Variant(
        key="c-demo",
        kind="capacitor",
        parameters=(Parameter(name="c", value="0.125", unit="F"),),
        boundary=box(0, 0, 8, 4),
        terminals=passive_pins,
        orientations=("R0", "R90"),
    )
    mos = Variant(
        key="m-demo",
        kind="mos",
        parameters=(Parameter(name="size", value="3", unit="1"),),
        boundary=box(0, 0, 8, 6),
        orientations=("R0", "MY", "MX"),
        terminals=(
            terminal("D", box(0, 0, 2, 2), "west"),
            terminal("G", box(2, 2, 4, 4), "north"),
            terminal("S", box(6, 0, 8, 2), "east"),
            terminal("B", box(4, 4, 6, 6), "north"),
        ),
    )
    guard = Variant(
        key="guard-demo",
        kind="guard_ring",
        parameters=(),
        boundary=box(0, 0, 96, 64),
        opening=box(4, 4, 92, 60),
        orientations=("R0",),
        terminals=(terminal("Body", box(0, 30, 4, 34), "west"),),
    )
    registry = Registry(grid_dbu=2, variants=(resistor, capacitor, mos, guard))
    request = PlacementRequest(
        source_revision="synthetic-r1",
        outline=box(0, 0, 96, 64),
        instances=(
            instance("R1", resistor, ("Left", "Right")),
            instance("C1", capacitor, ("Right", "Ref")),
            instance("M1", mos, ("OutA", "InA", "Tail", "Ref")),
            instance("M2", mos, ("OutB", "InB", "Tail", "Ref")),
            instance("D1", mos, ("Ref",) * 4),
            instance("D2", mos, ("Ref",) * 4),
            instance("Guard", guard, ("Ref",)),
        ),
        anchors=(
            anchor("R1", 8, 8),
            anchor("C1", 24, 8, "R90"),
            anchor("M1", 30, 30),
            anchor("D1", 14, 30),
            anchor("Guard", 0, 0),
        ),
        pairs=(
            MirrorPair(
                members=PairMembers(first="M1", second="M2"),
                axis="x",
                coordinate_dbu=48,
                dummies=PairMembers(first="D1", second="D2"),
            ),
        ),
    )
    return registry, request


class PersonalAnalogTest(unittest.TestCase):
    def setUp(self) -> None:
        self.registry, self.request = fixture()

    def test_complete_layout_keeps_source_and_projects_direction_and_shape(self) -> None:
        plan = plan_analog(self.registry, self.request)
        self.assertTrue(plan.report.passed)
        self.assertEqual(tuple(row.source for row in plan.placements), self.request.instances)
        self.assertEqual(plan.placements[0].source.parameters[0].value, "11.00")
        self.assertEqual(plan.report.max_symmetry_error_dbu, 0)
        self.assertEqual(plan.report.overlap_area_dbu2, 0)
        cap, left, right = plan.placements[1:4]
        self.assertEqual(cap.boundary, box(20, 8, 24, 16))
        self.assertEqual(cap.pins[0].geometry.boundary, box(20, 8, 24, 10))
        self.assertEqual(cap.pins[0].geometry.pin, box(20, 8, 22, 10))
        self.assertEqual(cap.pins[0].geometry.direction, "south")
        self.assertEqual(left.boundary, box(30, 30, 38, 36))
        self.assertEqual(right.boundary, box(58, 30, 66, 36))
        self.assertEqual(right.pins[0].geometry.pin, box(64, 30, 66, 32))
        self.assertEqual(right.pins[0].geometry.direction, "east")
        self.assertEqual(right.pins[0].net, "OutB")
        self.assertEqual(plan.placements[-1].opening, box(4, 4, 92, 60))
        self.assertEqual(check_analog(self.registry, self.request, plan.placements), plan.report)

    def test_horizontal_axis_uses_mx_and_reflects_pin(self) -> None:
        pair = MirrorPair(members=PairMembers(first="M1", second="M2"), axis="y", coordinate_dbu=20)
        request = PlacementRequest(
            source_revision="synthetic-r2",
            outline=box(0, 0, 50, 50),
            instances=self.request.instances[2:4],
            anchors=(anchor("M1", 8, 4),),
            pairs=(pair,),
        )
        plan = plan_analog(self.registry, request)
        self.assertTrue(plan.report.passed)
        right = plan.placements[1]
        self.assertEqual(right.pose.orientation, "MX")
        self.assertEqual(right.boundary, box(8, 30, 16, 36))
        self.assertEqual(right.pins[1].geometry.direction, "south")

    def test_detects_moved_mirror_orientation_pin_net_and_missing_leaves(self) -> None:
        rows = list(plan_analog(self.registry, self.request).placements)
        right = rows[3]
        first_pin = right.pins[0]
        changed_pin = first_pin.model_copy(
            update={
                "geometry": first_pin.geometry.model_copy(update={"direction": "west"}),
                "net": "Wrong",
            }
        )
        rows[3] = right.model_copy(
            update={
                "boundary": box(56, 30, 64, 36),
                "pose": Pose(origin=LayoutPoint(x=64, y=30), orientation="R0"),
                "pins": (changed_pin, *right.pins[2:]),
            }
        )
        del rows[1]
        report = check_analog(self.registry, self.request, tuple(rows))
        self.assertFalse(report.passed)
        self.assertEqual(report.max_symmetry_error_dbu, 2)
        self.assertEqual(report.missing_placements, 1)
        self.assertEqual(report.missing_pins, 1)
        self.assertGreaterEqual(report.orientation_mismatches, 2)
        self.assertIn("pin_net", {item.code for item in report.findings})

    def test_independent_source_edit_is_detected_even_at_same_pose(self) -> None:
        rows = plan_analog(self.registry, self.request).placements
        r1 = rows[0]
        source = r1.source.model_copy(
            update={"parameters": (Parameter(name="r", value="11", unit="ohm"),)}
        )
        report = check_analog(
            self.registry, self.request, (r1.model_copy(update={"source": source}), *rows[1:])
        )
        self.assertEqual(
            [(item.code, item.subjects) for item in report.findings], [("source_mismatch", ("R1",))]
        )

    def test_unregistered_variant_changed_value_and_mismatched_terminal(self) -> None:
        r1 = self.request.instances[0]
        trials = (
            ({"variant": "unknown"}, "unregistered_variant"),
            (
                {"parameters": (Parameter(name="r", value="12", unit="ohm"),)},
                "parameters_not_registered",
            ),
            (
                {"parameters": (Parameter(name="r", value="11", unit="ohm"),)},
                "parameters_not_registered",
            ),
            (
                {
                    "connections": (
                        Connection(terminal="N", net="Right"),
                        Connection(terminal="X", net="Left"),
                    )
                },
                "terminal_set_mismatch",
            ),
        )
        for update, reason in trials:
            with self.subTest(reason=reason), self.assertRaises(UnsupportedLayout) as caught:
                request = self.request.model_copy(
                    update={
                        "instances": (r1.model_copy(update=update), *self.request.instances[1:]),
                    }
                )
                plan_analog(self.registry, request)
            self.assertEqual(caught.exception.reason, reason)
        with self.assertRaises(ValidationError):
            Connection(terminal="P", net="Left;exec")

    def test_unknown_orientation_at_anchor_is_unsupported(self) -> None:
        request = self.request.model_copy(
            update={"anchors": (anchor("R1", 8, 8, "R180"), *self.request.anchors[1:])}
        )
        with self.assertRaises(UnsupportedLayout) as caught:
            plan_analog(self.registry, request)
        self.assertEqual(
            (caught.exception.reason, caught.exception.subject),
            ("orientation_not_registered", "R1"),
        )

    def test_mirror_rejects_unregistered_derived_orientation(self) -> None:
        variants = tuple(
            v.model_copy(update={"orientations": ("R0",)}) if v.kind == "mos" else v
            for v in self.registry.variants
        )
        with self.assertRaises(UnsupportedLayout) as caught:
            plan_analog(self.registry.model_copy(update={"variants": variants}), self.request)
        self.assertEqual(
            (caught.exception.reason, caught.exception.subject),
            ("orientation_not_registered", "M2"),
        )

    def test_overlap_guard_enclosure_and_grid_are_numeric(self) -> None:
        anchors = (anchor("R1", 1, 8), anchor("C1", 6, 8, "R90"), *self.request.anchors[2:])
        report = plan_analog(
            self.registry, self.request.model_copy(update={"anchors": anchors})
        ).report
        self.assertFalse(report.passed)
        # R1/C1 share 16, R1/guard share 12, and C1/guard share 16 square DBU.
        self.assertEqual(report.overlap_area_dbu2, 44)
        self.assertEqual(report.overlapping_pairs, 3)
        self.assertIn(
            ("guard_enclosure", ("Guard", "R1")),
            [(item.code, item.subjects) for item in report.findings],
        )
        self.assertIn(
            ("off_grid", ("R1",)), [(item.code, item.subjects) for item in report.findings]
        )

    def test_dummies_must_be_outside_active_pair_even_if_no_overlap(self) -> None:
        anchors = (*self.request.anchors[:3], anchor("D1", 38, 42), self.request.anchors[-1])
        plan = plan_analog(self.registry, self.request.model_copy(update={"anchors": anchors}))
        self.assertEqual(plan.report.overlap_area_dbu2, 0)
        self.assertEqual(
            [item.code for item in plan.report.findings], ["dummy_inside", "dummy_inside"]
        )

    def test_guard_touch_is_allowed_but_must_enclose_all_other_instances(self) -> None:
        anchors = (anchor("R1", 4, 8), *self.request.anchors[1:])
        self.assertTrue(
            plan_analog(
                self.registry, self.request.model_copy(update={"anchors": anchors})
            ).report.passed
        )
        anchors = (anchor("R1", 98, 8), *self.request.anchors[1:])
        report = plan_analog(
            self.registry, self.request.model_copy(update={"anchors": anchors})
        ).report
        self.assertEqual(report.overlap_area_dbu2, 0)
        self.assertEqual(
            {item.code for item in report.findings}, {"outside_outline", "guard_enclosure"}
        )

    def test_rejects_off_grid_registered_pin_and_insufficient_guard_opening_margin(self) -> None:
        resistor, *others = self.registry.variants
        pin = terminal("P", box(0, 0, 2, 4), "west", box(0, 1, 2, 4))
        resistor = resistor.model_copy(update={"terminals": (pin, resistor.terminals[1])})
        with self.assertRaisesRegex(ValidationError, "registered geometry off grid"):
            plan_analog(
                self.registry.model_copy(update={"variants": (resistor, *others)}), self.request
            )
        guard = self.registry.variants[-1].model_copy(update={"opening": box(0, 4, 92, 60)})
        with self.assertRaisesRegex(ValidationError, "strictly enclosed"):
            registry = self.registry.model_copy(
                update={"variants": (*self.registry.variants[:-1], guard)}
            )
            plan_analog(registry, self.request)

    def test_invalid_input_is_distinct_from_unsupported_and_failed_checks(self) -> None:
        for bad_coord in (True, 2.0, "2"):
            with self.subTest(bad_coord=bad_coord), self.assertRaises(ValidationError):
                LayoutPoint.model_validate({"x": bad_coord, "y": 0})
        with self.assertRaises(ValidationError):
            Registry.model_validate({**self.registry.model_dump(), "command": "exec"})
        with self.assertRaises(ValidationError):
            Parameter(name="w", value="NaN", unit="1")
        with self.assertRaisesRegex(ValidationError, "duplicate anchor"):
            request = self.request.model_copy(
                update={"anchors": (*self.request.anchors, self.request.anchors[0])}
            )
            plan_analog(self.registry, request)
        with self.assertRaisesRegex(ValueError, "duplicate observed placement"):
            rows = plan_analog(self.registry, self.request).placements
            check_analog(self.registry, self.request, (*rows, rows[0]))

    def test_unsupported_mos_group_and_bad_pair_membership_are_distinct(self) -> None:
        m1, m2 = self.request.instances[2:4]
        with self.assertRaises(UnsupportedLayout) as caught:
            plan_analog(
                self.registry,
                PlacementRequest(
                    source_revision="synthetic-r3",
                    outline=self.request.outline,
                    instances=(m1, m2),
                    anchors=(anchor("M1", 8, 8), anchor("M2", 40, 8)),
                ),
            )
        self.assertEqual(caught.exception.reason, "unsupported_group")
        with self.assertRaisesRegex(ValidationError, "without reflected poses"):
            plan_analog(
                self.registry,
                self.request.model_copy(
                    update={
                        "anchors": (*self.request.anchors, anchor("M2", 40, 8)),
                    }
                ),
            )

    def test_coordinate_overflow_returns_stable_unsupported_reason(self) -> None:
        pair = self.request.pairs[0].model_copy(update={"coordinate_dbu": 2_147_483_647})
        with self.assertRaises(UnsupportedLayout) as caught:
            plan_analog(self.registry, self.request.model_copy(update={"pairs": (pair,)}))
        self.assertEqual(caught.exception.reason, "coordinate_out_of_range")

    def test_outer_dummies_must_follow_active_row_even_when_mirrored(self) -> None:
        anchors = (*self.request.anchors[:3], anchor("D1", 14, 40), self.request.anchors[-1])
        request = self.request.model_copy(update={"anchors": anchors})
        plan = plan_analog(self.registry, request)
        self.assertFalse(plan.report.passed)
        self.assertEqual(plan.report.max_symmetry_error_dbu, 10)
        self.assertEqual(plan.report.overlap_area_dbu2, 0)
        self.assertEqual(
            [(f.code, f.subjects) for f in plan.report.findings],
            [("symmetry", ("M1", "D1")), ("symmetry", ("M2", "D2"))],
        )
        self.assertEqual(check_analog(self.registry, request, plan.placements), plan.report)

    def test_vertical_group_checks_column_and_preserves_half_grid_symmetry(self) -> None:
        group = self.request.pairs[0].model_copy(update={"axis": "y", "coordinate_dbu": 31})
        request = PlacementRequest(
            source_revision="synthetic-vertical",
            instances=self.request.instances[2:6],
            outline=self.request.outline,
            anchors=(anchor("M1", 20, 18), anchor("D1", 20, 6)),
            pairs=(group,),
        )
        plan = plan_analog(self.registry, request)
        self.assertTrue(plan.report.passed)
        self.assertEqual(plan.placements[-1].boundary, box(20, 50, 28, 56))
        shifted = request.model_copy(update={"anchors": (request.anchors[0], anchor("D1", 24, 6))})
        report = plan_analog(self.registry, shifted).report
        self.assertFalse(report.passed)
        self.assertEqual(report.max_symmetry_error_dbu, 4)
        self.assertEqual([item.code for item in report.findings], ["symmetry", "symmetry"])

    def test_dummy_registration_keeps_explicit_connections_and_requires_equal_geometry(
        self,
    ) -> None:
        active = self.registry.variants[2]
        dummy = active.model_copy(update={"key": "outer-mock"})
        names = ("TieOne", "TieTwo", "TieThree", "TieFour")
        explicit = (
            *self.request.instances[:4],
            instance("D1", dummy, names),
            instance("D2", dummy, names),
            self.request.instances[-1],
        )
        request = self.request.model_copy(update={"instances": explicit})
        registry = self.registry.model_copy(update={"variants": (*self.registry.variants, dummy)})
        plan = plan_analog(registry, request)
        self.assertTrue(plan.report.passed)
        self.assertEqual(tuple(row.source for row in plan.placements), explicit)
        for row in plan.placements[4:6]:
            self.assertEqual(tuple(pin.net for pin in row.pins), names)
        gate = dummy.terminals[1]
        for change in (
            {"boundary": box(2, 2, 4, 6)},
            {"pin": box(2, 4, 4, 6), "boundary": box(2, 2, 4, 6)},
            {"direction": "south"},
        ):
            altered = dummy.model_copy(
                update={
                    "terminals": (
                        dummy.terminals[0],
                        gate.model_copy(update=change),
                        *dummy.terminals[2:],
                    )
                }
            )
            edited = registry.model_copy(update={"variants": (*self.registry.variants, altered)})
            with self.subTest(change=change):
                report = plan_analog(edited, request).report
                self.assertFalse(report.passed)
                self.assertEqual(report.overlap_area_dbu2, 0)
                self.assertEqual(
                    {f.subjects[:2] for f in report.findings}, {("M1", "D1"), ("M2", "D2")}
                )
        wider = dummy.model_copy(update={"boundary": box(0, 0, 10, 6)})
        changed = registry.model_copy(update={"variants": (*self.registry.variants, wider)})
        report = plan_analog(changed, request).report
        self.assertFalse(report.passed)
        self.assertEqual(report.max_symmetry_error_dbu, 2)

    def test_single_changed_dummy_connection_on_readback_is_not_inferred(self) -> None:
        rows = list(plan_analog(self.registry, self.request).placements)
        first = rows[4]
        changed_pin = first.pins[0].model_copy(update={"net": "OtherTie"})
        rows[4] = first.model_copy(update={"pins": (changed_pin, *first.pins[1:])})
        report = check_analog(self.registry, self.request, tuple(reversed(rows)))
        self.assertFalse(report.passed)
        self.assertEqual(
            [(f.code, f.subjects) for f in report.findings], [("pin_net", ("D1", "D"))]
        )

    def test_readback_guard_does_not_redefine_the_registered_opening(self) -> None:
        anchors = (anchor("R1", 8, 2), *self.request.anchors[1:])
        request = self.request.model_copy(update={"anchors": anchors})
        plan = plan_analog(self.registry, request)
        self.assertGreater(plan.report.overlap_area_dbu2, 0)
        rows = plan.placements
        expanded = rows[-1].model_copy(update={"opening": box(4, 2, 92, 60)})
        report = check_analog(self.registry, request, (*rows[:-1], expanded))
        self.assertFalse(report.passed)
        self.assertEqual(report.overlap_area_dbu2, 0)
        self.assertEqual(
            {(f.code, f.subjects) for f in report.findings},
            {("body_geometry", ("Guard",)), ("guard_enclosure", ("Guard", "R1"))},
        )

    def test_guard_checks_observed_terminal_access_as_well_as_body(self) -> None:
        rows = plan_analog(self.registry, self.request).placements
        part = rows[0]
        pin = part.pins[0]
        altered = pin.model_copy(
            update={"geometry": pin.geometry.model_copy(update={"boundary": box(2, 8, 10, 12)})}
        )
        changed = part.model_copy(update={"pins": (altered, *part.pins[1:])})
        report = check_analog(self.registry, self.request, (changed, *rows[1:]))
        self.assertEqual(
            {(f.code, f.subjects) for f in report.findings},
            {("pin_geometry", ("R1", "P")), ("guard_enclosure", ("Guard", "R1"))},
        )

    def test_rotated_guard_and_reordered_inventory(self) -> None:
        guard = self.registry.variants[-1].model_copy(update={"orientations": ("R90",)})
        registry = self.registry.model_copy(update={"variants": (self.registry.variants[0], guard)})
        request = PlacementRequest(
            source_revision="synthetic-rotated",
            outline=box(0, 0, 64, 96),
            instances=(self.request.instances[0], self.request.instances[-1]),
            anchors=(anchor("R1", 44, 70), anchor("Guard", 64, 0, "R90")),
        )
        plan = plan_analog(registry, request)
        self.assertTrue(plan.report.passed)
        self.assertEqual(plan.placements[1].opening, box(4, 4, 60, 92))
        self.assertEqual(check_analog(registry, request, plan.placements[::-1]), plan.report)

    def test_copied_unknown_fields_are_not_silently_discarded(self) -> None:
        with self.assertRaisesRegex(ValidationError, "extra_forbidden"):
            plan_analog(self.registry, self.request.model_copy(update={"undeclared": True}))
        rows = plan_analog(self.registry, self.request).placements
        first = rows[0]
        pin = first.pins[0].model_copy(update={"alternate_net": "Unknown"})
        forged = first.model_copy(update={"pins": (pin, *first.pins[1:])})
        with self.assertRaisesRegex(ValidationError, "extra_forbidden"):
            check_analog(self.registry, self.request, (forged, *rows[1:]))
        origin = first.pose.origin.model_copy(update={"x": True})
        forged = first.model_copy(update={"pose": first.pose.model_copy(update={"origin": origin})})
        with self.assertRaises(ValidationError):
            check_analog(self.registry, self.request, (forged, *rows[1:]))

    def test_rotated_pair_mirrors_after_rotation_and_grid_checks_twice_the_axis(self) -> None:
        device = Variant(
            key="rotatable",
            kind="mos",
            parameters=(),
            boundary=box(0, 0, 12, 12),
            terminals=(
                terminal("D", box(0, 0, 4, 4), "west"),
                terminal("G", box(8, 0, 12, 4), "north"),
                terminal("S", box(0, 8, 4, 12), "south"),
                terminal("B", box(8, 8, 12, 12), "east"),
            ),
            orientations=("R90", "MXR90"),
        )
        registry = Registry(grid_dbu=4, variants=(device,))
        group = MirrorPair(
            members=PairMembers(first="LeafL", second="LeafR"), axis="x", coordinate_dbu=30
        )
        request = PlacementRequest(
            source_revision="synthetic-turned",
            outline=box(0, 0, 64, 32),
            instances=(
                instance("LeafL", device, ("ExitL", "GateL", "Tail", "Base")),
                instance("LeafR", device, ("ExitR", "GateR", "Tail", "Base")),
            ),
            anchors=(anchor("LeafL", 20, 8, "R90"),),
            pairs=(group,),
        )
        plan = plan_analog(registry, request)
        self.assertTrue(plan.report.passed)
        left, right = plan.placements
        self.assertEqual(left.pins[1].geometry.pin, box(16, 16, 20, 20))
        self.assertEqual(right.pins[1].geometry.pin, box(40, 16, 44, 20))
        self.assertEqual(right.pins[1].geometry.direction, "east")
        self.assertEqual(right.pose.orientation, "MXR90")
        invalid = group.model_copy(update={"coordinate_dbu": 29})
        report = plan_analog(registry, request.model_copy(update={"pairs": (invalid,)})).report
        self.assertFalse(report.passed)
        self.assertEqual(
            {f.subjects for f in report.findings if f.code == "off_grid"},
            {("LeafL", "LeafR"), ("LeafR",)},
        )

    def test_reopened_guard_source_and_pin_cannot_redefine_the_registered_net(self) -> None:
        rows = plan_analog(self.registry, self.request).placements
        guard = rows[-1]
        swapped = guard.source.model_copy(
            update={"connections": (Connection(terminal="Body", net="FalseTie"),)}
        )
        changed = guard.model_copy(
            update={
                "source": swapped,
                "pins": (guard.pins[0].model_copy(update={"net": "FalseTie"}),),
            }
        )
        report = check_analog(self.registry, self.request, (*rows[:-1], changed))
        self.assertEqual(
            {(f.code, f.subjects) for f in report.findings},
            {("source_mismatch", ("Guard",)), ("pin_net", ("Guard", "Body"))},
        )

    def test_exactly_mirrored_readback_still_requires_the_requested_anchor(self) -> None:
        moved = self.request.model_copy(
            update={
                "anchors": (
                    *self.request.anchors[:2],
                    anchor("M1", 32, 30),
                    *self.request.anchors[3:],
                )
            }
        )
        observed = plan_analog(self.registry, moved)
        self.assertTrue(observed.report.passed)
        report = check_analog(self.registry, self.request, observed.placements)
        self.assertEqual(report.max_symmetry_error_dbu, 0)
        self.assertEqual(
            [(f.code, f.subjects) for f in report.findings], [("anchor_origin", ("M1",))]
        )
