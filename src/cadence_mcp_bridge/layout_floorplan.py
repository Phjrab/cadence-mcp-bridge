"""Review-only floorplan intent. A valid document has no approval or write authority."""

from __future__ import annotations

from itertools import combinations
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, ValidationError, model_validator

from cadence_mcp_bridge.layout_documents import bounded_bytes, strict_document
from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.layout_models import (
    ZERO_DIGEST,
    LayerPurpose,
    LayoutBBox,
    LayoutPoint,
    Orientation,
    PositiveDBU,
)
from cadence_mcp_bridge.layout_rules import LayoutRulePack, read_rule_pack
from cadence_mcp_bridge.schematic_plan import RevisionBinding
from cadence_mcp_bridge.variable_contracts import (
    BindingName,
    Digest,
    LogicalId,
    VariableModel,
    canonical_digest,
)

Direction = Literal["horizontal", "vertical"]
Edge = Literal["left", "right", "bottom", "top"]
FLOORPLAN_LIMIT = 524288


def _contains(box: LayoutBBox, point: LayoutPoint) -> bool:
    return (
        box.lower_left.x <= point.x <= box.upper_right.x
        and box.lower_left.y <= point.y <= box.upper_right.y
    )


def _separate(a: LayoutBBox, b: LayoutBBox, *, allow_touch: bool) -> bool:
    dx = max(a.lower_left.x, b.lower_left.x) - min(a.upper_right.x, b.upper_right.x)
    dy = max(a.lower_left.y, b.lower_left.y) - min(a.upper_right.y, b.upper_right.y)
    return max(dx, dy) >= 0 if allow_touch else max(dx, dy) > 0


class FloorplanBlock(VariableModel):
    block_id: LogicalId
    instances: Annotated[tuple[LogicalId, ...], Field(min_length=1, max_length=256)]
    bbox_dbu: LayoutBBox
    orientation: Orientation


class FloorplanRail(VariableModel):
    rail_id: LogicalId
    role: Literal["supply", "ground"]
    direction: Direction
    metal: LayerPurpose
    bbox_dbu: LayoutBBox

    @property
    def width_dbu(self) -> int:
        lo, hi = self.bbox_dbu.lower_left, self.bbox_dbu.upper_right
        return min(hi.x - lo.x, hi.y - lo.y)

    @model_validator(mode="after")
    def aligned(self) -> Self:
        lo, hi = self.bbox_dbu.lower_left, self.bbox_dbu.upper_right
        width, height = hi.x - lo.x, hi.y - lo.y
        if width == height or (self.direction == "horizontal") != (width > height):
            raise ValueError("floorplan_rail_direction")
        return self


class FloorplanPin(VariableModel):
    name: BindingName
    block_id: LogicalId | None = None
    edge: Edge
    point_dbu: LayoutPoint
    metal: LayerPurpose


class MatchingGroup(VariableModel):
    group_id: LogicalId
    members: Annotated[tuple[LogicalId, ...], Field(min_length=2, max_length=128)]
    strategy: Literal["common_centroid", "interdigitated", "mirror", "paired"]


class LayoutFloorplan(VariableModel):
    schema_version: Literal["layout-floorplan-v1"] = Field(alias="schema")
    source: RevisionBinding
    source_layout_sha256: Digest
    schematic_sha256: Digest
    pdk_id: LogicalId
    technology_sha256: Digest
    rule_pack_sha256: Digest
    dbu_per_um: Annotated[int, Field(gt=0, le=1_000_000_000)]
    manufacturing_grid_dbu: PositiveDBU
    outline_dbu: LayoutBBox
    metal_layers: Annotated[tuple[LayerPurpose, ...], Field(min_length=1, max_length=64)]
    blocks: Annotated[tuple[FloorplanBlock, ...], Field(min_length=1, max_length=128)]
    rails: Annotated[tuple[FloorplanRail, ...], Field(min_length=2, max_length=64)]
    pins: Annotated[tuple[FloorplanPin, ...], Field(min_length=1, max_length=512)]
    matching_groups: Annotated[tuple[MatchingGroup, ...], Field(max_length=128)]

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if ZERO_DIGEST in (
            self.source_layout_sha256,
            self.schematic_sha256,
            self.source.source_baseline_sha256,
            self.technology_sha256,
            self.rule_pack_sha256,
            self.source.parent_revision_sha256,
        ):
            raise ValueError("floorplan_pin_required")
        metal = set(self.metal_layers)
        blocks = {block.block_id: block.bbox_dbu for block in self.blocks}
        instances = [instance for block in self.blocks for instance in block.instances]
        if (
            len(metal) != len(self.metal_layers)
            or len(blocks) != len(self.blocks)
            or len(set(instances)) != len(instances)
            or len({pin.name for pin in self.pins}) != len(self.pins)
            or len({(pin.point_dbu, pin.metal) for pin in self.pins}) != len(self.pins)
            or len({rail.rail_id for rail in self.rails}) != len(self.rails)
            or len({group.group_id for group in self.matching_groups}) != len(self.matching_groups)
        ):
            raise ValueError("floorplan_duplicate_identity")
        if {rail.role for rail in self.rails} != {"supply", "ground"}:
            raise ValueError("floorplan_supply_and_ground_required")
        if any(pin.metal not in metal for pin in self.pins) or any(
            rail.metal not in metal for rail in self.rails
        ):
            raise ValueError("floorplan_undeclared_metal")
        grid = self.manufacturing_grid_dbu
        for area in (self.outline_dbu, *blocks.values(), *(rail.bbox_dbu for rail in self.rails)):
            for point in (area.lower_left, area.upper_right):
                if point.x % grid or point.y % grid or not _contains(self.outline_dbu, point):
                    raise ValueError("floorplan_outside_or_off_grid")
        if any(not _separate(a, b, allow_touch=True) for a, b in combinations(blocks.values(), 2)):
            raise ValueError("floorplan_block_overlap")
        if any(
            a.metal.layer == b.metal.layer
            and a.role != b.role
            and not _separate(a.bbox_dbu, b.bbox_dbu, allow_touch=False)
            for a, b in combinations(self.rails, 2)
        ):
            raise ValueError("floorplan_rail_contact")
        for pin in self.pins:
            box = self.outline_dbu if pin.block_id is None else blocks.get(pin.block_id)
            p = pin.point_dbu
            if box is None or not _contains(box, p) or p.x % grid or p.y % grid:
                raise ValueError("floorplan_pin_position")
            if not {
                "left": p.x == box.lower_left.x,
                "right": p.x == box.upper_right.x,
                "bottom": p.y == box.lower_left.y,
                "top": p.y == box.upper_right.y,
            }[pin.edge]:
                raise ValueError("floorplan_pin_edge")
        known = set(instances)
        for group in self.matching_groups:
            if len(set(group.members)) != len(group.members) or not set(group.members) <= known:
                raise ValueError("floorplan_matching_members")
        return self

    def check_pack(self, pack: LayoutRulePack, file_sha256: str) -> None:
        if self.rule_pack_sha256 != file_sha256:
            raise LayoutRejected("layout_rule_pack_hash_mismatch")
        if (
            self.pdk_id != pack.pdk_id
            or self.technology_sha256 != pack.technology_sha256
            or self.dbu_per_um != pack.observed.dbu_per_um
            or self.manufacturing_grid_dbu != pack.observed.grid_dbu
            or not set(self.metal_layers) <= set(pack.observed.layers)
        ):
            raise LayoutRejected("floorplan_technology_mismatch")
        for rail in self.rails:
            if rail.width_dbu < pack.minimum_width_dbu((rail.metal.layer, rail.metal.purpose)):
                raise LayoutRejected("floorplan_rail_below_minimum_width")


