"""Pure V2 placement and routing preflight. No signoff or authority is inferred."""

from __future__ import annotations

from cadence_mcp_bridge.layout_engine import (
    LayoutRejected,
    object_changes,
    snapshot_objects,
    um_to_dbu,
    union_bbox,
)
from cadence_mcp_bridge.layout_models import (
    ZERO_DIGEST,
    LayoutBBox,
    LayoutDiff,
    LayoutObject,
    LayoutPoint,
    LayoutPreview,
    LayoutShape,
    LayoutTechnology,
)
from cadence_mcp_bridge.layout_rules import LayoutRulePack
from cadence_mcp_bridge.layout_transforms import transform_bbox
from cadence_mcp_bridge.layout_v2_models import (
    AddPathEdit,
    AddViaEdit,
    Geometry,
    GeometryCatalog,
    GeometryCommand,
    GeometryEdit,
    LayoutApplyRequestV2,
    LayoutPlanRequestV2,
    LayoutPlanV2,
    LayoutSnapshotV2,
    LayoutVia,
    PathCommand,
    PlaceCommand,
    PlacedInstance,
    ViaCommand,
)


def _objects(snapshot: LayoutSnapshotV2) -> dict[str, LayoutObject | LayoutVia]:
    return {
        **snapshot_objects(snapshot),
        **{p.object_id: p for p in snapshot.geometry.placements},
        **{v.object_id: v for v in snapshot.geometry.vias},
    }


def compute_diff_v2(
    before: LayoutSnapshotV2,
    after: LayoutSnapshotV2,
    *,
    expected: LayoutSnapshotV2 | None = None,
) -> LayoutDiff:
    before = LayoutSnapshotV2.model_validate_json(before.model_dump_json())
    after = LayoutSnapshotV2.model_validate_json(after.model_dump_json())
    if (
        before.binding.workspace_id != after.binding.workspace_id
        or before.binding.design_id != after.binding.design_id
        or before.source_baseline_sha256 != after.source_baseline_sha256
        or before.geometry.catalog_sha256 != after.geometry.catalog_sha256
        or before.geometry.rule_pack_sha256 != after.geometry.rule_pack_sha256
    ):
        raise LayoutRejected("layout_diff_scope_mismatch")
    new = _objects(after)
    unexpected: tuple[str, ...] = ()
    matches = None
    if expected is not None:
        expected = LayoutSnapshotV2.model_validate_json(expected.model_dump_json())
        unexpected = tuple(row.object_id for row in object_changes(_objects(expected), new))
        matches = after.semantic_sha256 == expected.semantic_sha256 and not unexpected
    metadata = tuple(
        key for key in ("owned", "read_only") if getattr(before, key) != getattr(after, key)
    )
    if before.technology.semantic_sha256 != after.technology.semantic_sha256:
        metadata += ("technology",)
    return LayoutDiff(
        before_sha256=before.semantic_sha256,
        after_sha256=after.semantic_sha256,
        changes=object_changes(_objects(before), new),
        unexpected_object_ids=unexpected,
        metadata_changes=metadata,
        matches_plan=matches,
    )


def _point(pair: tuple[str, str], tech: LayoutTechnology) -> LayoutPoint:
    return LayoutPoint(x=um_to_dbu(pair[0], tech), y=um_to_dbu(pair[1], tech))


def path_bbox(points: tuple[LayoutPoint, ...], width: int, grid: int) -> LayoutBBox:
    """Manhattan centreline with flush ends. Do not invent fractional DBU edges."""
    if width <= 0 or width % (2 * grid):
        raise LayoutRejected("layout_path_half_width_off_grid")
    half = width // 2
    spans = []
    previous_horizontal = None
    for a, b in zip(points[:-1], points[1:], strict=True):
        horizontal = a.y == b.y
        if horizontal == (a.x == b.x) or previous_horizontal == horizontal:
            raise LayoutRejected("layout_path_manhattan_turn_required")
        previous_horizontal = horizontal
        dx, dy = (0, half) if horizontal else (half, 0)
        spans.append(
            LayoutBBox(
                lower_left=LayoutPoint(x=min(a.x, b.x) - dx, y=min(a.y, b.y) - dy),
                upper_right=LayoutPoint(x=max(a.x, b.x) + dx, y=max(a.y, b.y) + dy),
            )
        )
    result = union_bbox(spans)
    if result is None:
        raise LayoutRejected("layout_path_points_required")
    return result


