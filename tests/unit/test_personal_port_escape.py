"""Fictional passive plates with a two-cut and a one-cut channel drop."""

from dataclasses import replace

import pytest
from test_personal_channels import registration
from test_personal_hierarchy import box, definition, pin, reopen_record

from cadence_mcp_bridge import personal_channels as ch
from cadence_mcp_bridge.personal_hierarchy import CellRef, ReopenRecord
from cadence_mcp_bridge.personal_port_escape import (
    Contacts,
    Escape,
    Inventory,
    Registration,
    check_reopened,
    plan_escape,
)


def _drop(name: str, net: str, y: int, width: int, centers: tuple[int, ...]) -> Escape:
    half = width // 2
    return Escape(
        plate=ch.Port(name, net, "roof", ch.Box(2, y - 6, 14, y + 8), (8, y)),
        stub=ch.Wire(net, "roof", (8, y), (24, y), width),
        cut_layer="join",
        cuts=tuple(ch.Box(x - 1, y - 1, x + 1, y + 1) for x in centers),
        pad=ch.Port(name, net, "v", ch.Box(24 - half, y - half, 24 + half, y + half), (24, y)),
    )


def _site() -> Registration:
    inventory = Inventory(
        escapes=(_drop("a.pos", "sense", 8, 8, (22, 26)), _drop("b.pos", "drive", 32, 4, (24,))),
        obstacles=(
            ch.Obstacle("a.neg", "v", ch.Box(1, 1, 16, 18)),
            ch.Obstacle("trace", "roof", ch.Box(42, 2, 46, 8)),
        ),
    )
    return Registration(
        binding=definition("adapter", box(0, 0, 52, 48), ()).binding,
        rule_pack_sha256=pin("synthetic-drop"),
        outline=ch.Box(0, 0, 52, 48),
        grid=1,
        channels=registration(),
        nets=(ch.Net("sense", "sensitive"), ch.Net("drive")),
        upper=ch.Metal("roof", "H", 2, 2, 12, 2),
        cut_layer="join",
        via=ch.ViaRule(2, 1, 1, 1),
        max_length=16,
        wide_width=8,
        wide_count=2,
        wide_spacing=2,
        inventory=inventory,
    )


def _record(site: Registration, seen: Inventory) -> ReopenRecord:
    return reopen_record(
        CellRef(binding=site.binding, layout_sha256=pin("sample")), seen.sha256, 90
    )


def _check(site: Registration, seen: Inventory) -> Contacts:
    record = _record(site, seen)
    return check_reopened(
        site,
        seen,
        record,
        trusted_registration_sha256=site.sha256,
        trusted_readback_sha256=record.sha256,
    )


def test_independent_observation_reversed_inventory_and_channel_connection() -> None:
    site = _site()
    # Separate measured records in a different enumeration order.
    seen = Inventory(
        escapes=(
            Escape(
                plate=ch.Port("b.pos", "drive", "roof", ch.Box(2, 26, 14, 40), (8, 32)),
                stub=ch.Wire("drive", "roof", (8, 32), (24, 32), 4),
                cut_layer="join",
                cuts=(ch.Box(23, 31, 25, 33),),
                pad=ch.Port("b.pos", "drive", "v", ch.Box(22, 30, 26, 34), (24, 32)),
            ),
            Escape(
                plate=ch.Port("a.pos", "sense", "roof", ch.Box(2, 2, 14, 16), (8, 8)),
                stub=ch.Wire("sense", "roof", (8, 8), (24, 8), 8),
                cut_layer="join",
                cuts=(ch.Box(25, 7, 27, 9), ch.Box(21, 7, 23, 9)),
                pad=ch.Port("a.pos", "sense", "v", ch.Box(20, 4, 28, 12), (24, 8)),
            ),
        ),
        obstacles=(
            ch.Obstacle("trace", "roof", ch.Box(42, 2, 46, 8)),
            ch.Obstacle("a.neg", "v", ch.Box(1, 1, 16, 18)),
        ),
    )
    measured = _check(site, seen)
    assert measured == plan_escape(site, trusted_registration_sha256=site.sha256)
    assert measured.obstacles == (
        seen.obstacles[1],
        ch.Obstacle("plate/b.pos", "v", ch.Box(2, 26, 14, 40)),
    )
    other = (
        ch.Port("first", "sense", "v", ch.Box(23, 17, 25, 19), (24, 18)),
        ch.Port("second", "drive", "v", ch.Box(23, 43, 25, 45), (24, 44)),
    )
    plan = measured.plan_channels(other)
    assert plan.route is not None
    pins = tuple(e.pad for e in seen.escapes) + other
    assert measured.check_channels(plan.route, other, observed_ports=pins).ok