def read_floorplan(path: Path, pack_file: Path) -> tuple[LayoutFloorplan, LayoutRulePack]:
    try:
        plan = strict_document(LayoutFloorplan, bounded_bytes(path, FLOORPLAN_LIMIT))
    except ValidationError as error:
        # Only constant validator codes are public, never instance names or raw values.
        message = error.errors(include_input=False, include_url=False)[0]["msg"].removeprefix(
            "Value error, "
        )
        reason = (
            message
            if message.startswith("floorplan_") and message.isidentifier()
            else "floorplan_invalid_document"
        )
        raise LayoutRejected(reason) from None
    except (OSError, ValueError, RecursionError, OverflowError):
        raise LayoutRejected("floorplan_invalid_document") from None
    pack, digest = read_rule_pack(pack_file, plan.rule_pack_sha256)
    plan.check_pack(pack, digest)
    return plan, pack


def review_summary(plan: LayoutFloorplan, pack: LayoutRulePack) -> dict[str, object]:
    return {
        "status": "READY_FOR_REVIEW",
        "schema": plan.schema_version,
        "revision_id": plan.source.revision_id,
        "floorplan_sha256": canonical_digest(plan),
        "rule_pack_sha256": plan.rule_pack_sha256,
        "pack_provenance": pack.provenance,
        "blocks": len(plan.blocks),
        "rails": len(plan.rails),
        "pins": len(plan.pins),
        "matching_groups": len(plan.matching_groups),
        "approval_required_before_fork": True,
        "execution_authorized": False,
        "drc": "NOT_RUN",
        "lvs": "NOT_RUN",
    }


def review_markdown(plan: LayoutFloorplan, pack: LayoutRulePack) -> str:
    """Produce a bounded table for human review from the verified document only."""

    def point(p: LayoutPoint) -> str:
        return f"({p.x}, {p.y})"

    def corners(b: LayoutBBox) -> str:
        return f"{point(b.lower_left)} to {point(b.upper_right)}"

    def metal(layer: LayerPurpose) -> str:
        return f"{layer.layer}/{layer.purpose}"

    rows = [
        f"# Floorplan for {plan.source.design_id} at {plan.source.revision_id}",
        "",
        f"- Review digest `{canonical_digest(plan)}`",
        f"- Rule pack `{plan.rule_pack_sha256}` ({pack.provenance})",
        f"- Outline {corners(plan.outline_dbu)} at {plan.dbu_per_um} DBU/um, "
        f"grid {plan.manufacturing_grid_dbu} DBU",
        "- Metals " + ", ".join(metal(layer) for layer in plan.metal_layers),
        "",
        "| Item | Identity | Position in DBU or members | Detail |",
        "| --- | --- | --- | --- |",
    ]
    for block in plan.blocks:
        rows.append(
            f"| Block | {block.block_id} | {corners(block.bbox_dbu)} | "
            f"{block.orientation}, {', '.join(block.instances)} |"
        )
    for rail in plan.rails:
        rows.append(
            f"| {rail.role.title()} rail | {rail.rail_id} | {corners(rail.bbox_dbu)} | "
            f"{rail.direction}, {metal(rail.metal)} |"
        )
    for pin in plan.pins:
        rows.append(
            f"| Pin | {pin.name} | {point(pin.point_dbu)} | "
            f"{pin.block_id or 'outline'} {pin.edge}, {metal(pin.metal)} |"
        )
    for group in plan.matching_groups:
        rows.append(f"| Match | {group.group_id} | {', '.join(group.members)} | {group.strategy} |")
    if not plan.matching_groups:
        rows.append("| Match | None | None | None requested |")
    rows.extend(["", "Review only. Obtain user approval before fork. DRC and LVS have not run."])
    return "\n".join(rows)
