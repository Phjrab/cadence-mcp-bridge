"""Synthetic rectangular guards. Observations are independent of the coverage algorithm."""

from fractions import Fraction

import pytest
from pydantic import ValidationError

from cadence_mcp_bridge import personal_analog as a
from cadence_mcp_bridge import personal_guard as g
from cadence_mcp_bridge.layout_models import LayoutBBox, LayoutPoint
from cadence_mcp_bridge.variable_contracts import canonical_digest


def box(x: int, y: int, u: int, v: int) -> LayoutBBox:
    return LayoutBBox(lower_left=LayoutPoint(x=x, y=y), upper_right=LayoutPoint(x=u, y=v))


def pin(name: str, bounds: LayoutBBox) -> a.Terminal:
    return a.Terminal(name=name, boundary=bounds, pin=bounds, direction="north")


def example(*, power: bool = False) -> tuple[g.GuardRegistration, g.GuardReadback]:
    domain = (
        g.Domain(region="Upper", net="Feed", potential="power", polarity="n")
        if power
        else g.Domain(region="Lower", net="Ref", potential="substrate", polarity="p")
    )
    terminal = pin("Body", box(2, 14, 6, 18))
    frame = a.Variant(
        key="enclosure",
        kind="guard_ring",
        boundary=box(0, 0, 40, 40),
        opening=box(8, 8, 32, 32),
        parameters=(),
        orientations=("R0",),
        terminals=(terminal,),
    )
    body = a.Variant(
        key="component",
        kind="resistor",
        boundary=box(0, 0, 8, 8),
        parameters=(),
        orientations=("R0",),
        terminals=(pin("P", box(0, 2, 2, 6)), pin("N", box(6, 2, 8, 6))),
    )
    ring = a.Instance(
        name="Surround",
        variant=frame.key,
        parameters=(),
        connections=(a.Connection(terminal="Body", net=domain.net),),
    )
    device = a.Instance(
        name="Inside",
        variant=body.key,
        parameters=(),
        connections=(
            a.Connection(terminal="P", net="Signal"),
            a.Connection(terminal="N", net="Return"),
        ),
    )
    zero = a.Pose(origin=LayoutPoint(x=0, y=0), orientation="R0")
    center = a.Pose(origin=LayoutPoint(x=16, y=16), orientation="R0")
    request = a.PlacementRequest(
        source_revision="example",
        outline=frame.boundary,
        instances=(ring, device),
        anchors=(
            a.Anchor(instance="Surround", pose=zero),
            a.Anchor(instance="Inside", pose=center),
        ),
    )
    region = g.Area(name="inner", domain=domain, box=box(16, 16, 24, 24))
    spec = g.GuardRegistration(
        registry=a.Registry(grid_dbu=1, variants=(frame, body)),
        request=request,
        instance="Surround",
        revision="observed",
        domain=domain,
        active=g.Band(
            layer="Diff",
            outer=box(1, 1, 39, 39),
            opening=box(7, 7, 33, 33),
            objects=("a-low", "a-high", "a-left", "a-right"),
        ),
        implant=g.Band(
            layer="Select",
            outer=box(0, 0, 40, 40),
            opening=box(8, 8, 32, 32),
            objects=("i-low", "i-high", "i-left", "i-right"),
        ),
        metal=g.Band(
            layer="Foil",
            outer=box(1, 1, 39, 39),
            opening=box(7, 7, 33, 33),
            objects=("m-low", "m-high", "m-left", "m-right"),
        ),
        implant_over_active_dbu=1,
        contacts=g.ContactRule(
            layer="Link",
            objects=("link-a", "link-b", "link-c", "link-d"),
            width_dbu=2,
            height_dbu=2,
            active_enclosure_dbu=2,
            metal_enclosure_dbu=2,
            implant_enclosure_dbu=3,
            spacing_metric="euclidean_edge",
            min_spacing_dbu=30,
        ),
        distance_metric="euclidean_to_cut_center",
        max_band_distance_dbu=17,
        protected=(g.Protected(area=region, max_distance_dbu=23),),
    )
    rows = (
        a.Placement(
            source=ring,
            pose=zero,
            boundary=box(0, 0, 40, 40),
            opening=box(8, 8, 32, 32),
            pins=(a.PlacedPin(geometry=terminal, net=domain.net),),
        ),
        a.Placement(
            source=device,
            pose=center,
            boundary=box(16, 16, 24, 24),
            pins=(
                a.PlacedPin(geometry=pin("P", box(16, 18, 18, 22)), net="Signal"),
                a.PlacedPin(geometry=pin("N", box(22, 18, 24, 22)), net="Return"),
            ),
        ),
    )

    def shape(key: str, role: g.Role, layer: str, rect: LayoutBBox) -> g.Shape:
        return g.Shape(object_id=key, role=role, layer=layer, box=rect, domain=domain)

    obs = g.GuardReadback(
        source_revision="example",
        registration_sha256=canonical_digest(spec),
        saved_revision="observed",
        reopened_revision="observed",
        saved_layout_sha256="a" * 64,
        reopened_layout_sha256="a" * 64,
        save_receipt_sha256="b" * 64,
        reopen_receipt_sha256="c" * 64,
        reopen_previous_receipt_sha256="b" * 64,
        placements=rows,
        terminal_layer="Foil",
        areas=(region,),
        shapes=(
            shape("a-low", "active", "Diff", box(1, 1, 39, 7)),
            shape("a-high", "active", "Diff", box(1, 33, 39, 39)),
            shape("a-left", "active", "Diff", box(1, 7, 7, 33)),
            shape("a-right", "active", "Diff", box(33, 7, 39, 33)),
            shape("i-low", "implant", "Select", box(0, 0, 40, 8)),
            shape("i-high", "implant", "Select", box(0, 32, 40, 40)),
            shape("i-left", "implant", "Select", box(0, 8, 8, 32)),
            shape("i-right", "implant", "Select", box(32, 8, 40, 32)),
            shape("m-low", "metal", "Foil", box(7, 1, 33, 7)),
            shape("m-high", "metal", "Foil", box(7, 33, 33, 39)),
            shape("m-left", "metal", "Foil", box(1, 1, 7, 39)),
            shape("m-right", "metal", "Foil", box(33, 1, 39, 39)),
            shape("link-a", "contact", "Link", box(3, 3, 5, 5)),
            shape("link-b", "contact", "Link", box(35, 3, 37, 5)),
            shape("link-c", "contact", "Link", box(3, 35, 5, 37)),
            shape("link-d", "contact", "Link", box(35, 35, 37, 37)),
        ),
    )
    return spec, obs