def _normalize(
    edit: GeometryEdit,
    tech: LayoutTechnology,
    pack: LayoutRulePack,
    catalog: GeometryCatalog,
) -> GeometryCommand:
    allowed = {(p.layer, p.purpose) for p in tech.allowed_layer_purposes}
    if isinstance(edit, AddPathEdit):
        pair = edit.layer, edit.purpose
        if pair not in allowed:
            raise LayoutRejected("unregistered_layer_purpose")
        minimum = pack.minimum_width_dbu(pair)
        if not any((w.layer, w.purpose) == pair for w in catalog.widths):
            raise LayoutRejected("layout_path_width_not_registered")
        width = um_to_dbu(edit.width_um, tech)
        if width < minimum:
            raise LayoutRejected("layout_path_below_min_width")
        points = tuple(_point(p, tech) for p in edit.points_um)
        return PathCommand(
            shape=LayoutShape(
                kind="path",
                object_id=edit.object_id,
                layer=edit.layer,
                purpose=edit.purpose,
                points_dbu=points,
                width_dbu=width,
                bbox_dbu=path_bbox(points, width, tech.manufacturing_grid_dbu),
            )
        )
    origin = _point(edit.origin_um, tech)
    if isinstance(edit, AddViaEdit):
        via = next((v for v in catalog.vias if v.via_id == edit.via_id), None)
        if via is None:
            raise LayoutRejected("layout_via_definition_required")
        if any((p.layer, p.purpose) not in allowed for p in (via.lower, via.upper)):
            raise LayoutRejected("layout_via_layer_policy_mismatch")
        return ViaCommand(
            via=LayoutVia(
                object_id=edit.object_id,
                via_id=via.via_id,
                origin_dbu=origin,
                bbox_dbu=transform_bbox(via.bbox_dbu, "R0", translation=origin),
            )
        )
    row = next(
        (p for p in catalog.placements if p.schematic_instance_id == edit.schematic_instance_id),
        None,
    )
    if row is None or row.master.master_id != edit.master_id:
        raise LayoutRejected("layout_registered_schematic_master_required")
    if row.effective_cdf != edit.parameters:
        raise LayoutRejected("layout_schematic_cdf_mismatch")
    if edit.orientation not in tech.supported_orientations:
        raise LayoutRejected("unsupported_orientation")
    return PlaceCommand(
        instance=PlacedInstance(
            object_id=edit.object_id,
            master_id=edit.master_id,
            parameters=row.effective_cdf,
            schematic_instance_id=row.schematic_instance_id,
            origin_dbu=origin,
            orientation=edit.orientation,
            pcell_submaster=True,
            bbox_dbu=transform_bbox(row.bbox_dbu, edit.orientation, translation=origin),
        )
    )


def check_inventory(snapshot: LayoutSnapshotV2, catalog: GeometryCatalog) -> None:
    """Require evidence for each existing extended object, including inherited geometry."""
    tech, geometry = snapshot.technology, snapshot.geometry
    if (
        catalog.sha256 != geometry.catalog_sha256
        or catalog.rule_pack_sha256 != geometry.rule_pack_sha256
        or snapshot.binding.design_id != catalog.design_id
        or snapshot.binding.workspace_id != catalog.workspace_id
        or snapshot.source_baseline_sha256 != catalog.source_baseline_sha256
    ):
        raise LayoutRejected("layout_geometry_registration_mismatch")
    devices = {d.schematic_instance_id: d for d in catalog.placements}
    for instance in geometry.placements:
        row = devices.get(instance.schematic_instance_id)
        if (
            row is None
            or row.master.master_id != instance.master_id
            or row.effective_cdf != instance.parameters
            or instance.bbox_dbu
            != transform_bbox(
                row.bbox_dbu,
                instance.orientation,
                translation=instance.origin_dbu,
            )
        ):
            raise LayoutRejected("layout_pcell_readback_mismatch")
    vias = {v.via_id: v for v in catalog.vias}
    for item in geometry.vias:
        via = vias.get(item.via_id)
        if (
            via is None
            or not {via.lower, via.upper} <= set(tech.allowed_layer_purposes)
            or item.bbox_dbu != transform_bbox(via.bbox_dbu, "R0", translation=item.origin_dbu)
        ):
            raise LayoutRejected("layout_via_readback_mismatch")
    for shape in snapshot.shapes:
        if shape.kind == "path" and (
            not shape.width_dbu
            or len(shape.points_dbu) > 64
            or shape.bbox_dbu
            != path_bbox(shape.points_dbu, shape.width_dbu, tech.manufacturing_grid_dbu)
        ):
            raise LayoutRejected("layout_path_readback_mismatch")