@pytest.mark.parametrize(
    ("net", "role", "other_role", "layer", "start", "end", "allowed"),
    [
        # A lower horizontal wire passes beneath the plate. The upper channel
        # already has a larger obstacle here, which must not mask the plate.
        ("sense", "sensitive", "clock", "h", (2, 8), (16, 8), False),
        ("sense", "sensitive", "signal", "h", (2, 8), (16, 8), True),
        ("sense", "sensitive", "clock", "h", (2, 18), (16, 18), False),
        ("sense", "sensitive", "clock", "h", (2, 20), (16, 20), True),
        # Only the upper stub crosses the vertical wire. Its footprint clears
        # both the plate and the landing by the exact registered spacing.
        ("drive", "control", "sensitive", "v", (18, 22), (18, 42), False),
        ("drive", "control", "signal", "v", (18, 22), (18, 42), True),
    ],
)
def test_plate_and_stub_are_protected_on_both_channels(
    net: str, role: str, other_role: str, layer: str, start: ch.Point, end: ch.Point, allowed: bool
) -> None:
    def terminal(name: str, p: ch.Point) -> ch.Port:
        return ch.Port(name, "clk", layer, ch.Box(*p, *p).expand(1), p)

    source = _site()
    nets = tuple(ch.Net(n.name, role if n.name == net else "signal") for n in source.nets)
    site = source.model_copy(update={"nets": (*nets, ch.Net("clk", other_role))})
    projected = plan_escape(site, trusted_registration_sha256=site.sha256)
    with pytest.raises(ValueError, match="guarded_channels_required"):
        _ = projected.ports
    other = (
        ch.Port("first", "sense", "v", ch.Box(23, 17, 25, 19), (24, 18)),
        ch.Port("second", "drive", "v", ch.Box(23, 43, 25, 45), (24, 44)),
        terminal("left", start),
        terminal("right", end),
    )
    plan = projected.plan_channels(other)
    measured = _check(site, site.inventory)
    wires = ch.Route(
        (
            ch.Wire("sense", "v", (24, 8), (24, 18), 2),
            ch.Wire("drive", "v", (24, 32), (24, 44), 2),
            ch.Wire("clk", layer, start, end, 2),
        )
    )
    ports = tuple(e.pad for e in site.inventory.escapes) + other
    review = measured.check_channels(wires, other, observed_ports=ports)
    assert (plan.route is not None) == review.ok == allowed
    if not allowed:
        assert plan.reason == review.findings[0].code == "sensitive_clock_spacing"


def test_escape_net_classification_is_pinned_and_complete() -> None:
    site = _site()
    signal = site.model_copy(update={"nets": (ch.Net("sense"), ch.Net("drive"))})
    with pytest.raises(ValueError, match="untrusted_escape_registration"):
        plan_escape(signal, trusted_registration_sha256=site.sha256)
    assert len(plan_escape(signal, trusted_registration_sha256=signal.sha256).ports) == 2
    for nets in ((ch.Net("sense"),), (*site.nets, ch.Net("sense"))):
        changed = site.model_copy(update={"nets": nets})
        with pytest.raises(ValueError):
            plan_escape(changed, trusted_registration_sha256=changed.sha256)


def test_only_the_larger_via_landings_break_the_plate_isolation() -> None:
    site = _site().model_copy(
        update={"nets": (ch.Net("sense"), ch.Net("drive", "sensitive"), ch.Net("clk", "clock"))}
    )
    other = (
        ch.Port("first", "sense", "v", ch.Box(23, 17, 25, 19), (24, 18)),
        ch.Port("second", "drive", "v", ch.Box(23, 43, 25, 45), (24, 44)),
        ch.Port("left", "clk", "h", ch.Box(1, 21, 3, 23), (2, 22)),
        ch.Port("end", "clk", "v", ch.Box(11, 19, 13, 21), (12, 20)),
    )
    pins = tuple(e.pad for e in site.inventory.escapes) + other
    pad = ch.Landing("clk", ch.Box(10, 20, 14, 24))
    # The wires end three units below the plate. Both via pads reach closer.
    route = ch.Route(
        (
            ch.Wire("sense", "v", (24, 8), (24, 18), 2),
            ch.Wire("drive", "v", (24, 32), (24, 44), 2),
            ch.Wire("clk", "h", (2, 22), (12, 22), 2),
            ch.Wire("clk", "v", (12, 22), (12, 20), 2),
        ),
        (ch.Via("clk", (12, 22), ch.Box(11, 21, 13, 23), pad, pad),),
    )
    contacts = _check(site, site.inventory)
    result = contacts.check_channels(route, other, observed_ports=pins)
    assert result.findings == (ch.Finding("sensitive_clock_spacing", ("upper/b.pos", "via:0")),)


def test_missing_repeated_and_reassigned_plates_do_not_pass() -> None:
    site = _site()
    data = site.inventory
    a, b = data.escapes
    renamed = a.model_copy(
        update={"plate": replace(a.plate, name="z.pos"), "pad": replace(a.pad, name="z.pos")}
    )
    for rows in ((a,), (a, b, a), (renamed, b), (a.model_copy(update={"pad": b.pad}), b)):
        with pytest.raises(ValueError):
            _check(site, data.model_copy(update={"escapes": rows}))