def audit(spec: g.GuardRegistration, obs: g.GuardReadback) -> g.GuardReport:
    # Model a separately pinned synthetic record, including negative measurements.
    captured = obs.model_copy(update={"registration_sha256": canonical_digest(spec)})
    return g.check_guard(
        spec,
        captured,
        trusted_spec_sha256=canonical_digest(spec),
        trusted_readback_sha256=canonical_digest(captured),
    )


def changed(obs: g.GuardReadback, key: str, **updates: object) -> g.GuardReadback:
    return obs.model_copy(
        update={
            "shapes": tuple(
                s.model_copy(update=updates) if s.object_id == key else s for s in obs.shapes
            )
        }
    )


@pytest.mark.parametrize("power", [True, False])
def test_full_stripes_active_corners_and_continuous_interior(power: bool) -> None:
    spec, obs = example(power=power)
    result = audit(spec, obs)
    assert result.passed and result.contact_count == 4
    assert result.minimum_spacing_squared_dbu2 == 900
    active, inside = result.distances
    assert active.maximum_squared_dbu2 == 16**2 + 3**2
    assert inside.maximum_squared_dbu2 == 2 * 16**2
    assert active.status == inside.status == "pass"
    assert audit(spec, obs.model_copy(update={"shapes": obs.shapes[::-1]})) == result


def test_interior_voronoi_vertex_exceeds_limit_while_all_four_corners_pass() -> None:
    spec, obs = example()
    protected = spec.protected[0].model_copy(update={"max_distance_dbu": 22})
    result = audit(spec.model_copy(update={"protected": (protected,)}), obs)
    assert 2 * 12**2 < 22**2 < 2 * 16**2
    assert not result.passed
    assert result.distances[0].status == "pass"
    assert result.distances[1].status == "violation"
    assert [(f.code, f.subjects) for f in result.findings] == [("distance", ("inner",))]


def test_nonintegral_bisector_and_union_enclosure_across_seam() -> None:
    spec, obs = example()
    # The moved contact crosses the upper-right metal seam after expansion.
    # The worst point is the circumcenter (20, 1249/64), not a grid sample.
    rule = spec.contacts.model_copy(update={"min_spacing_dbu": 29})
    spec = spec.model_copy(update={"contacts": rule})
    result = audit(spec, changed(obs, "link-d", box=box(34, 35, 36, 37)))
    assert result.passed
    assert result.minimum_spacing_squared_dbu2 == 29**2
    assert result.distances[1].maximum_squared_dbu2 == 16**2 + Fraction(993, 64) ** 2


