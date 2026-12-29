"""Local synthetic cases for explicit fingers, multipliers and reflected access sites."""

import hashlib
import unittest
from typing import Literal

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
    Variant,
    plan_analog,
)
from cadence_mcp_bridge.personal_fingers import (
    Access,
    FingerRegistry,
    FingersPlacement,
    FingersReadback,
    FingersRejected,
    FingersReport,
    FingersRequest,
    FingerVariant,
    Length,
    MosTerminals,
    MosValues,
    PlacedAccess,
    PlacedUnit,
    RegisteredUnit,
    SizingBindings,
    UnitConnections,
    UnitKey,
    check_fingers,
    plan_fingers,
)


def digest(label: str) -> str:
    return hashlib.sha256(label.encode("ascii")).hexdigest()


def box(x0: int, y0: int, x1: int, y1: int) -> LayoutBBox:
    return LayoutBBox(lower_left=LayoutPoint(x=x0, y=y0), upper_right=LayoutPoint(x=x1, y=y1))


def pose(x: int, y: int, orientation: Orientation = "R0") -> Pose:
    return Pose(origin=LayoutPoint(x=x, y=y), orientation=orientation)


def terminal(
    name: str, bounds: LayoutBBox, direction: Direction, pin: LayoutBBox | None = None
) -> Terminal:
    return Terminal(
        name=name, boundary=bounds, pin=pin if pin is not None else bounds, direction=direction
    )


def registered_unit(copy: int, finger: int, values: MosValues) -> RegisteredUnit:
    start, offset = (0, 20)[copy - 1], 0 if finger == 1 else 18
    label = f"copy-{copy}-finger-{finger}"
    accesses = (
        Access(access_id=f"{label}-d-main", geometry=terminal("D", box(0, 2, 2, 4), "west")),
        Access(
            access_id=f"{label}-d-aux",
            geometry=terminal("D", box(0, 4, 4, 6), "west", box(0, 4, 2, 6)),
        ),
        Access(
            access_id=f"copy-{copy}-shared-s", geometry=terminal("S", box(8, 2, 10, 4), "north")
        ),
        Access(access_id=f"{label}-g", geometry=terminal("G", box(4, 0, 6, 2), "north")),
        Access(access_id=f"{label}-b", geometry=terminal("B", box(4, 6, 6, 8), "south")),
    )
    return RegisteredUnit(
        key=UnitKey(copy_index=copy, finger_index=finger),
        pose=pose(start + offset, 2, "R0" if finger == 1 else "MY"),
        width=values.finger_width,
        length=values.length,
        boundary=box(0, 0, 10, 8),
        accesses=accesses,
    )


def fixture(
    *, total_width_basis: Literal["per_copy", "overall"] = "per_copy"
) -> tuple[FingerRegistry, FingersRequest]:
    values = MosValues(
        finger_width=Length(value="750", unit="nm"),
        length=Length(value="0.12", unit="um"),
        total_width=Length(value="1.50" if total_width_basis == "per_copy" else "3.00", unit="um"),
        total_width_basis=total_width_basis,
        m=2,
        fingers=2,
        effective_parallel=4,
    )
    parameters = (
        Parameter(name="FW", value="750", unit="nm"),
        Parameter(name="Len", value="0.12", unit="um"),
        Parameter(name="W", value=values.total_width.value, unit="um"),
        Parameter(name="Count", value="2", unit="1"),
        Parameter(name="NF", value="2", unit="1"),
        Parameter(name="Parallel", value="4", unit="1"),
        Parameter(name="Fixed", value="0.25", unit="1"),
    )
    variant = FingerVariant(
        key="mos-demo",
        values=values,
        parameters=parameters,
        boundary=box(0, 0, 38, 12),
        orientations=("R0", "MY"),
        terminals=MosTerminals(drain="D", gate="G", source="S", bulk="B"),
        sizing_bindings=SizingBindings(
            finger_width="FW",
            length="Len",
            total_width="W",
            m="Count",
            fingers="NF",
            effective_parallel="Parallel",
        ),
        units=tuple(registered_unit(copy, finger, values) for copy in (1, 2) for finger in (1, 2)),
    )
    registry = FingerRegistry(grid_dbu=2, variants=(variant,))
    connections = (
        Connection(terminal="D", net="DrainNet"),
        Connection(terminal="G", net="GateNet"),
        Connection(terminal="S", net="SourceNet"),
        Connection(terminal="B", net="BulkNet"),
    )
    source = Instance(
        name="Right", variant=variant.key, parameters=parameters, connections=connections
    )
    request = FingersRequest(
        source_revision="synthetic-source",
        placement_revision="synthetic-mirror",
        source=source,
        pose=pose(100, 20, "MY"),
        outline=box(0, 0, 120, 60),
        expected_boundary=box(62, 20, 100, 32),
        values=values,
        units=tuple(UnitConnections(key=row.key, connections=connections) for row in variant.units),
    )
    return registry, request