def test_missing_cut_spacing_and_both_enclosures_rechecked_in_observation() -> None:
    site = _site()
    data = site.inventory
    a, b = data.escapes
    for cuts, reason in (
        (a.cuts[:1], "insufficient_escape_cuts"),
        ((a.cuts[0], ch.Box(24, 7, 26, 9)), "escape_cut_spacing"),
        ((a.cuts[0], a.cuts[0]), "escape_cut_spacing"),
        ((ch.Box(20, 7, 22, 9), a.cuts[1]), "escape_cut_or_enclosure"),
        ((ch.Box(21, 7, 22, 9), a.cuts[1]), "escape_cut_or_enclosure"),
    ):
        with pytest.raises(ValueError, match=reason):
            _check(
                site, data.model_copy(update={"escapes": (a.model_copy(update={"cuts": cuts}), b)})
            )
    for rule in (replace(site.via, lower_enclosure=2), replace(site.via, upper_enclosure=2)):
        changed = site.model_copy(update={"via": rule})
        with pytest.raises(ValueError, match="escape_cut_or_enclosure"):
            plan_escape(changed, trusted_registration_sha256=changed.sha256)


def test_opens_reversed_connections_shorts_and_blocked_landings() -> None:
    site = _site()
    data = site.inventory
    a, b = data.escapes
    for changed, reason in (
        (a.model_copy(update={"stub": replace(a.stub, end=(18, 8))}), "escape_access_mismatch"),
        (
            a.model_copy(update={"stub": replace(a.stub, start=(24, 8), end=(8, 8))}),
            "escape_access_mismatch",
        ),
        (a.model_copy(update={"cut_layer": "other"}), "escape_terminal_or_layer"),
        (a.model_copy(update={"pad": replace(a.pad, layer="h")}), "escape_terminal_or_layer"),
        (_drop("a.pos", "sense", 24, 8, (22, 26)), "upper_escape_short_or_spacing"),
        (
            a.model_copy(update={"pad": replace(a.pad, box=ch.Box(20, 4, 28, 34))}),
            "lower_escape_short_or_spacing",
        ),
    ):
        with pytest.raises(ValueError, match=reason):
            _check(site, data.model_copy(update={"escapes": (changed, b)}))
    for layer, reason in (("v", "blocked_escape_landing"), ("roof", "upper_escape_obstacle")):
        intruder = ch.Obstacle("crossing", layer, ch.Box(20, 6, 23, 12))
        with pytest.raises(ValueError, match=reason):
            _check(site, data.model_copy(update={"obstacles": (*data.obstacles, intruder)}))
    with pytest.raises(ValueError, match="escape_inventory_changed"):
        _check(site, data.model_copy(update={"obstacles": ()}))


def test_registered_minima_grid_and_independent_receipts() -> None:
    site = _site()
    for changes in (
        {"max_length": 8},
        {"grid": 2},
        {"upper": replace(site.upper, min_area=500)},
        {"upper": replace(site.upper, width=6)},
        {"cut_layer": "roof"},
        {"channels": replace(site.channels, layers=site.channels.layers[::-1])},
    ):
        changed = site.model_copy(update=changes)
        with pytest.raises(ValueError):
            plan_escape(changed, trusted_registration_sha256=changed.sha256)
    with pytest.raises(ValueError, match="untrusted_escape_registration"):
        plan_escape(site, trusted_registration_sha256=pin("different"))
    record = _record(site, site.inventory)
    for wrong in (
        record.model_copy(update={"projection_sha256": pin("stale")}),
        record.model_copy(update={"reopen_previous_receipt_sha256": pin("another-save")}),
    ):
        with pytest.raises(ValueError):
            check_reopened(
                site,
                site.inventory,
                wrong,
                trusted_registration_sha256=site.sha256,
                trusted_readback_sha256=wrong.sha256,
            )


def test_cut_keepout_is_projected_and_guarded_even_beyond_the_pad() -> None:
    site = _site()
    broad = _drop("a.pos", "sense", 8, 10, (21, 27))
    for right in (17, 18):
        # The landing starts at 19. Both cases clear the metal obstacle
        # margin. Only the first also clears the wider cut spacing.
        obstacle = ch.Obstacle("reserved", "join", ch.Box(16, 7, right, 9))
        data = Inventory(escapes=(broad,), obstacles=(obstacle,))
        reg = site.model_copy(update={"inventory": data, "wide_spacing": 3})
        if right == 17:
            assert replace(obstacle, layer="v") in _check(reg, data).obstacles
        else:
            with pytest.raises(ValueError, match="escape_cut_obstacle"):
                _check(reg, data)


def test_pad_access_must_be_on_the_channel_grid() -> None:
    site = _site()
    a, b = site.inventory.escapes
    changed = a.model_copy(
        update={"stub": replace(a.stub, end=(23, 8)), "pad": replace(a.pad, access=(23, 8))}
    )
    with pytest.raises(ValueError, match="escape_access_mismatch"):
        _check(site, site.inventory.model_copy(update={"escapes": (changed, b)}))
