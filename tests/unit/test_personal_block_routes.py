"""Synthetic mirrored blocks with hidden internals and an independent wire inventory."""

from dataclasses import replace

import pytest
from test_personal_channels import registration
from test_personal_hierarchy import (
    approval,
    box,
    definition,
    phase,
    pin,
    place,
    reopen_record,
    revision,
    trusted,
)

from cadence_mcp_bridge import personal_channels as ch
from cadence_mcp_bridge import personal_hierarchy as h
from cadence_mcp_bridge.layout_models import LayerPurpose, LayoutBBox, LayoutPoint, LayoutTechnology
from cadence_mcp_bridge.personal_block_routes import (
    BlockRegistration,
    BlockRoutes,
    BlockRoutingImage,
    BlockRoutingPlan,
    BlockRoutingReadback,
    NetClass,
    TerminalAccess,
    VerifiedBlockRouting,
)
from cadence_mcp_bridge.schematic_plan import RevisionBinding


def _pad(name: str, net: str, layer: str, bounds: LayoutBBox) -> h.Port:
    return h.Port(port_id=name, net_id=net, layer=layer, purpose="pin", bbox_dbu=bounds)


def _access(instance: str | None, pad: h.Port, net: str, x: int, y: int) -> TerminalAccess:
    return TerminalAccess(
        instance_id=instance,
        port_id=pad.port_id,
        layer=pad.layer,
        purpose=pad.purpose,
        local_net_id=pad.net_id,
        root_net_id=net,
        local_bbox_dbu=pad.bbox_dbu,
        local_access_dbu=LayoutPoint(x=x, y=y),
    )


