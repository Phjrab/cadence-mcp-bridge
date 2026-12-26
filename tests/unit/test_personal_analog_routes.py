"""Fictional registrations and hand-drawn save/reopen captures for routing checks."""

import hashlib
from dataclasses import replace
from typing import Literal

import pytest
from pydantic import ValidationError

from cadence_mcp_bridge import personal_analog as a
from cadence_mcp_bridge import personal_analog_routes as ar
from cadence_mcp_bridge import personal_channels as ch
from cadence_mcp_bridge import personal_fingers as f
from cadence_mcp_bridge.layout_models import LayoutBBox, LayoutPoint, Orientation
from cadence_mcp_bridge.variable_contracts import canonical_digest


def digest(label: str) -> str:
    return hashlib.sha256(label.encode("ascii")).hexdigest()


def point(x: int, y: int) -> LayoutPoint:
    return LayoutPoint(x=x, y=y)


def box(x: int, y: int, u: int, v: int) -> LayoutBBox:
    return LayoutBBox(lower_left=point(x, y), upper_right=point(u, v))


def pose(x: int, y: int, orientation: Orientation = "R0") -> a.Pose:
    return a.Pose(origin=point(x, y), orientation=orientation)


def pin(name: str, net: str, x: int, y: int) -> a.PlacedPin:
    bounds = box(x - 2, y - 2, x + 2, y + 2)
    return a.PlacedPin(
        net=net, geometry=a.Terminal(name=name, direction="north", boundary=bounds, pin=bounds)
    )


def contact(
    port_id: str,
    owner: str | None,
    p: a.PlacedPin,
    x: int,
    y: int,
    layer: str = "flat",
    access_id: str | None = None,
) -> ar.Contact:
    return ar.Contact(
        port_id=port_id,
        instance=owner,
        access_id=access_id,
        pin=p,
        layer=layer,
        access=point(x, y),
        io="inputOutput" if owner is None else None,
    )


def rules() -> ch.Registration:
    return ch.Registration(
        2,
        (ch.Metal("flat", "H", 2, 1, 4, 1), ch.Metal("rise", "V", 2, 1, 4, 1)),
        ch.ViaRule(2, 1, 1, 2),
        2,
    )


def horizontal(net: str, start: int, end: int, y: int) -> tuple[ch.Wire, ...]:
    return tuple(ch.Wire(net, "flat", (x, y), (x + 2, y), 2) for x in range(start, end, 2))


def wires() -> ch.Route:
    # Independently specified spans. Deliberately use another inventory order.
    return ch.Route(
        (
            ch.Wire("Tie", "rise", (30, 28), (30, 30), 2),
            *horizontal("Tie", 2, 30, 28),
            *horizontal("Switch", 8, 32, 18),
            *horizontal("Sense", 8, 32, 10),
        ),
        (
            ch.Via(
                "Tie",
                (30, 28),
                ch.Box(29, 27, 31, 29),
                ch.Landing("Tie", ch.Box(28, 26, 32, 30)),
                ch.Landing("Tie", ch.Box(28, 26, 32, 30)),
            ),
        ),
    )


def signed(record: ar.FixedReadback) -> ar.Trust:
    # Synthetic stand-in for the trusted journal. Production pins are external.
    return ar.Trust(
        site_sha256=record.site_sha256,
        readback_sha256=canonical_digest(record),
        devices=tuple((d.placement.source.name, d.sha256) for d in record.devices),
    )