def independent_mirror(request: FingersRequest) -> FingersPlacement:
    """Hand-authored reopened rows, including both associations to each shared S pin."""
    instances = []
    for copy, finger, x in ((2, 2, 62), (1, 1, 100), (2, 1, 80), (1, 2, 82)):
        label = f"copy-{copy}-finger-{finger}"
        name = f"copy-{copy}-shared-s"
        orientation: Orientation
        if finger == 1:
            orientation = "MY"
            body = box(x - 10, 22, x, 30)
            d = terminal("D", box(x - 2, 24, x, 26), "east")
            aux = terminal("D", box(x - 4, 26, x, 28), "east", box(x - 2, 26, x, 28))
            s = terminal("S", box(x - 10, 24, x - 8, 26), "north")
            g = terminal("G", box(x - 6, 22, x - 4, 24), "north")
            b = terminal("B", box(x - 6, 28, x - 4, 30), "south")
        else:
            orientation = "R0"
            body = box(x, 22, x + 10, 30)
            d = terminal("D", box(x, 24, x + 2, 26), "west")
            aux = terminal("D", box(x, 26, x + 4, 28), "west", box(x, 26, x + 2, 28))
            s = terminal("S", box(x + 8, 24, x + 10, 26), "north")
            g = terminal("G", box(x + 4, 22, x + 6, 24), "north")
            b = terminal("B", box(x + 4, 28, x + 6, 30), "south")
        instances.append(
            PlacedUnit(
                key=UnitKey(copy_index=copy, finger_index=finger),
                pose=pose(x, 22, orientation),
                width=Length(value="750", unit="nm"),
                length=Length(value="0.12", unit="um"),
                boundary=body,
                connections=request.source.connections[::-1],
                accesses=(
                    PlacedAccess(access_id=name, geometry=s, net="SourceNet"),
                    PlacedAccess(access_id=f"{label}-g", geometry=g, net="GateNet"),
                    PlacedAccess(access_id=f"{label}-d-main", geometry=d, net="DrainNet"),
                    PlacedAccess(access_id=f"{label}-b", geometry=b, net="BulkNet"),
                    PlacedAccess(access_id=f"{label}-d-aux", geometry=aux, net="DrainNet"),
                ),
            )
        )
    return FingersPlacement(
        source_revision=request.source_revision,
        placement_revision=request.placement_revision,
        source=request.source,
        pose=pose(100, 20, "MY"),
        values=request.values,
        boundary=box(62, 20, 100, 32),
        units=tuple(instances),
    )


def readback(observed: FingersPlacement) -> FingersReadback:
    return FingersReadback(
        placement=observed,
        saved_revision=observed.placement_revision,
        saved_layout_sha256=digest("synthetic-layout"),
        reopened_layout_sha256=digest("synthetic-layout"),
        save_receipt_sha256=digest("synthetic-save"),
        reopen_receipt_sha256=digest("synthetic-reopen"),
        reopen_previous_receipt_sha256=digest("synthetic-save"),
    )