def _fixture(*, inset: int = 0, cover: bool = False) -> BlockRoutes:
    leaf = revision(
        definition(
            "unit",
            box(0, 0, 4, 6),
            (
                _pad("p", "internal-a", "h", box(0, 0, 2, 2)),
                _pad("q", "internal-b", "h", box(2, 4, 4, 6)),
            ),
        )
    )
    inner = place("inner", leaf.reference, 4, 4, "R0", (("p", "exposed"), ("q", "spare")))
    pad = _pad("pad", "exposed", "h", box(inset, 2, inset + 2, 4))
    macro = revision(
        definition("panel", box(0, 0, 10, 14), (pad,), (inner,)).model_copy(
            update={"nets": ("exposed", "spare")}
        )
    )
    left = place("left", macro.reference, 13, 3, "MY", (("pad", "quiet"),))
    right = place("right", macro.reference, 31, 3, "R0", (("pad", "tick"),))
    a = _pad("a", "quiet", "v", box(5, 7, 7, 9) if cover else box(17, 21, 19, 23))
    b = _pad("b", "tick", "v", box(25, 21, 27, 23))
    root = definition("board", box(0, 0, 44, 28), (a, b), (left, right))
    technology = LayoutTechnology(
        dbu_per_um=10,
        manufacturing_grid_dbu=1,
        allowed_layer_purposes=tuple(LayerPurpose(layer=n, purpose="pin") for n in ("h", "v")),
        supported_orientations=("R0", "MY"),
        provenance="synthetic_fixture",
    )
    observed_macro = h.HierarchyImage(
        root=macro.definition,
        technology_sha256=technology.semantic_sha256,
        occurrences=(
            h.Occurrence(
                path=("inner",),
                placement=inner,
                definition_sha256=leaf.definition.sha256,
                world_origin_dbu=LayoutPoint(x=4, y=4),
                world_orientation="R0",
                world_boundary=box(4, 4, 8, 10),
                world_ports=(
                    _pad("p", "internal-a", "h", box(4, 4, 6, 6)),
                    _pad("q", "internal-b", "h", box(6, 8, 8, 10)),
                ),
            ),
        ),
    )
    approvals = (approval(leaf, 30), approval(macro, 40, projection=observed_macro.sha256))
    plan = h.assemble_hierarchy(
        root, (leaf, macro), approvals, trust=trusted(technology, approvals[0], approvals)
    )
    # Fixed independent coordinates for each occurrence, including both
    # occurrences of the same internal leaf. No plan geometry is copied.
    seen = h.HierarchyImage(
        root=root,
        technology_sha256=technology.semantic_sha256,
        occurrences=(
            h.Occurrence(
                path=("left",),
                placement=left,
                definition_sha256=macro.definition.sha256,
                world_origin_dbu=LayoutPoint(x=13, y=3),
                world_orientation="MY",
                world_boundary=box(3, 3, 13, 17),
                world_ports=(_pad("pad", "exposed", "h", box(11 - inset, 5, 13 - inset, 7)),),
            ),
            h.Occurrence(
                path=("left", "inner"),
                placement=inner,
                definition_sha256=leaf.definition.sha256,
                world_origin_dbu=LayoutPoint(x=9, y=7),
                world_orientation="MY",
                world_boundary=box(5, 7, 9, 13),
                world_ports=(
                    _pad("p", "internal-a", "h", box(7, 7, 9, 9)),
                    _pad("q", "internal-b", "h", box(5, 11, 7, 13)),
                ),
            ),
            h.Occurrence(
                path=("right",),
                placement=right,
                definition_sha256=macro.definition.sha256,
                world_origin_dbu=LayoutPoint(x=31, y=3),
                world_orientation="R0",
                world_boundary=box(31, 3, 41, 17),
                world_ports=(_pad("pad", "exposed", "h", box(31 + inset, 5, 33 + inset, 7)),),
            ),
            h.Occurrence(
                path=("right", "inner"),
                placement=inner,
                definition_sha256=leaf.definition.sha256,
                world_origin_dbu=LayoutPoint(x=35, y=7),
                world_orientation="R0",
                world_boundary=box(35, 7, 39, 13),
                world_ports=(
                    _pad("p", "internal-a", "h", box(35, 7, 37, 9)),
                    _pad("q", "internal-b", "h", box(37, 11, 39, 13)),
                ),
            ),
        ),
    )
    evidence = reopen_record(revision(root).reference, seen.sha256, 50)
    spec = BlockRegistration(
        plan_sha256=plan.sha256,
        technology=technology,
        channels=registration(),
        nets=(NetClass(net_id="quiet", role="sensitive"), NetClass(net_id="tick", role="control")),
        terminals=(
            _access("left", pad, "quiet", 1 + inset, 3),
            _access("right", pad, "tick", 1 + inset, 3),
            _access(None, a, "quiet", 6 if cover else 18, 8 if cover else 22),
            _access(None, b, "tick", 26, 22),
        ),
    )
    return BlockRoutes(
        plan=plan,
        observed=seen,
        readback=evidence,
        registration=spec,
        trusted_plan_sha256=plan.sha256,
        trusted_readback_sha256=evidence.sha256,
        trusted_registration_sha256=spec.sha256,
    )


def _ports() -> tuple[ch.Port, ...]:
    return (
        ch.Port("top/a", "quiet", "v", ch.Box(17, 21, 19, 23), (18, 22)),
        ch.Port("top/b", "tick", "v", ch.Box(25, 21, 27, 23), (26, 22)),
        ch.Port("child/left/pad", "quiet", "h", ch.Box(11, 5, 13, 7), (12, 6)),
        ch.Port("child/right/pad", "tick", "h", ch.Box(31, 5, 33, 7), (32, 6)),
    )


def _wiring() -> ch.Route:
    def via(net: str, x: int) -> ch.Via:
        landing = ch.Landing(net, ch.Box(x - 2, 4, x + 2, 8))
        return ch.Via(net, (x, 6), ch.Box(x - 1, 5, x + 1, 7), landing, landing)

    return ch.Route(
        (
            ch.Wire("quiet", "h", (12, 6), (18, 6), 2),
            ch.Wire("quiet", "v", (18, 6), (18, 22), 2),
            ch.Wire("tick", "h", (32, 6), (26, 6), 2),
            ch.Wire("tick", "v", (26, 6), (26, 22), 2),
        ),
        (via("quiet", 18), via("tick", 26)),
    )