def captures(
    site: ar.RoutingSite,
    rows: tuple[a.Placement, ...],
    physical: ar.Inventory,
    route: ch.Route,
    devices: tuple[f.FingersPlacement, ...] = (),
) -> tuple[ar.FixedReadback, ar.RoutedReadback]:
    def snapshot(revision: str) -> ar.FixedReadback:
        save, reopen, image = map(
            digest, (revision + "-save", revision + "-reopen", revision + "-contents")
        )
        readbacks = tuple(
            f.FingersReadback(
                placement=d.model_copy(update={"placement_revision": revision}),
                saved_revision=revision,
                saved_layout_sha256=image,
                reopened_layout_sha256=image,
                save_receipt_sha256=save,
                reopen_receipt_sha256=reopen,
                reopen_previous_receipt_sha256=save,
            )
            for d in devices
        )
        return ar.FixedReadback(
            cell=site.cell,
            site_sha256=canonical_digest(site),
            source_revision=site.request.source_revision,
            saved_revision=revision,
            reopened_revision=revision,
            saved_layout_sha256=image,
            reopened_layout_sha256=image,
            save_receipt_sha256=save,
            reopen_receipt_sha256=reopen,
            reopen_previous_receipt_sha256=save,
            outline=site.request.outline,
            placements=rows[::-1],
            devices=readbacks,
            inventory=physical.model_copy(update={"contacts": physical.contacts[::-1]}),
        )

    fixed = snapshot(site.fixed_revision)
    before = snapshot(site.routed_revision)
    child = ar.RoutedReadback(
        **vars(before),
        route=route,
        fixed_sha256=canonical_digest(fixed),
        save_previous_receipt_sha256=fixed.reopen_receipt_sha256,
    )
    return fixed, child


type Example = tuple[ar.RoutingSite, ar.FixedReadback, ar.RoutedReadback]


def passive() -> Example:
    guard_pin = pin("Body", "Tie", 2, 28)
    local = (pin("P", "Sense", 2, 2), pin("N", "Switch", 2, 10))
    variants: list[a.Variant] = []
    observations: list[a.Placement] = []
    contacts = []
    kinds: tuple[Literal["resistor", "capacitor", "guard_ring"], ...] = (
        "resistor",
        "capacitor",
        "guard_ring",
    )
    for key, name, kind, x in zip(
        ("passive-r", "passive-c", "ring"),
        ("LeafR", "LeafC", "Ring"),
        kinds,
        (8, 24, 2),
        strict=True,
    ):
        ring = kind == "guard_ring"
        footprint = box(0, 0, 40, 36) if ring else box(0, 0, 4, 12)
        opening = box(4, 4, 36, 32) if ring else None
        terminals = (guard_pin,) if ring else local
        variants.append(
            a.Variant(
                key=key,
                kind=kind,
                parameters=(),
                boundary=footprint,
                terminals=tuple(t.geometry for t in terminals),
                orientations=("R0",),
                opening=opening,
            )
        )
        source = a.Instance(
            name=name,
            variant=key,
            parameters=(),
            connections=tuple(a.Connection(terminal=p.geometry.name, net=p.net) for p in terminals),
        )
        absolute = (guard_pin,) if ring else (pin("P", "Sense", x, 10), pin("N", "Switch", x, 18))
        observations.append(
            a.Placement(
                source=source,
                pose=pose(0, 0) if ring else pose(x - 2, 8),
                boundary=footprint if ring else box(x - 2, 8, x + 2, 20),
                opening=opening,
                pins=absolute,
            )
        )
        for p, y in zip(absolute, (28,) if ring else (10, 18), strict=True):
            contacts.append(contact(key + "-" + p.geometry.name.lower(), name, p, x, y))
    for net, x, y, layer in (
        ("Sense", 32, 10, "flat"),
        ("Switch", 32, 18, "flat"),
        ("Tie", 30, 30, "rise"),
    ):
        contacts.append(
            contact("pad-" + net.lower(), None, pin("IO" + net, net, x, y), x, y, layer)
        )
    inventory = ar.Inventory(
        signals=(
            ar.Signal(name="Sense", kind="sensitive"),
            ar.Signal(name="Switch", kind="control"),
            ar.Signal(name="Tie", kind="signal"),
        ),
        contacts=tuple(contacts),
        obstacles=(ch.Obstacle("keepout", "flat", ch.Box(14, 22, 18, 24)),),
    )
    site = ar.RoutingSite(
        cell="Example",
        fixed_revision="fixed",
        routed_revision="connected",
        registry=a.Registry(grid_dbu=1, variants=tuple(variants)),
        request=a.PlacementRequest(
            source_revision="sample",
            outline=box(0, 0, 40, 36),
            instances=tuple(row.source for row in observations),
            anchors=tuple(
                a.Anchor(instance=row.source.name, pose=row.pose) for row in observations
            ),
        ),
        finger_registry=None,
        devices=(),
        rules=rules(),
        inventory=inventory,
        max_states=3600,
    )
    return site, *captures(site, tuple(observations), inventory, wires())