def forecast_v2(
    snapshot: LayoutSnapshotV2,
    request: LayoutPlanRequestV2,
    pack: LayoutRulePack,
    catalog: GeometryCatalog,
) -> tuple[LayoutPlanV2, LayoutSnapshotV2]:
    snapshot = LayoutSnapshotV2.model_validate_json(snapshot.model_dump_json())
    request = LayoutPlanRequestV2.model_validate_json(request.model_dump_json())
    if snapshot.binding != request.binding:
        raise LayoutRejected("stale_revision_binding")
    if snapshot.semantic_sha256 != request.expected_baseline_sha256:
        raise LayoutRejected("stale_layout_baseline")
    if not snapshot.owned or snapshot.read_only or snapshot.binding.parent_revision_id is None:
        raise LayoutRejected("owned_working_revision_required")
    pack.observed.check_technology(snapshot.technology)
    catalog.check(pack, snapshot.geometry.rule_pack_sha256, request.binding)
    check_inventory(snapshot, catalog)
    identifiers = tuple(e.object_id for e in request.edits)
    if len(set(identifiers)) != len(identifiers) or set(identifiers) & _objects(snapshot).keys():
        raise LayoutRejected("duplicate_layout_object_id")
    commands = tuple(_normalize(e, snapshot.technology, pack, catalog) for e in request.edits)
    placements = snapshot.geometry.placements + tuple(
        c.instance for c in commands if isinstance(c, PlaceCommand)
    )
    if len({p.schematic_instance_id for p in placements}) != len(placements):
        raise LayoutRejected("layout_schematic_instance_already_placed")
    geometry = Geometry(
        catalog_sha256=catalog.sha256,
        rule_pack_sha256=catalog.rule_pack_sha256,
        placements=placements,
        vias=snapshot.geometry.vias + tuple(c.via for c in commands if isinstance(c, ViaCommand)),
    )
    predicted = LayoutSnapshotV2.model_validate(
        {
            **snapshot.model_dump(),
            "geometry": geometry,
            "shapes": snapshot.shapes
            + tuple(c.shape for c in commands if isinstance(c, PathCommand)),
            "semantic_sha256": ZERO_DIGEST,
            "provenance": "plan_prediction",
        }
    )
    return LayoutPlanV2(
        request=request,
        baseline_sha256=snapshot.semantic_sha256,
        catalog_sha256=catalog.sha256,
        rule_pack_sha256=catalog.rule_pack_sha256,
        expected_semantic_sha256=predicted.semantic_sha256,
        normalized_edits=commands,
        preview=LayoutPreview(
            target_object_ids=identifiers,
            created=len(commands),
            moved=0,
            expected_bbox_dbu=union_bbox(o.bbox_dbu for o in _objects(predicted).values()),
            predicted_diff=compute_diff_v2(snapshot, predicted, expected=predicted),
        ),
    ), predicted


def validate_plan_v2(
    before: LayoutSnapshotV2,
    request: LayoutApplyRequestV2,
    pack: LayoutRulePack,
    catalog: GeometryCatalog,
) -> LayoutSnapshotV2:
    request = LayoutApplyRequestV2.model_validate_json(request.model_dump_json())
    plan, expected = forecast_v2(before, request.plan.request, pack, catalog)
    if request.plan != plan or request.expected_plan_sha256 != plan.plan_sha256:
        raise LayoutRejected("layout_plan_reconstruction_mismatch")
    return expected