def test_routes_only_direct_exposed_ports_and_rechecks_independent_geometry() -> None:
    job = _fixture()
    problem = job.problem()
    assert problem.ports == _ports()
    assert problem.nets == (ch.Net("quiet", "sensitive"), ch.Net("tick", "clock"))
    assert problem.outline == ch.Box(0, 0, 44, 28)
    assert all("inner" not in obstacle.name for obstacle in problem.obstacles)
    assert {o.box for o in problem.obstacles if o.layer == "v"} == {
        ch.Box(3, 3, 13, 17),
        ch.Box(31, 3, 41, 17),
    }
    plan = job.plan_channels()
    assert plan.reason == "routed" and plan.route is not None
    assert job.check_reopened(plan.route, observed_ports=_ports()).ok
    report = job.check_reopened(_wiring(), observed_ports=_ports()[::-1])
    assert report.ok and [v.vias for v in report.lengths] == [1, 1]


def _register(job: BlockRoutes, spec: BlockRegistration) -> BlockRoutes:
    return replace(job, registration=spec, trusted_registration_sha256=spec.sha256)


def test_authenticated_reload_uses_canonical_port_order() -> None:
    job = _fixture()
    root = job.observed.root.model_copy(update={"ports": job.observed.root.ports[::-1]})
    reordered = job.observed.model_copy(
        update={"root": root, "occurrences": job.observed.occurrences[::-1]}
    )
    restored = BlockRegistration.model_validate_json(job.registration.model_dump_json())
    assert replace(job, observed=reordered, registration=restored).problem() == job.problem()


def test_touching_the_edge_does_not_reach_a_registered_access_point() -> None:
    job = _fixture()
    route = _wiring()
    head, *others = route.wires
    shortened = replace(route, wires=(replace(head, start=(14, 6)), *others))
    report = job.check_reopened(shortened, observed_ports=_ports())
    assert ch.Finding("registered_access_unreached", ("child/left/pad",)) in report.findings


def test_fixed_geometry_cannot_be_switched_to_an_unregistered_routing_layer() -> None:
    job = _fixture()
    reg = job.registration
    rules = reg.channels
    wrong = replace(rules, layers=(replace(rules.layers[0], name="extra"), rules.layers[1]))
    with pytest.raises(ValueError, match="unbound_channel_layer"):
        _register(job, reg.model_copy(update={"channels": wrong})).problem()
    alternative = reg.technology.model_copy(update={"dbu_per_um": reg.technology.dbu_per_um + 1})
    with pytest.raises(ValueError, match="untrusted_block_registration"):
        _register(job, reg.model_copy(update={"technology": alternative})).problem()


def test_all_authorities_are_required_for_planning_and_reopen() -> None:
    job = _fixture()
    modified = job.registration.model_copy(update={"max_states": 1})
    for tampered in (
        replace(job, trusted_plan_sha256=pin("other-plan")),
        replace(job, trusted_readback_sha256=pin("other-layout")),
        replace(job, registration=modified),
        _register(job, job.registration.model_copy(update={"plan_sha256": pin("other-plan")})),
    ):
        with pytest.raises(ValueError):
            tampered.plan_channels()
        with pytest.raises(ValueError):
            tampered.check_reopened(_wiring(), observed_ports=_ports())
    assert _register(job, modified).plan_channels().reason == "search_limit"


def test_hidden_or_modified_hierarchy_readback_is_rejected_before_routing() -> None:
    job = _fixture()
    first, inner, *other = job.observed.occurrences
    for occurrences in (
        (first, *other),
        (first, inner, inner, *other),
        (first.model_copy(update={"world_ports": ()}), inner, *other),
        (first, inner.model_copy(update={"world_orientation": "R0"}), *other),
    ):
        observed = job.observed.model_copy(update={"occurrences": occurrences})
        proof = job.readback.model_copy(update={"projection_sha256": observed.sha256})
        changed = replace(
            job, observed=observed, readback=proof, trusted_readback_sha256=proof.sha256
        )
        with pytest.raises(ValueError):
            changed.problem()