def test_registered_passives_guard_and_external_contacts() -> None:
    site, fixed, child = passive()
    trust = signed(fixed)
    problem = ar.channel_problem(site, fixed, trust=trust)
    assert [n.kind for n in problem.nets] == ["sensitive", "clock", "signal"]
    assert problem.ports[0] == ch.Port(
        "passive-r-p", "Sense", "flat", ch.Box(6, 8, 10, 12), (8, 10)
    )
    assert problem.ports[-1] == ch.Port("pad-tie", "Tie", "rise", ch.Box(28, 28, 32, 32), (30, 30))
    assert len(problem.ports) == 8 and problem.obstacles == site.inventory.obstacles
    result = ar.plan_analog_routes(site, fixed, trust=trust)
    assert result.reason == "routed" and result.route is not None
    review = ar.check_analog_routes(
        site,
        fixed,
        child,
        fixed_trust=trust,
        reopened_trust=signed(child),
        planned_route_sha256=ar.route_sha256(result.route),
    )
    assert review.ok, review.findings
    assert review.lengths[-1].vias == 1
    assert review.lengths[-1].centerline_by_layer == (("flat", 28), ("rise", 2))


def review(site: ar.RoutingSite, base: ar.FixedReadback, child: ar.RoutedReadback) -> ch.Review:
    return ar.check_analog_routes(
        site,
        base,
        child,
        fixed_trust=signed(base),
        reopened_trust=signed(child),
        planned_route_sha256=ar.route_sha256(wires()),
    )


@pytest.mark.parametrize("kind", ["clock", "control"])
@pytest.mark.parametrize("spacing", [0, -1])
def test_sensitive_switching_requires_positive_registration(kind: str, spacing: int) -> None:
    site, base, child = passive()
    sense, switch, tie = site.inventory.signals
    inventory = site.inventory.model_copy(
        update={"signals": (sense, switch.model_copy(update={"kind": kind}), tie)}
    )
    site = site.model_copy(
        update={
            "rules": replace(site.rules, sensitive_clock_spacing=spacing),
            "inventory": inventory,
        }
    )
    base, child = captures(site, base.placements, inventory, child.route)
    with pytest.raises(ar.RoutesRejected, match="missing_control_isolation"):
        ar.plan_analog_routes(site, base, trust=signed(base))
    with pytest.raises(ar.RoutesRejected, match="missing_control_isolation"):
        review(site, base, child)


def test_no_switching_net_does_not_require_isolation() -> None:
    site, base, child = passive()
    sense, switch, tie = site.inventory.signals
    inventory = site.inventory.model_copy(
        update={"signals": (sense, ar.Signal(name=switch.name, kind="signal"), tie)}
    )
    site = site.model_copy(
        update={"rules": replace(site.rules, sensitive_clock_spacing=0), "inventory": inventory}
    )
    base, child = captures(site, base.placements, inventory, child.route)
    assert ar.plan_analog_routes(site, base, trust=signed(base)).route is not None
    assert review(site, base, child).ok


def test_wire_traversal_changes_preserve_exact_conductor_multiplicity() -> None:
    site, base, child = passive()
    route = child.route
    reversed_wires = tuple(replace(w, start=w.end, end=w.start) for w in reversed(route.wires))
    flipped = replace(route, wires=reversed_wires)
    assert ar.route_sha256(flipped) == ar.route_sha256(route)
    assert review(site, base, child.model_copy(update={"route": flipped})).ok
    extra = replace(flipped, wires=(*reversed_wires, route.wires[0]))
    assert ar.route_sha256(extra) != ar.route_sha256(route)
    result = review(site, base, child.model_copy(update={"route": extra}))
    assert [item.code for item in result.findings] == ["route_mismatch"]


