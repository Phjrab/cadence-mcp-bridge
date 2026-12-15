"""Additive layout geometry contracts. The six original SDK schemas stay fixed."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator

from cadence_mcp_bridge.layout_engine import LayoutRejected, snapshot_objects
from cadence_mcp_bridge.layout_models import (
    ZERO_DIGEST,
    LayerPurpose,
    LayoutBBox,
    LayoutInstance,
    LayoutPoint,
    LayoutPreview,
    LayoutResult,
    LayoutShape,
    LayoutSnapshot,
    Orientation,
    PositiveDBU,
)
from cadence_mcp_bridge.layout_rules import LayoutRulePack, ObservedPCell, ObservedVia
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.schematic_plan import RevisionBinding
from cadence_mcp_bridge.variable_contracts import (
    BindingName,
    Digest,
    LogicalId,
    NumberText,
    VariableModel,
    canonical_digest,
    number_text,
)


class ParameterValue(VariableModel):
    """Exact SI numeric text, before any layout callback. No expressions or unit suffixes."""

    name: BindingName
    value_type: Literal["int", "float"]
    value: NumberText

    @field_validator("value", mode="before")
    @classmethod
    def decimal(cls, value: str) -> str:
        return number_text(value)

    @model_validator(mode="after")
    def bounded(self) -> Self:
        value = Decimal(self.value)
        if self.value_type == "int":
            if value != value.to_integral_value() or abs(value) > 2_147_483_647:
                raise ValueError("layout_pcell_integer_required")
        elif len(value.as_tuple().digits) > 15:
            raise ValueError("layout_pcell_float_precision")
        return self


Parameters = Annotated[tuple[ParameterValue, ...], Field(min_length=1, max_length=32)]


def ordered_parameters(values: Parameters) -> Parameters:
    if len({p.name for p in values}) != len(values):
        raise ValueError("layout_duplicate_pcell_parameter")
    return tuple(sorted(values, key=lambda p: p.name))


class SchematicCDF(VariableModel):
    """One observed footprint for exactly this protected schematic instance and CDF."""

    schematic_instance_id: LogicalId
    schematic_name: BindingName
    master: ObservedPCell
    effective_cdf: Parameters
    bbox_dbu: LayoutBBox

    @model_validator(mode="after")
    def complete(self) -> Self:
        object.__setattr__(self, "effective_cdf", ordered_parameters(self.effective_cdf))
        if {(p.name, p.value_type) for p in self.effective_cdf} != {
            (p.name, p.value_type) for p in self.master.parameters
        }:
            raise ValueError("layout_incomplete_cdf")
        return self


class RouteWidth(LayerPurpose):
    minimum_dbu: PositiveDBU


class GeometryCatalog(VariableModel):
    """Operator-only projection, sealed into the fixed registration, never a caller option."""

    schema_version: Literal[2] = 2
    workspace_id: LogicalId
    design_id: LogicalId
    source_baseline_sha256: Digest
    rule_pack_sha256: Digest
    schematic_library: BindingName
    schematic_cell: BindingName
    schematic_tree_sha256: Digest
    placements: Annotated[tuple[SchematicCDF, ...], Field(max_length=128)]
    vias: Annotated[tuple[ObservedVia, ...], Field(max_length=128)]
    widths: Annotated[tuple[RouteWidth, ...], Field(max_length=256)]

    @model_validator(mode="after")
    def unique(self) -> Self:
        if (
            len({p.schematic_instance_id for p in self.placements}) != len(self.placements)
            or len({p.schematic_name for p in self.placements}) != len(self.placements)
            or len({p.via_id for p in self.vias}) != len(self.vias)
            or len({p.definition for p in self.vias}) != len(self.vias)
            or len({(p.layer, p.purpose) for p in self.widths}) != len(self.widths)
        ):
            raise ValueError("layout_ambiguous_geometry_registration")
        return self

    def check(self, pack: LayoutRulePack, digest: str, binding: RevisionBinding) -> None:
        if (
            self.rule_pack_sha256 != digest
            or self.workspace_id != binding.workspace_id
            or self.design_id != binding.design_id
            or self.source_baseline_sha256 != binding.source_baseline_sha256
        ):
            raise LayoutRejected("layout_geometry_registration_mismatch")
        if any(row.master not in pack.observed.pcells for row in self.placements):
            raise LayoutRejected("layout_pcell_not_observed")
        if any(v not in pack.observed.vias for v in self.vias):
            raise LayoutRejected("layout_via_not_observed")
        if any(w.minimum_dbu != pack.minimum_width_dbu((w.layer, w.purpose)) for w in self.widths):
            raise LayoutRejected("layout_min_width_registration_mismatch")

    @property
    def sha256(self) -> str:
        return canonical_digest(self)


class PlaceInstanceEdit(VariableModel):
    kind: Literal["place_instance"]
    object_id: LogicalId
    schematic_instance_id: LogicalId
    master_id: LogicalId
    parameters: Parameters
    origin_um: tuple[NumberText, NumberText]
    orientation: Orientation = "R0"

    @model_validator(mode="after")
    def normalized(self) -> Self:
        object.__setattr__(self, "parameters", ordered_parameters(self.parameters))
        object.__setattr__(self, "origin_um", tuple(number_text(n) for n in self.origin_um))
        return self


class AddPathEdit(VariableModel):
    kind: Literal["add_path"]
    object_id: LogicalId
    layer: BindingName
    purpose: BindingName
    width_um: NumberText
    points_um: Annotated[
        tuple[tuple[NumberText, NumberText], ...], Field(min_length=2, max_length=64)
    ]

    @model_validator(mode="after")
    def normalized(self) -> Self:
        object.__setattr__(self, "width_um", number_text(self.width_um))
        object.__setattr__(
            self, "points_um", tuple((number_text(x), number_text(y)) for x, y in self.points_um)
        )
        return self


class AddViaEdit(VariableModel):
    kind: Literal["add_via"]
    object_id: LogicalId
    via_id: LogicalId
    origin_um: tuple[NumberText, NumberText]

    @field_validator("origin_um")
    @classmethod
    def decimal(cls, pair: tuple[str, str]) -> tuple[str, str]:
        return number_text(pair[0]), number_text(pair[1])


class PlacedInstance(LayoutInstance):
    schematic_instance_id: LogicalId
    parameters: Parameters

    @model_validator(mode="after")
    def controlled_master(self) -> Self:
        if not self.pcell_submaster:
            raise ValueError("layout_pcell_required")
        object.__setattr__(self, "parameters", ordered_parameters(self.parameters))
        return self


class LayoutVia(VariableModel):
    object_id: LogicalId
    via_id: LogicalId
    origin_dbu: LayoutPoint
    bbox_dbu: LayoutBBox


class Geometry(VariableModel):
    """Separate V2 objects. Paths use the original shape model."""

    schema_version: Literal[2] = 2
    catalog_sha256: Digest
    rule_pack_sha256: Digest
    placements: Annotated[tuple[PlacedInstance, ...], Field(max_length=128)] = ()
    vias: Annotated[tuple[LayoutVia, ...], Field(max_length=1024)] = ()

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if len({p.schematic_instance_id for p in self.placements}) != len(self.placements):
            raise ValueError("layout_schematic_instance_already_placed")
        for key in ("placements", "vias"):
            object.__setattr__(
                self, key, tuple(sorted(getattr(self, key), key=lambda p: p.object_id))
            )
        return self


class LayoutSnapshotV2(LayoutSnapshot):
    """The existing envelope plus a required, independently versioned geometry inventory."""

    geometry: Geometry

    @model_validator(mode="after")
    def complete_geometry(self) -> Self:
        if self.instance_terminals is not None or any(i.pcell_submaster for i in self.instances):
            raise ValueError("layout_unregistered_geometry")
        ids = set(snapshot_objects(self))
        grid = self.technology.manufacturing_grid_dbu
        objects: tuple[PlacedInstance | LayoutVia, ...] = (
            *self.geometry.placements,
            *self.geometry.vias,
        )
        for item in objects:
            if item.object_id in ids:
                raise ValueError("duplicate_layout_object_id")
            ids.add(item.object_id)
            if isinstance(item, PlacedInstance) and (
                item.orientation not in self.technology.supported_orientations
            ):
                raise ValueError("unsupported_orientation")
            if any(
                p.x % grid or p.y % grid
                for p in (item.bbox_dbu.lower_left, item.bbox_dbu.upper_right, item.origin_dbu)
            ):
                raise ValueError("layout_coordinate_off_grid")
        return self


class PlaceCommand(VariableModel):
    kind: Literal["place_instance"] = "place_instance"
    instance: PlacedInstance


class PathCommand(VariableModel):
    kind: Literal["add_path"] = "add_path"
    shape: LayoutShape

    @model_validator(mode="after")
    def path(self) -> Self:
        if self.shape.kind != "path":
            raise ValueError("layout_path_required")
        return self


class ViaCommand(VariableModel):
    kind: Literal["add_via"] = "add_via"
    via: LayoutVia


GeometryEdit = Annotated[PlaceInstanceEdit | AddPathEdit | AddViaEdit, Field(discriminator="kind")]
GeometryCommand = Annotated[PlaceCommand | PathCommand | ViaCommand, Field(discriminator="kind")]


class LayoutPlanRequestV2(VariableModel):
    binding: RevisionBinding
    operation_id: OperationId
    expected_baseline_sha256: Digest
    edits: Annotated[tuple[GeometryEdit, ...], Field(min_length=1, max_length=64)]


class LayoutPlanV2(VariableModel):
    schema_version: Literal[2] = 2
    request: LayoutPlanRequestV2
    baseline_sha256: Digest
    catalog_sha256: Digest
    rule_pack_sha256: Digest
    normalized_edits: Annotated[tuple[GeometryCommand, ...], Field(min_length=1, max_length=64)]
    expected_semantic_sha256: Digest
    preview: LayoutPreview
    plan_sha256: Digest = ZERO_DIGEST

    @model_validator(mode="after")
    def sealed(self) -> Self:
        digest = canonical_digest(self.model_copy(update={"plan_sha256": ZERO_DIGEST}))
        if self.plan_sha256 not in (ZERO_DIGEST, digest):
            raise ValueError("layout_plan_digest_mismatch")
        object.__setattr__(self, "plan_sha256", digest)
        return self


class LayoutApplyRequestV2(VariableModel):
    plan: LayoutPlanV2
    expected_plan_sha256: Digest


class LayoutResultV2(LayoutResult):
    schema_version: Literal[2] = 2
    snapshot: LayoutSnapshotV2 | None = None