def test_explicit_access_is_exact_for_top_and_direct_children() -> None:
    job = _fixture()
    spec = job.registration
    left, right, a, b = spec.terminals
    hidden = left.model_copy(update={"instance_id": "inner", "port_id": "p"})
    for terminals in (
        (left, a, b),
        (left, right, a),
        (*spec.terminals, hidden),
        (*spec.terminals, a),
        (left, right, hidden, b),
    ):
        with pytest.raises(ValueError):
            _register(job, spec.model_copy(update={"terminals": terminals})).problem()
    for changes in (
        {"local_net_id": "spare"},
        {"root_net_id": "tick"},
        {"purpose": "drawing"},
        {"layer": "v"},
        {"local_bbox_dbu": box(11, 5, 13, 7)},
        {"local_access_dbu": LayoutPoint(x=12, y=6)},
        {"local_access_dbu": LayoutPoint(x=0, y=3)},
    ):
        terminals = (left.model_copy(update=changes), right, a, b)
        with pytest.raises(ValueError):
            _register(job, spec.model_copy(update={"terminals": terminals})).problem()


def test_only_isolated_edge_ports_are_opened_and_no_top_pin_can_cover_a_block() -> None:
    with pytest.raises(ValueError, match="unsupported_block_access"):
        _fixture(inset=2).problem()
    with pytest.raises(ValueError, match="top_port_on_block"):
        _fixture(cover=True).problem()
    job = _fixture()
    rules = job.registration.channels
    broad = replace(rules.layers[0], obstacle_spacing=4)
    changed = replace(rules, layers=(broad, rules.layers[1]))
    with pytest.raises(ValueError, match="unsupported_block_access"):
        _register(job, job.registration.model_copy(update={"channels": changed})).problem()


def test_net_classification_cannot_be_omitted_duplicated_or_silently_downgraded() -> None:
    job = _fixture()
    spec = job.registration
    quiet, tick = spec.nets
    for nets in ((quiet,), (quiet, quiet), (quiet, tick, NetClass(net_id="spare", role="signal"))):
        with pytest.raises(ValueError, match="invalid_net_classes"):
            _register(job, spec.model_copy(update={"nets": nets})).problem()
    altered = spec.model_copy(update={"nets": (quiet, tick.model_copy(update={"role": "signal"}))})
    with pytest.raises(ValueError, match="untrusted_block_registration"):
        replace(job, registration=altered).plan_channels()
    for spacing in (0, 8):
        altered = spec.model_copy(
            update={"channels": replace(spec.channels, sensitive_clock_spacing=spacing)}
        )
        with pytest.raises(ValueError, match="control_isolation"):
            _register(job, altered).problem()


def test_reopened_route_must_include_exact_and_independent_ports() -> None:
    job = _fixture()
    a, b, left, right = _ports()
    for observed in (
        (a, b, left),
        (a, b, left, right, right),
        (*_ports(), replace(left, name="child/inner/p")),
        (a, b, replace(left, net="tick"), right),
        (a, b, replace(left, access=(12, 8)), right),
        (a, b, left, replace(right, box=ch.Box(29, 5, 31, 7))),
    ):
        assert not job.check_reopened(_wiring(), observed_ports=observed).ok


def test_observed_metal_cannot_cross_hidden_blocks_or_ignore_isolation_or_open_vias() -> None:
    job = _fixture()
    route = _wiring()
    blocked = ch.Wire("quiet", "h", (12, 6), (6, 6), 2)
    near = ch.Wire("quiet", "h", (18, 6), (22, 6), 2)
    for altered, failure in (
        (replace(route, wires=(*route.wires, blocked)), "obstacle_clearance"),
        (replace(route, wires=(*route.wires, near)), "sensitive_clock_spacing"),
        (replace(route, vias=route.vias[:1]), "open_net"),
    ):
        findings = job.check_reopened(altered, observed_ports=_ports()).findings
        assert failure in {finding.code for finding in findings}