@pytest.mark.parametrize(
    "change",
    [
        "cell",
        "source",
        "outline",
        "revision",
        "parent",
        "predecessor",
        "receipt",
        "layout",
        "different_reopen",
        "missing_placement",
        "pose",
        "guard",
        "direction",
        "extra_placement",
    ],
)
def test_fixed_geometry_and_independent_receipts_are_required(change: str) -> None:
    site, base, child = passive()
    ring, *others = child.placements
    match change:
        case "cell":
            child = child.model_copy(update={"cell": "Another"})
        case "source":
            child = child.model_copy(update={"source_revision": "different"})
        case "outline":
            child = child.model_copy(update={"outline": box(0, 0, 46, 36)})
        case "revision":
            child = child.model_copy(
                update={"saved_revision": "fixed", "reopened_revision": "fixed"}
            )
        case "parent":
            child = child.model_copy(update={"fixed_sha256": digest("stale")})
        case "predecessor":
            child = child.model_copy(
                update={"save_previous_receipt_sha256": base.save_receipt_sha256}
            )
        case "receipt":
            child = child.model_copy(update={"reopen_receipt_sha256": base.reopen_receipt_sha256})
        case "layout":
            child = child.model_copy(
                update={
                    "saved_layout_sha256": base.saved_layout_sha256,
                    "reopened_layout_sha256": base.saved_layout_sha256,
                }
            )
        case "different_reopen":
            child = child.model_copy(update={"reopened_layout_sha256": digest("changed")})
        case "missing_placement":
            child = child.model_copy(update={"placements": tuple(others)})
        case "extra_placement":
            extra = ring.model_copy(
                update={"source": ring.source.model_copy(update={"name": "Spare"})}
            )
            child = child.model_copy(update={"placements": (*child.placements, extra)})
        case _:
            if change == "pose":
                ring = ring.model_copy(update={"pose": pose(0, 1)})
            elif change == "guard":
                ring = ring.model_copy(update={"opening": box(2, 4, 36, 32)})
            else:
                p = ring.pins[0]
                altered = p.model_copy(
                    update={"geometry": p.geometry.model_copy(update={"direction": "south"})}
                )
                ring = ring.model_copy(update={"pins": (altered,)})
            child = child.model_copy(update={"placements": (ring, *others)})
    with pytest.raises((ar.RoutesRejected, ValidationError)):
        review(site, base, child)


@pytest.mark.parametrize(
    "change",
    [
        "layer",
        "access",
        "box",
        "net",
        "direction",
        "io",
        "missing",
        "extra",
        "obstacle",
        "kind",
        "outside",
    ],
)
def test_measured_contact_and_obstacle_inventory_is_exact(change: str) -> None:
    site, base, child = passive()
    table = child.inventory
    top, *others = table.contacts
    if change == "obstacle":
        table = table.model_copy(update={"obstacles": ()})
    elif change == "kind":
        altered = table.signals[1].model_copy(update={"kind": "clock"})
        table = table.model_copy(update={"signals": (table.signals[0], altered, table.signals[2])})
    elif change == "missing":
        table = table.model_copy(update={"contacts": tuple(others)})
    elif change == "extra":
        added = contact("another", None, pin("ExtraPad", "Tie", 10, 28), 10, 28)
        table = table.model_copy(update={"contacts": (*others, top, added)})
    else:
        match change:
            case "layer":
                top = top.model_copy(update={"layer": "flat"})
            case "access":
                top = top.model_copy(update={"access": point(32, 30)})
            case "outside":
                top = top.model_copy(update={"access": point(36, 30)})
            case "net":
                top = top.model_copy(update={"pin": top.pin.model_copy(update={"net": "Sense"})})
            case "box":
                top = top.model_copy(update={"pin": pin("IOTie", "Tie", 32, 30)})
            case "direction":
                turn = top.pin.geometry.model_copy(update={"direction": "east"})
                top = top.model_copy(update={"pin": top.pin.model_copy(update={"geometry": turn})})
            case "io":
                top = top.model_copy(update={"io": "input"})
        table = table.model_copy(update={"contacts": (top, *others)})
    with pytest.raises((ar.RoutesRejected, ValidationError)):
        review(site, base, child.model_copy(update={"inventory": table}))


def test_plan_is_neither_a_reopen_receipt_nor_an_authenticated_observation() -> None:
    site, base, child = passive()
    trust = signed(base)
    with pytest.raises(ar.RoutesRejected, match="untrusted_capture"):
        ar.channel_problem(
            site, base, trust=trust.model_copy(update={"readback_sha256": child.site_sha256})
        )
    with pytest.raises(ar.RoutesRejected, match="untrusted_capture"):
        ar.channel_problem(site.model_copy(update={"max_states": 12}), base, trust=trust)
    with pytest.raises(TypeError):
        ar.channel_problem(site, child, trust=signed(child))
    with pytest.raises(ValidationError):
        ar.channel_problem(site, base.model_copy(update={"route": wires()}), trust=trust)
    result = ar.plan_analog_routes(site, base, trust=trust)
    with pytest.raises(ValidationError):
        ar.check_analog_routes(
            site,
            base,
            child.model_copy(update={"route": result}),
            fixed_trust=trust,
            reopened_trust=signed(child),
            planned_route_sha256=ar.route_sha256(wires()),
        )