class PersonalFingersTest(unittest.TestCase):
    def setUp(self) -> None:
        self.registry, self.request = fixture()

    def check(self, observed: FingersPlacement) -> FingersReport:
        record = readback(observed)
        return check_fingers(
            self.registry, self.request, record, trusted_readback_sha256=record.sha256
        )

    def test_nested_mirror_checks_all_units_accesses_bodies_and_nets(self) -> None:
        plan = plan_fingers(self.registry, self.request)
        self.assertTrue(plan.report.passed)
        self.assertFalse(plan.report.readback_verified)
        self.assertIsNone(plan.report.readback_sha256)
        self.assertEqual(plan.placement.source, self.request.source)
        self.assertEqual(plan.placement.values.total_width.value, "1.50")
        self.assertEqual(plan.placement.values.effective_parallel, 4)
        first, second, *_ = plan.placement.units
        self.assertEqual(first.pose.orientation, "MY")
        self.assertEqual(second.pose.orientation, "R0")
        self.assertEqual(first.accesses[0].geometry.pin, box(98, 24, 100, 26))
        self.assertEqual(second.accesses[0].geometry.pin, box(82, 24, 84, 26))
        self.assertEqual(first.accesses[0].geometry.name, "D")
        self.assertEqual(second.accesses[0].net, "DrainNet")
        self.assertEqual(first.accesses[2], second.accesses[2])
        self.assertEqual(first.accesses[2].geometry.name, "S")
        self.assertEqual(first.accesses[2].geometry.pin, box(90, 24, 92, 26))
        capture = independent_mirror(self.request)
        report = self.check(capture)
        self.assertTrue(report.passed)
        self.assertTrue(report.readback_verified)
        self.assertEqual(report.max_geometry_error_dbu, 0)
        self.assertEqual(report.readback_sha256, readback(capture).sha256)
        self.assertEqual(report.reopened_layout_sha256, digest("synthetic-layout"))

    def analog_request(self) -> FingersRequest:
        right = self.request.source
        left = right.model_copy(update={"name": "Left"})
        variant = Variant(
            key=right.variant,
            kind="mos",
            parameters=right.parameters,
            boundary=box(0, 0, 38, 12),
            orientations=("R0", "MY"),
            terminals=(
                terminal("D", box(0, 4, 2, 6), "west"),
                terminal("G", box(4, 2, 6, 4), "north"),
                terminal("S", box(8, 4, 10, 6), "north"),
                terminal("B", box(4, 8, 6, 10), "south"),
            ),
        )
        analog = plan_analog(
            Registry(grid_dbu=2, variants=(variant,)),
            PlacementRequest(
                source_revision=self.request.source_revision,
                outline=self.request.outline,
                instances=(left, right),
                anchors=(Anchor(instance="Left", pose=pose(10, 20)),),
                pairs=(
                    MirrorPair(
                        members=PairMembers(first="Left", second="Right"),
                        axis="x",
                        coordinate_dbu=55,
                    ),
                ),
            ),
        )
        self.assertTrue(analog.report.passed)
        placed = analog.placements[1]
        return self.request.model_copy(
            update={
                "source": placed.source,
                "pose": placed.pose,
                "expected_boundary": placed.boundary,
                "expected_pins": placed.pins,
            }
        )

    def test_analog_mirror_plan_supplies_the_exact_pose_source_and_boundary(self) -> None:
        request = self.analog_request()
        self.assertEqual(
            plan_fingers(self.registry, request), plan_fingers(self.registry, self.request)
        )
        observed = readback(independent_mirror(request))
        report = check_fingers(
            self.registry, request, observed, trusted_readback_sha256=observed.sha256
        )
        self.assertTrue(report.readback_verified)

    def test_analog_representatives_must_match_an_exact_access(self) -> None:
        request = self.analog_request()
        if request.expected_pins is None:
            self.fail("missing analog pins")
        drain, *other = request.expected_pins
        for changed in (
            drain.model_copy(update={"net": "Fake"}),
            drain.model_copy(
                update={"geometry": drain.geometry.model_copy(update={"direction": "west"})}
            ),
            drain.model_copy(update={"geometry": terminal("D", box(98, 22, 100, 24), "east")}),
            drain.model_copy(
                update={
                    "geometry": terminal("D", box(96, 24, 100, 26), "east", box(98, 24, 100, 26))
                }
            ),
            drain.model_copy(update={"geometry": terminal("D", box(98, 24, 100, 28), "east")}),
        ):
            with self.subTest(changed=changed):
                altered = request.model_copy(update={"expected_pins": (changed, *other)})
                plan = plan_fingers(self.registry, altered)
                self.assertEqual([f.code for f in plan.report.findings], ["analog_pin_mismatch"])
                capture = readback(independent_mirror(request))
                report = check_fingers(
                    self.registry, altered, capture, trusted_readback_sha256=capture.sha256
                )
                self.assertFalse(report.readback_verified)
        with self.assertRaisesRegex(ValidationError, "analog boundary"):
            plan_fingers(self.registry, request.model_copy(update={"expected_boundary": None}))
        with self.assertRaisesRegex(ValidationError, "duplicate analog terminal"):
            plan_fingers(
                self.registry, request.model_copy(update={"expected_pins": (other[0], *other)})
            )

    def test_actual_analog_representative_is_checked_at_reopen(self) -> None:
        request = self.analog_request()
        raw = independent_mirror(request)
        # Another drain access remains on the same unit and net.
        row = raw.units[1]
        changed = row.model_copy(
            update={
                "accesses": tuple(
                    a for a in row.accesses if a.access_id != "copy-1-finger-1-d-main"
                )
            }
        )
        capture = readback(
            raw.model_copy(update={"units": (raw.units[0], changed, *raw.units[2:])})
        )
        report = check_fingers(
            self.registry, request, capture, trusted_readback_sha256=capture.sha256
        )
        self.assertFalse(report.readback_verified)
        self.assertEqual(
            {f.code for f in report.findings}, {"analog_pin_mismatch", "missing_access"}
        )

    def test_width_basis_registers_exact_arithmetic_and_retains_written_units(self) -> None:
        registry, request = fixture(total_width_basis="overall")
        result = plan_fingers(registry, request)
        self.assertTrue(result.report.passed)
        self.assertEqual(result.placement.values.total_width, Length(value="3.00", unit="um"))
        for update in ({"total_width_basis": "per_copy"}, {"effective_parallel": 2}, {"m": 1}):
            with (
                self.subTest(update=update),
                self.assertRaisesRegex(ValidationError, "inconsistent width"),
            ):
                mismatched = request.values.model_copy(update=update)
                plan_fingers(registry, request.model_copy(update={"values": mismatched}))
        with self.assertRaisesRegex(FingersRejected, "sizing_not_registered"):
            same_product = request.values.model_copy(update={"m": 1, "fingers": 4})
            plan_fingers(registry, request.model_copy(update={"values": same_product}))
        for value in ("0", "-1", "NaN", "inf", "1e400"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                Length(value=value, unit="nm")
        for count in (True, 2.0, "2", 0):
            with self.subTest(value=count), self.assertRaises(ValidationError):
                MosValues.model_validate({**request.values.model_dump(), "m": count})
        with self.assertRaises(ValidationError):
            Length.model_validate({"value": "750", "unit": "dbu"})

    def test_enrolled_spelling_and_fixed_parameter_must_remain_exact(self) -> None:
        values = self.request.values.model_copy(
            update={"finger_width": Length(value="0.75", unit="um")}
        )
        with self.assertRaisesRegex(FingersRejected, "sizing_not_registered"):
            plan_fingers(self.registry, self.request.model_copy(update={"values": values}))
        params = self.request.source.parameters
        changed = (*params[:-1], params[-1].model_copy(update={"value": "0.250"}))
        source = self.request.source.model_copy(update={"parameters": changed})
        with self.assertRaisesRegex(FingersRejected, "parameters_not_registered"):
            plan_fingers(self.registry, self.request.model_copy(update={"source": source}))
        record = independent_mirror(self.request).model_copy(update={"values": values})
        self.assertEqual([row.code for row in self.check(record).findings], ["device_values"])

    def test_missing_unit_binding_relabelled_terminal_and_unit_net_are_rejected(self) -> None:
        with self.assertRaisesRegex(FingersRejected, "unit_binding_set_mismatch"):
            plan_fingers(
                self.registry, self.request.model_copy(update={"units": self.request.units[:-1]})
            )
        altered = self.request.units[-1]
        swapped = (*altered.connections[:-1], Connection(terminal="B", net="SourceNet"))
        units = (*self.request.units[:-1], altered.model_copy(update={"connections": swapped}))
        with self.assertRaisesRegex(FingersRejected, "unit_connection_mismatch"):
            plan_fingers(self.registry, self.request.model_copy(update={"units": units}))
        source = self.request.source.model_copy(
            update={"connections": self.request.source.connections[:-1]}
        )
        with self.assertRaisesRegex(FingersRejected, "terminal_set_mismatch"):
            plan_fingers(self.registry, self.request.model_copy(update={"source": source}))

    def test_incomplete_or_inconsistent_registered_geometry_is_rejected(self) -> None:
        variant = self.registry.variants[0]
        first, second, *rest = variant.units
        cases = (
            ((first, second), "unit inventory"),
            (
                (first, second.model_copy(update={"pose": pose(16, 2, "MY")}), *rest),
                "shared access ID",
            ),
            (
                (first, second.model_copy(update={"pose": pose(18, 3, "MY")}), *rest),
                "shared access ID",
            ),
            (
                (first, second.model_copy(update={"width": Length(value="751", unit="nm")}), *rest),
                "unit values",
            ),
            (
                (
                    first,
                    second,
                    *rest[:-1],
                    rest[-1].model_copy(update={"pose": pose(46, 2, "MY")}),
                ),
                "outside device",
            ),
            (
                (
                    first,
                    second,
                    *rest[:-1],
                    rest[-1].model_copy(update={"pose": first.pose, "accesses": first.accesses}),
                ),
                "duplicate registered device-local unit body",
            ),
        )
        for units, error in cases:
            with self.subTest(error=error), self.assertRaisesRegex(ValidationError, error):
                changed = variant.model_copy(update={"units": units})
                plan_fingers(
                    self.registry.model_copy(update={"variants": (changed,)}), self.request
                )

    def test_unregistered_orientation_grid_outline_and_analog_boundaries(self) -> None:
        with self.assertRaisesRegex(FingersRejected, "orientation_not_registered"):
            plan_fingers(
                self.registry, self.request.model_copy(update={"pose": pose(80, 20, "R90")})
            )
        request = self.request.model_copy(
            update={"pose": pose(101, 20, "MY"), "outline": box(0, 0, 100, 60)}
        )
        plan = plan_fingers(self.registry, request)
        self.assertFalse(plan.report.passed)
        self.assertEqual(
            {row.code for row in plan.report.findings},
            {"off_grid", "outside_outline", "analog_boundary_mismatch"},
        )
        variant = self.registry.variants[0].model_copy(update={"boundary": box(0, 0, 39, 12)})
        with self.assertRaisesRegex(ValidationError, "registered geometry off grid"):
            plan_fingers(self.registry.model_copy(update={"variants": (variant,)}), self.request)

    def test_missing_unit_and_missing_access_are_never_filled_in(self) -> None:
        observed = independent_mirror(self.request)
        first, second, _, last = observed.units
        second = second.model_copy(update={"accesses": second.accesses[1:]})
        report = self.check(observed.model_copy(update={"units": (first, second, last)}))
        self.assertFalse(report.passed)
        self.assertFalse(report.readback_verified)
        self.assertEqual(report.missing_units, 1)
        self.assertEqual(report.missing_accesses, 1)
        self.assertEqual(report.max_geometry_error_dbu, 0)
        self.assertEqual({row.code for row in report.findings}, {"missing_unit", "missing_access"})
        self.assertEqual(
            next(row.access_id for row in report.findings if row.code == "missing_access"),
            "copy-1-shared-s",
        )

    def test_per_unit_net_direction_and_each_access_geometry_are_checked(self) -> None:
        observed = independent_mirror(self.request)
        first, *remaining = observed.units
        shared, gate, main, bulk, aux = first.accesses
        moved_aux = aux.model_copy(
            update={"geometry": terminal("D", box(62, 26, 66, 28), "east", box(64, 26, 66, 28))}
        )
        swapped = shared.model_copy(
            update={"net": "DrainNet", "geometry": shared.geometry.model_copy(update={"name": "D"})}
        )
        bad_connections = (*first.connections[:-1], Connection(terminal="D", net="SourceNet"))
        changed = first.model_copy(
            update={
                "boundary": box(62, 22, 74, 30),
                "pose": pose(62, 22, "MY"),
                "width": Length(value="0.75", unit="um"),
                "connections": bad_connections,
                "accesses": (swapped, gate, main, bulk, moved_aux),
            }
        )
        report = self.check(observed.model_copy(update={"units": (changed, *remaining)}))
        self.assertEqual(report.max_geometry_error_dbu, 2)
        self.assertEqual(
            {row.code for row in report.findings},
            {
                "unit_values",
                "unit_boundary",
                "unit_pose",
                "unit_connections",
                "access_geometry",
                "access_direction",
                "access_terminal",
                "access_net",
            },
        )

    def test_extra_and_duplicate_accesses_and_units(self) -> None:
        observed = independent_mirror(self.request)
        first, *remaining = observed.units
        added = first.accesses[0].model_copy(update={"access_id": "extra-site"})
        expanded = first.model_copy(update={"accesses": (*first.accesses, added)})
        extra = first.model_copy(update={"key": UnitKey(copy_index=3, finger_index=1)})
        report = self.check(observed.model_copy(update={"units": (expanded, *remaining, extra)}))
        self.assertEqual({row.code for row in report.findings}, {"extra_unit", "extra_access"})
        with self.assertRaisesRegex(ValidationError, "duplicate observed unit"):
            self.check(observed.model_copy(update={"units": (*observed.units, first)}))
        duplicate = first.model_copy(update={"accesses": (*first.accesses, first.accesses[0])})
        with self.assertRaisesRegex(ValidationError, "duplicate observed unit access"):
            self.check(observed.model_copy(update={"units": (duplicate, *remaining)}))

    def test_reopen_joins_same_revision_and_original_save_receipt_and_separate_trust(self) -> None:
        observed = independent_mirror(self.request)
        record = readback(observed)
        with self.assertRaisesRegex(FingersRejected, "untrusted_readback"):
            check_fingers(
                self.registry, self.request, record, trusted_readback_sha256=digest("other")
            )
        for updates, error in (
            ({"reopen_previous_receipt_sha256": digest("other")}, "reopen predecessor"),
            ({"reopen_receipt_sha256": record.save_receipt_sha256}, "distinct save and reopen"),
            ({"saved_revision": "other-revision"}, "saved and reopened layouts differ"),
            (
                {"reopened_layout_sha256": digest("other-layout")},
                "saved and reopened layouts differ",
            ),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValidationError, error):
                wrong = record.model_copy(update=updates)
                check_fingers(
                    self.registry, self.request, wrong, trusted_readback_sha256=wrong.sha256
                )
        wrong_revision = observed.model_copy(update={"placement_revision": "wrong-revision"})
        self.assertEqual(
            [row.code for row in self.check(wrong_revision).findings], ["revision_mismatch"]
        )

    def test_each_finger_requires_every_physical_terminal(self) -> None:
        variant = self.registry.variants[0]
        first, *others = variant.units
        for name in ("D", "G", "S", "B"):
            sites = tuple(site for site in first.accesses if site.geometry.name != name)
            row = first.model_copy(update={"accesses": sites})
            changed = variant.model_copy(update={"units": (row, *others)})
            with (
                self.subTest(name=name),
                self.assertRaisesRegex(ValidationError, "terminal access"),
            ):
                plan_fingers(
                    self.registry.model_copy(update={"variants": (changed,)}), self.request
                )

    def test_multi_finger_site_requires_one_explicit_id_and_consistent_geometry(self) -> None:
        variant = self.registry.variants[0]
        first, second, *others = variant.units
        main, aux, shared, gate, body = first.accesses
        changed_id = shared.model_copy(update={"access_id": "other-site"})
        duplicate = main.model_copy(update={"access_id": "other-site"})
        short = body.model_copy(update={"geometry": terminal("B", main.geometry.pin, "north")})
        # Only the smaller pin boxes must be disjoint, not their larger access windows.
        broad = aux.model_copy(
            update={"geometry": terminal("D", box(0, 2, 4, 6), "west", aux.geometry.pin)}
        )
        cases = (
            (main, aux, changed_id, gate, body),
            (main, aux, shared, gate, body, duplicate),
            (main, aux, shared, gate, short),
            (
                main,
                aux,
                shared,
                gate,
                body.model_copy(update={"geometry": terminal("B", box(0, 4, 4, 8), "north")}),
            ),
        )
        for sites in cases:
            changed = first.model_copy(update={"accesses": sites})
            bad = variant.model_copy(update={"units": (changed, second, *others)})
            with self.subTest(sites=sites), self.assertRaisesRegex(ValidationError, "pins overlap"):
                plan_fingers(self.registry.model_copy(update={"variants": (bad,)}), self.request)

        approved = first.model_copy(update={"accesses": (main, broad, shared, gate, body)})
        valid = variant.model_copy(update={"units": (approved, second, *others)})
        plan = plan_fingers(self.registry.model_copy(update={"variants": (valid,)}), self.request)
        self.assertTrue(plan.report.passed)
        self.assertEqual(plan.placement.units[0].accesses[2], plan.placement.units[1].accesses[2])

    def test_every_observed_association_is_checked_even_if_another_site_exists(self) -> None:
        observed = independent_mirror(self.request)
        for i, unit in enumerate(observed.units):
            for j, site in enumerate(unit.accesses):
                with self.subTest(unit=unit.key.identity, access=site.access_id):
                    remaining = unit.accesses[:j] + unit.accesses[j + 1 :]
                    changed = unit.model_copy(update={"accesses": remaining})
                    units = (*observed.units[:i], changed, *observed.units[i + 1 :])
                    report = self.check(observed.model_copy(update={"units": units}))
                    self.assertFalse(report.readback_verified)
                    self.assertEqual(
                        [(f.code, f.unit, f.access_id) for f in report.findings],
                        [("missing_access", unit.key, site.access_id)],
                    )

    def test_secondary_contact_can_be_the_representative_if_exact(self) -> None:
        request = self.analog_request()
        if request.expected_pins is None:
            self.fail("missing analog pins")
        first, *others = request.expected_pins
        alternate = first.model_copy(
            update={"geometry": terminal("D", box(96, 26, 100, 28), "east", box(98, 26, 100, 28))}
        )
        request = request.model_copy(update={"expected_pins": (alternate, *others)})
        observed = readback(independent_mirror(request))
        report = check_fingers(
            self.registry, request, observed, trusted_readback_sha256=observed.sha256
        )
        self.assertTrue(report.readback_verified)

    def test_readback_grid_and_outline_use_actual_pose_and_access_boxes(self) -> None:
        observed = independent_mirror(self.request)
        first, *others = observed.units
        shared, *rest = first.accesses
        altered = shared.model_copy(
            update={"geometry": terminal("S", box(121, 30, 123, 32), "north")}
        )
        updates = (
            ({"pose": pose(63, 22)}, {"unit_pose", "off_grid"}),
            ({"boundary": box(62, 22, 124, 30)}, {"unit_boundary", "outside_outline"}),
            ({"accesses": (altered, *rest)}, {"access_geometry", "outside_outline", "off_grid"}),
        )
        for update, codes in updates:
            with self.subTest(update=update):
                row = first.model_copy(update=update)
                report = self.check(observed.model_copy(update={"units": (row, *others)}))
                self.assertEqual({finding.code for finding in report.findings}, codes)
                self.assertFalse(report.readback_verified)

    def test_readback_version_and_hidden_fields_are_strictly_revalidated(self) -> None:
        observed = independent_mirror(self.request)
        record = readback(observed)
        for version in (True, 1.0, "1"):
            with self.subTest(version=version), self.assertRaises(ValidationError):
                FingersReadback.model_validate({**record.model_dump(), "schema_version": version})
        first, *others = observed.units
        site, *rest = first.accesses
        hidden = site.model_copy(update={"unknown_net": "Extra"})
        changed = first.model_copy(update={"accesses": (hidden, *rest)})
        forged = readback(observed.model_copy(update={"units": (changed, *others)}))
        # Unknown model_copy fields can disappear from standard serialization.
        self.assertEqual(forged.sha256, record.sha256)
        with self.assertRaisesRegex(ValidationError, "extra_forbidden"):
            check_fingers(
                self.registry, self.request, forged, trusted_readback_sha256=record.sha256
            )

    def test_no_verification_from_inconsistent_numeric_or_unpinned_evidence(self) -> None:
        observed = independent_mirror(self.request)
        verified = self.check(observed)
        self.assertTrue(verified.readback_verified)
        for field in ("readback_sha256", "reopened_layout_sha256"):
            with self.subTest(field=field):
                altered = verified.model_copy(update={field: "0" * 64})
                self.assertFalse(altered.readback_verified)
        self.assertFalse(verified.model_copy(update={"max_geometry_error_dbu": 1}).passed)
        other = observed.model_copy(update={"source_revision": "other-source"})
        self.assertEqual([f.code for f in self.check(other).findings], ["revision_mismatch"])


if __name__ == "__main__":
    unittest.main()