def _measured(plan_sha256: str, revision_id: str = "wired") -> BlockRoutingImage:
    # Another enumeration of the hand-measured hierarchy and a separate list
    # of actual segments. The only input from the plan is its journal ID.
    observed = _fixture().observed
    binding = RevisionBinding(
        workspace_id="synthetic-workspace",
        design_id="board",
        revision_id=revision_id,
        parent_revision_id="board-revision",
        parent_revision_sha256=pin("board-layout"),
        source_baseline_sha256=pin("board-baseline"),
    )
    root = observed.root.model_copy(update={"binding": binding})
    assembly = observed.model_copy(update={"root": root})
    wires: list[ch.Wire] = []
    for net, x, low in (("tick", 26, 26), ("quiet", 18, 12)):
        wires.extend(ch.Wire(net, "v", (x, y), (x, y + 2), 2) for y in range(6, 22, 2))
        wires.extend(ch.Wire(net, "h", (u, 6), (u + 2, 6), 2) for u in range(low, low + 6, 2))
    return BlockRoutingImage(
        routing_plan_sha256=plan_sha256,
        assembly=assembly,
        ports=_ports()[::-1],
        route=ch.Route(tuple(wires), _wiring().vias[::-1]),
    )


def _receipt(image: BlockRoutingImage) -> BlockRoutingReadback:
    ref = h.CellRef(binding=image.assembly.root.binding, layout_sha256=pin("wired-layout"))
    return BlockRoutingReadback(
        save_previous_receipt_sha256=pin("reopen-50"),
        routing_image_sha256=image.sha256,
        hierarchy_readback=reopen_record(ref, image.assembly.sha256, 60),
    )


def _compare(
    job: BlockRoutes,
    plan: BlockRoutingPlan,
    image: BlockRoutingImage,
    receipt: BlockRoutingReadback | None = None,
) -> VerifiedBlockRouting:
    # Synthetic independently pinned observations, including adverse ones.
    receipt = receipt or _receipt(image)
    return job.check_approved(
        plan,
        image,
        receipt,
        trusted_routing_plan_sha256=plan.sha256,
        trusted_routing_image_sha256=image.sha256,
        trusted_routing_readback_sha256=receipt.sha256,
    )