def test_reopen_keeps_missing_and_redundant_wires_visible(monkeypatch: pytest.MonkeyPatch) -> None:
    site, base, child = passive()

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("channel planner used during observation")

    monkeypatch.setattr(ch, "plan_channels", forbidden)
    assert review(site, base, child).ok
    segments = wires().wires
    for broken in (replace(wires(), vias=()), replace(wires(), wires=segments[:6] + segments[8:])):
        altered = child.model_copy(update={"route": broken})
        result = review(site, base, altered)
        assert {"open_net", "route_mismatch"} <= {f.code for f in result.findings}
    # The upper landing already touches the top contact. Dropping the short
    # vertical segment changes the inventory even though the net remains joined.
    reduced = replace(wires(), wires=segments[1:])
    result = review(site, base, child.model_copy(update={"route": reduced}))
    assert {f.code for f in result.findings} == {"route_mismatch"}
    duplicate = replace(wires(), wires=(*wires().wires, wires().wires[0]))
    result = review(site, base, child.model_copy(update={"route": duplicate}))
    assert "route_mismatch" in {f.code for f in result.findings}


@pytest.mark.parametrize(
    "change",
    [
        "finger_trust",
        "device_missing",
        "foreign_receipt",
        "shared_missing",
        "terminal_swap",
        "alternate_pin",
        "unit_missing",
    ],
)
def test_finger_proof_remains_mandatory_in_routed_revision(change: str) -> None:
    site, base, child = matched()
    first, *remaining = child.devices
    if change == "foreign_receipt":
        first = first.model_copy(update={"reopen_receipt_sha256": digest("foreign")})
    elif change not in ("finger_trust", "device_missing"):
        measured = first.placement
        unit, peer = measured.units
        sites = unit.accesses
        if change == "shared_missing":
            unit = unit.model_copy(update={"accesses": sites[:-1]})
        elif change == "terminal_swap":
            altered = sites[0].model_copy(
                update={"geometry": sites[0].geometry.model_copy(update={"name": "S"})}
            )
            unit = unit.model_copy(update={"accesses": (altered, *sites[1:])})
        elif change == "alternate_pin":
            altered = sites[0].model_copy(update={"geometry": pin("D", "Out", 8, 6).geometry})
            unit = unit.model_copy(update={"accesses": (altered, *sites[1:])})
        units = (unit,) if change == "unit_missing" else (unit, peer)
        first = first.model_copy(update={"placement": measured.model_copy(update={"units": units})})
    devices = tuple(remaining) if change == "device_missing" else (first, *remaining)
    child = child.model_copy(update={"devices": devices})
    trust = signed(child)
    if change == "finger_trust":
        trust = trust.model_copy(update={"devices": signed(base).devices})
    with pytest.raises((ar.RoutesRejected, f.FingersRejected)):
        ar.check_analog_routes(
            site,
            base,
            child,
            fixed_trust=signed(base),
            reopened_trust=trust,
            planned_route_sha256=ar.route_sha256(child.route),
        )


@pytest.mark.parametrize(
    "change", ["missing", "alias", "representatives", "wrong_pose", "wrong_boundary"]
)
def test_an_incomplete_registration_cannot_replace_measured_mos_contacts(change: str) -> None:
    site, base, _ = matched()
    if change in ("missing", "alias"):
        first, *rest = site.inventory.contacts
        if change == "alias":
            rest.append(first.model_copy(update={"access_id": "not-registered"}))
        table = site.inventory.model_copy(update={"contacts": tuple(rest)})
        site = site.model_copy(update={"inventory": table})
        base = base.model_copy(update={"inventory": table})
    else:
        first_device, *others = site.devices
        if change == "representatives":
            first_device = first_device.model_copy(update={"expected_pins": None})
        elif change == "wrong_pose":
            first_device = first_device.model_copy(update={"pose": pose(6, 4)})
        else:
            first_device = first_device.model_copy(update={"expected_boundary": box(4, 4, 18, 28)})
        site = site.model_copy(update={"devices": (first_device, *others)})
    base = base.model_copy(update={"site_sha256": canonical_digest(site)})
    with pytest.raises(ar.RoutesRejected):
        ar.channel_problem(site, base, trust=signed(base))