def test_different_band_limit_is_evaluated_separately() -> None:
    spec, obs = example()
    result = audit(spec.model_copy(update={"max_band_distance_dbu": 16}), obs)
    assert not result.passed
    assert [d.status for d in result.distances] == ["violation", "pass"]


def test_equal_missing_and_extra_area_cannot_cancel() -> None:
    spec, obs = example()
    obs = changed(obs, "a-left", box=box(1, 7, 6, 33))
    obs = changed(obs, "a-right", box=box(32, 7, 39, 33))
    report = audit(spec, obs)
    assert not report.passed
    assert {(f.code, f.area_dbu2) for f in report.findings} == {
        ("band_gap", 26),
        ("band_patch", 26),
        ("implant_enclosure", None),
    }
    assert next(f.subjects for f in report.findings if f.code == "implant_enclosure") == (
        "a-right",
    )


def test_diagonal_corner_touches_are_not_continuous() -> None:
    spec, obs = example()
    report = audit(spec, changed(obs, "a-low", box=box(7, 1, 33, 7)))
    assert not report.passed
    assert "disconnected_band" in {f.code for f in report.findings}
    assert [f.area_dbu2 for f in report.findings if f.code == "open_corner"] == [36, 36]
    assert all(d.status == "unverified" for d in report.distances)


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("minority", "polarity"),
        ("net", "foreign_net"),
        ("region", "foreign_domain"),
        ("potential", "foreign_domain"),
        ("other_layer", "role_or_layer"),
        ("role", "role_or_layer"),
        ("no_cut", "missing_shape"),
        ("extra", "extra_shape"),
        ("wrong_size", "cut_size"),
        ("enclosure", "contact_enclosure"),
        ("no_terminal", "unconnected_terminal"),
        ("missing_area", "application_area_mismatch"),
        ("wrong_area", "application_area_mismatch"),
    ],
)
def test_uncertain_or_foreign_material_cannot_establish_distance(change: str, code: str) -> None:
    spec, obs = example()
    match change:
        case "minority":
            obs = changed(obs, "i-left", domain=spec.domain.model_copy(update={"polarity": "n"}))
        case "net":
            obs = changed(obs, "m-left", domain=spec.domain.model_copy(update={"net": "Else"}))
        case "region":
            obs = changed(obs, "link-a", domain=spec.domain.model_copy(update={"region": "Else"}))
        case "potential":
            obs = changed(
                obs, "link-a", domain=spec.domain.model_copy(update={"potential": "power"})
            )
        case "other_layer":
            obs = changed(obs, "m-low", layer="Other")
        case "role":
            obs = changed(obs, "a-high", role="implant")
        case "no_cut":
            obs = obs.model_copy(update={"shapes": obs.shapes[:-1]})
        case "extra":
            extra = obs.shapes[0].model_copy(update={"object_id": "patch"})
            obs = obs.model_copy(update={"shapes": (*obs.shapes, extra)})
        case "wrong_size":
            obs = changed(obs, "link-a", box=box(3, 3, 6, 5))
        case "enclosure":
            obs = changed(obs, "link-a", box=box(2, 3, 4, 5))
        case "no_terminal":
            obs = obs.model_copy(update={"terminal_layer": "Diff"})
        case "missing_area":
            obs = obs.model_copy(update={"areas": ()})
        case "wrong_area":
            other = obs.areas[0].model_copy(update={"box": box(18, 18, 22, 22)})
            obs = obs.model_copy(update={"areas": (other,)})
    report = audit(spec, obs)
    assert not report.passed and code in {f.code for f in report.findings}
    assert all(d.status == "unverified" for d in report.distances)


def test_spacing_and_enclosure_are_explicit_independent_checks() -> None:
    spec, obs = example()
    rule = spec.contacts.model_copy(update={"min_spacing_dbu": 31, "active_enclosure_dbu": 3})
    report = audit(spec.model_copy(update={"contacts": rule, "implant_over_active_dbu": 2}), obs)
    assert report.minimum_spacing_squared_dbu2 == 900
    assert {f.code for f in report.findings} == {
        "implant_enclosure",
        "contact_enclosure",
        "contact_spacing",
    }
    assert all(f.subjects[-1] == "active" for f in report.findings if f.code == "contact_enclosure")