def test_approved_reopen_preserves_reversed_segments_and_never_replans(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job = _fixture()
    plan = job.approval_plan(revision_id="wired")
    image = _measured(plan.sha256)
    receipt = _receipt(image)
    assert image.route != plan.route and image.ports != plan.ports

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("planner called during post-route comparison")

    monkeypatch.setattr(ch, "plan_channels", forbidden)
    result = job.check_approved(
        BlockRoutingPlan.model_validate_json(plan.model_dump_json()),
        BlockRoutingImage.model_validate_json(image.model_dump_json()),
        BlockRoutingReadback.model_validate_json(receipt.model_dump_json()),
        trusted_routing_plan_sha256=plan.sha256,
        trusted_routing_image_sha256=image.sha256,
        trusted_routing_readback_sha256=receipt.sha256,
    )
    assert result.revision == receipt.hierarchy_readback.reopened
    assert result.routing_plan_sha256 == plan.sha256
    assert result.routing_image_sha256 == image.sha256
    assert result.routing_readback_sha256 == receipt.sha256


def test_electrically_connected_changes_do_not_match_the_approved_conductors() -> None:
    job = _fixture()
    plan = job.approval_plan(revision_id="wired")
    image = _measured(plan.sha256)
    route = image.route
    first = route.wires[0]
    duplicate = replace(first, start=first.end, end=first.start)
    branch = ch.Wire("quiet", "v", (18, 22), (18, 24), 2)
    tick, quiet = route.vias
    larger = replace(quiet, upper=ch.Landing("quiet", ch.Box(16, 4, 20, 9)))
    for changed in (
        replace(route, wires=(*route.wires, branch)),
        replace(route, wires=(*route.wires, duplicate)),
        replace(route, vias=(tick, larger)),
        _wiring(),  # Joined collinear runs lose segment boundaries.
    ):
        assert job.check_reopened(changed, observed_ports=image.ports).ok
        with pytest.raises(ValueError, match="route_mismatch"):
            _compare(job, plan, image.model_copy(update={"route": changed}))


def test_approved_route_still_requires_every_measured_port_and_descendant() -> None:
    job = _fixture()
    plan = job.approval_plan(revision_id="wired")
    image = _measured(plan.sha256)
    first, *others = image.ports
    for ports in (tuple(others), (*image.ports, first), (replace(first, net="quiet"), *others)):
        with pytest.raises(ValueError, match="invalid_routing_observation"):
            _compare(job, plan, image.model_copy(update={"ports": ports}))
    assembly = image.assembly
    for changed in (
        assembly.model_copy(update={"occurrences": assembly.occurrences[:-1]}),
        assembly.model_copy(update={"technology_sha256": pin("other-tech")}),
    ):
        with pytest.raises(ValueError, match="routed_hierarchy_mismatch"):
            _compare(job, plan, image.model_copy(update={"assembly": changed}))
    damaged = replace(image.route, vias=image.route.vias[:-1])
    with pytest.raises(ValueError, match="invalid_routing_observation"):
        _compare(job, plan, image.model_copy(update={"route": damaged}))


def test_routing_evidence_needs_three_independent_pins_and_the_original_assembly() -> None:
    job = _fixture()
    plan = job.approval_plan(revision_id="wired")
    image = _measured(plan.sha256)
    receipt = _receipt(image)
    for bad in range(3):
        pins = [plan.sha256, image.sha256, receipt.sha256]
        pins[bad] = pin("unrelated")
        with pytest.raises(ValueError, match="untrusted_routing_evidence"):
            job.check_approved(
                plan,
                image,
                receipt,
                trusted_routing_plan_sha256=pins[0],
                trusted_routing_image_sha256=pins[1],
                trusted_routing_readback_sha256=pins[2],
            )
    newer = reopen_record(job.readback.reopened, job.observed.sha256, 70)
    for other in (
        replace(job, readback=newer, trusted_readback_sha256=newer.sha256),
        _register(job, job.registration.model_copy(update={"max_states": 3200})),
    ):
        with pytest.raises(ValueError, match="unbound_routing_plan"):
            _compare(other, plan, image)
    alternate = image.model_copy(update={"routing_plan_sha256": pin("foreign")})
    with pytest.raises(ValueError, match="unbound_routing_plan"):
        _compare(job, plan, alternate)
    wrong_parent = plan.target.model_copy(update={"parent_revision_sha256": pin("old")})
    changed = plan.model_copy(update={"target": wrong_parent})
    with pytest.raises(ValueError, match="unbound_routing_plan"):
        _compare(job, changed, _measured(changed.sha256))


def test_stale_revision_receipts_and_reused_child_evidence_are_rejected() -> None:
    job = _fixture()
    with pytest.raises(ValueError, match="reused_revision"):
        job.approval_plan(revision_id=job.readback.saved.binding.revision_id)
    plan = job.approval_plan(revision_id="wired")
    image = _measured(plan.sha256)
    receipt = _receipt(image)
    with pytest.raises(ValueError, match="unbound_routing_readback"):
        _compare(job, plan, _measured(plan.sha256, "other"))
    for changes in (
        {"save_previous_receipt_sha256": pin("foreign-save")},
        {"routing_image_sha256": pin("different-route")},
    ):
        with pytest.raises(ValueError, match="unbound_routing_readback"):
            _compare(job, plan, image, receipt.model_copy(update=changes))
    readback = receipt.hierarchy_readback
    for changes in (
        {"projection_sha256": pin("different-capture")},
        {"reopen_receipt_sha256": job.readback.reopen_receipt_sha256},
        {"reopen_receipt_sha256": pin("reopen-30")},
        {"save_operation_id": phase(40)},
        {"reopen_operation_id": phase(51)},
    ):
        changed = readback.model_copy(update=changes)
        with pytest.raises(ValueError, match="unbound_routing_readback"):
            _compare(job, plan, image, receipt.model_copy(update={"hierarchy_readback": changed}))
    for layout in (job.readback.saved.layout_sha256, pin("panel-layout")):
        ref = readback.saved.model_copy(update={"layout_sha256": layout})
        replay = readback.model_copy(update={"saved": ref, "reopened": ref})
        with pytest.raises(ValueError, match="unbound_routing_readback"):
            _compare(job, plan, image, receipt.model_copy(update={"hierarchy_readback": replay}))