# Name, net and measured world ordinate. Every unit has its own D/G/B
# access. A single measured S site belongs to both fingers in each device.
TERMS = (("D", "Out", 6), ("G", "Select", 12), ("B", "Base", 18), ("S", "Common", 24))


def matched() -> Example:
    width = f.Length(value="7", unit="nm")
    length = f.Length(value="3", unit="nm")
    values = f.MosValues(
        finger_width=width,
        length=length,
        total_width=f.Length(value="14", unit="nm"),
        total_width_basis="overall",
        m=1,
        fingers=2,
        effective_parallel=2,
    )
    params = tuple(
        a.Parameter(name=k, value=v, unit=unit)
        for k, v, unit in (
            ("Each", "7", "nm"),
            ("Pitch", "3", "nm"),
            ("Total", "14", "nm"),
            ("Copies", "1", "1"),
            ("Units", "2", "1"),
        )
    )
    terminals = tuple(
        pin(term, net, 6 if term == "S" else 2, y - 4).geometry for term, net, y in TERMS
    )
    variant = a.Variant(
        key="pair",
        kind="mos",
        parameters=params,
        boundary=box(0, 0, 12, 24),
        terminals=terminals,
        orientations=("R0", "MY"),
    )
    ends = tuple(a.Connection(terminal=t, net=n) for t, n, _ in TERMS)
    units = tuple(
        f.RegisteredUnit(
            key=f.UnitKey(copy_index=1, finger_index=i),
            pose=pose(0, 0) if i == 1 else pose(12, 0, "MY"),
            width=width,
            length=length,
            boundary=box(0, 0, 8, 24),
            accesses=tuple(
                f.Access(
                    access_id="shared" if t.name == "S" else t.name.lower() + str(i), geometry=t
                )
                for t in terminals
            ),
        )
        for i in (1, 2)
    )
    devices = f.FingerRegistry(
        grid_dbu=1,
        variants=(
            f.FingerVariant(
                key="pair",
                values=values,
                parameters=params,
                boundary=variant.boundary,
                terminals=f.MosTerminals(drain="D", gate="G", source="S", bulk="B"),
                sizing_bindings=f.SizingBindings(
                    finger_width="Each",
                    length="Pitch",
                    total_width="Total",
                    m="Copies",
                    fingers="Units",
                ),
                orientations=variant.orientations,
                units=units,
            ),
        ),
    )
    outline = box(0, 0, 82, 32)
    placements = []
    observed = []
    requests = []
    contacts = []
    # Explicit observed centers, independent of the placement/route planners.
    for name, origin, x1, x2, common in (
        ("OuterA", 4, 6, 14, 10),
        ("Left", 20, 22, 30, 26),
        ("Right", 56, 54, 46, 50),
        ("OuterB", 72, 70, 62, 66),
    ):
        low, high = min(x1, x2) - 2, max(x1, x2) + 2
        source = a.Instance(name=name, variant="pair", parameters=params, connections=ends)
        row = a.Placement(
            source=source,
            pose=pose(origin, 4, "R0" if x1 < x2 else "MY"),
            boundary=box(low, 4, high, 28),
            pins=tuple(pin(t, n, common if t == "S" else x1, y) for t, n, y in TERMS),
        )
        placements.append(row)
        requests.append(
            f.FingersRequest(
                source=source,
                values=values,
                source_revision="sample",
                placement_revision="fixed",
                outline=outline,
                pose=row.pose,
                expected_boundary=row.boundary,
                expected_pins=row.pins,
                units=tuple(f.UnitConnections(key=u.key, connections=ends) for u in units),
            )
        )
        actual = []
        for i, x in enumerate((x1, x2), 1):
            accesses = []
            for t, n, y in TERMS:
                site_id = "shared" if t == "S" else t.lower() + str(i)
                cx = common if t == "S" else x
                placed = pin(t, n, cx, y)
                accesses.append(f.PlacedAccess(access_id=site_id, geometry=placed.geometry, net=n))
                if t != "S" or i == 1:
                    contacts.append(
                        contact(
                            name.lower() + "-" + site_id, name, placed, cx, y, access_id=site_id
                        )
                    )
            actual.append(
                f.PlacedUnit(
                    key=f.UnitKey(copy_index=1, finger_index=i),
                    pose=pose(low, 4) if x < common else pose(high, 4, "MY"),
                    boundary=box(low, 4, low + 8, 28) if x < common else box(high - 8, 4, high, 28),
                    width=width,
                    length=length,
                    connections=ends,
                    accesses=tuple(accesses),
                )
            )
        observed.append(
            f.FingersPlacement(
                source_revision="sample",
                placement_revision="fixed",
                source=source,
                pose=row.pose,
                values=values,
                boundary=row.boundary,
                units=tuple(actual),
            )
        )

    for t, n, y in TERMS:
        contacts.append(contact("top-" + t.lower(), None, pin("Top" + t, n, 78, y), 78, y))
    group = a.MirrorPair(
        members=a.PairMembers(first="Left", second="Right"),
        axis="x",
        coordinate_dbu=38,
        dummies=a.PairMembers(first="OuterA", second="OuterB"),
    )
    request = a.PlacementRequest(
        source_revision="sample",
        outline=outline,
        instances=tuple(row.source for row in placements),
        pairs=(group,),
        anchors=(
            a.Anchor(instance="Left", pose=pose(20, 4)),
            a.Anchor(instance="OuterA", pose=pose(4, 4)),
        ),
    )
    inventory = ar.Inventory(
        signals=tuple(ar.Signal(name=n, kind="signal") for _, n, _ in TERMS),
        contacts=tuple(sorted(contacts, key=lambda c: c.access.x)),
        obstacles=(),
    )
    site = ar.RoutingSite(
        cell="Matched",
        fixed_revision="fixed",
        routed_revision="linked",
        registry=a.Registry(grid_dbu=1, variants=(variant,)),
        request=request,
        finger_registry=devices,
        devices=tuple(requests),
        rules=rules(),
        inventory=inventory,
        max_states=4500,
    )
    route = ch.Route(
        tuple(w for t, n, y in TERMS for w in horizontal(n, 10 if t == "S" else 6, 78, y))
    )
    return site, *captures(site, tuple(placements), inventory, route, tuple(observed))