def test_reject_omitted_rules_duplicate_layers_and_unrelated_domains() -> None:
    spec, obs = example()
    with pytest.raises(ValidationError):
        g.ContactRule.model_validate(spec.contacts.model_dump(exclude={"spacing_metric"}))
    with pytest.raises(ValidationError, match="duplicate guard layer"):
        audit(
            spec.model_copy(update={"metal": spec.metal.model_copy(update={"layer": "Diff"})}), obs
        )
    with pytest.raises(ValidationError, match="another tap domain"):
        area = obs.areas[0].model_copy(
            update={"domain": spec.domain.model_copy(update={"region": "Else"})}
        )
        audit(
            spec.model_copy(update={"protected": (g.Protected(area=area, max_distance_dbu=24),)}),
            obs,
        )
    with pytest.raises(ValidationError, match="duplicate observed guard"):
        audit(spec, obs.model_copy(update={"shapes": (*obs.shapes, obs.shapes[0])}))


def test_independent_receipts_and_analog_opening_remain_bound() -> None:
    spec, obs = example()
    with pytest.raises(ValueError, match="untrusted guard"):
        g.check_guard(
            spec,
            changed(obs, "m-left", layer="Other"),
            trusted_spec_sha256=canonical_digest(spec),
            trusted_readback_sha256=canonical_digest(obs),
        )
    with pytest.raises(ValidationError, match="receipt linkage"):
        audit(spec, obs.model_copy(update={"reopen_receipt_sha256": obs.save_receipt_sha256}))
    guard, part = obs.placements
    with pytest.raises(ValueError, match="placement not established"):
        guard = guard.model_copy(update={"opening": box(9, 9, 31, 31)})
        audit(spec, obs.model_copy(update={"placements": (guard, part)}))


def test_half_grid_cut_centers_keep_exact_squared_distances() -> None:
    spec, obs = example()
    rule = spec.contacts.model_copy(update={"width_dbu": 1})
    for name, x, y in (("link-a", 3, 3), ("link-b", 36, 3), ("link-c", 3, 35), ("link-d", 36, 35)):
        obs = changed(obs, name, box=box(x, y, x + 1, y + 2))
    result = audit(spec.model_copy(update={"contacts": rule}), obs)
    assert result.passed
    assert result.distances[1].maximum_squared_dbu2 == Fraction(2113, 4)


def test_each_registered_area_has_its_own_bound_including_equality() -> None:
    spec, obs = example()
    # The farthest corner from (4,4) has vector (6,8), exactly 10 DBU.
    extra = g.Area(name="secondary", domain=spec.domain, box=box(9, 9, 10, 12))
    second = g.Protected(area=extra, max_distance_dbu=10)
    obs = obs.model_copy(update={"areas": (extra, *obs.areas)})
    result = audit(spec.model_copy(update={"protected": (*spec.protected, second)}), obs)
    assert result.passed
    assert result.distances[-1].maximum_squared_dbu2 == 100
    tighter = second.model_copy(update={"max_distance_dbu": 9})
    result = audit(spec.model_copy(update={"protected": (*spec.protected, tighter)}), obs)
    assert [d.status for d in result.distances] == ["pass", "pass", "violation"]


def test_enrolled_fully_redundant_patch_is_not_an_independent_strip() -> None:
    spec, obs = example()
    metal = spec.metal.model_copy(update={"objects": (*spec.metal.objects, "patch")})
    patch = g.Shape(
        object_id="patch", role="metal", layer="Foil", domain=spec.domain, box=box(5, 2, 10, 4)
    )
    result = audit(
        spec.model_copy(update={"metal": metal}),
        obs.model_copy(update={"shapes": (*obs.shapes, patch)}),
    )
    assert not result.passed
    assert [(f.code, f.subjects) for f in result.findings] == [
        ("redundant_patch", ("metal", "patch"))
    ]


def test_entirely_missing_contacts_do_not_certify_zero_distance() -> None:
    spec, obs = example()
    result = audit(
        spec, obs.model_copy(update={"shapes": tuple(s for s in obs.shapes if s.role != "contact")})
    )
    assert not result.passed and result.contact_count == 0
    assert result.minimum_spacing_squared_dbu2 is None
    assert all(
        d.maximum_squared_dbu2 is None and d.status == "unverified" for d in result.distances
    )
    assert [f.code for f in result.findings] == ["missing_shape"] * 4


def test_unknown_metric_and_out_of_guard_application_cannot_be_estimated() -> None:
    spec, obs = example()
    with pytest.raises(ValidationError):
        audit(spec.model_copy(update={"distance_metric": "unregistered"}), obs)
    outside = obs.areas[0].model_copy(update={"box": box(5, 10, 12, 14)})
    protected = g.Protected(area=outside, max_distance_dbu=18)
    with pytest.raises(ValueError, match="outside the analog opening"):
        audit(
            spec.model_copy(update={"protected": (protected,)}),
            obs.model_copy(update={"areas": (outside,)}),
        )