def test_mirrored_mos_and_dummies_keep_all_accesses_and_fold_only_shared_ids() -> None:
    site, fixed, child = matched()
    problem = ar.channel_problem(site, fixed, trust=signed(fixed))
    assert len(problem.ports) == 32
    assert sum(p.name.endswith("-shared") for p in problem.ports) == 4
    assert sum(p.name.startswith("outer") for p in problem.ports) == 14
    result = ar.plan_analog_routes(site, fixed, trust=signed(fixed))
    assert result.route is not None, result.reason
    review = ar.check_analog_routes(
        site,
        fixed,
        child,
        fixed_trust=signed(fixed),
        reopened_trust=signed(child),
        planned_route_sha256=ar.route_sha256(result.route),
    )
    assert review.ok, review.findings


def test_wire_centerline_is_not_a_physical_edge_grid_waiver() -> None:
    site, base, child = passive()
    site = site.model_copy(update={"registry": site.registry.model_copy(update={"grid_dbu": 2})})
    base = base.model_copy(update={"site_sha256": canonical_digest(site)})
    child = child.model_copy(
        update={"site_sha256": canonical_digest(site), "fixed_sha256": canonical_digest(base)}
    )
    result = ar.plan_analog_routes(site, base, trust=signed(base))
    assert result.route is None and result.reason == "physical_grid"
    assert {issue.code for issue in review(site, base, child).findings} == {"physical_grid"}


def test_independent_json_captures_can_be_checked_without_object_identity() -> None:
    site, base, child = passive()
    observed = ar.RoutedReadback.model_validate_json(child.model_dump_json())
    result = ar.check_analog_routes(
        ar.RoutingSite.model_validate_json(site.model_dump_json()),
        ar.FixedReadback.model_validate_json(base.model_dump_json()),
        observed,
        fixed_trust=signed(base),
        reopened_trust=signed(child),
        planned_route_sha256=ar.route_sha256(wires()),
    )
    assert result.ok
