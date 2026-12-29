"""Assura export data and related-object lookup. No native dispatch."""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge.layout_models import DBU
from cadence_mcp_bridge.layout_verification import (
    Count,
    LayoutCheckRequest,
    Mismatches,
    RuleId,
)
from cadence_mcp_bridge.variable_contracts import BindingName, LogicalId, VariableModel


class _Region(VariableModel):
    layer: BindingName
    box: tuple[DBU, DBU, DBU, DBU]

    @model_validator(mode="after")
    def ordered(self) -> Self:
        left, bottom, right, top = self.box
        if left > right or bottom > top:
            raise ValueError("assura_reversed_box")
        return self


class Extent(_Region):
    """One occupied rectangle on one layer from the reopened inventory."""

    object_id: LogicalId


class _Violation(_Region):
    rule_id: RuleId


class Marker(_Violation):
    object_ids: Annotated[tuple[LogicalId, ...], Field(max_length=128)]

    @model_validator(mode="after")
    def unique(self) -> Self:
        if len(set(self.object_ids)) != len(self.object_ids):
            raise ValueError("assura_duplicate_object")
        return self


class AssuraExport(VariableModel):
    """Bridge format written only by a reviewed installation-specific exporter."""

    request: LayoutCheckRequest
    layout_top: BindingName
    schematic_top: BindingName | None
    dbu_per_um: int
    complete: bool
    truncated: bool
    waived: Count
    verdict: Literal["CLEAN", "VIOLATIONS", "MATCH", "MISMATCH"]
    counts: tuple[Count, Count, Count, Count]
    markers: Annotated[tuple[_Violation, ...], Field(max_length=4096)]
    mismatched_nets: Mismatches
    mismatched_devices: Mismatches
    mismatched_pins: Mismatches

    @model_validator(mode="after")
    def require_complete(self) -> Self:
        expected = (
            len(self.markers),
            len(self.mismatched_nets),
            len(self.mismatched_devices),
            len(self.mismatched_pins),
        )
        success, failure = (
            ("CLEAN", "VIOLATIONS") if self.request.kind == "drc" else ("MATCH", "MISMATCH")
        )
        if (
            not self.complete
            or self.truncated
            or self.waived
            or self.counts != expected
            or self.verdict != (failure if any(expected) else success)
        ):
            raise ValueError("assura_incomplete_report")
        return self


def _associate(marker: _Violation, extents: tuple[Extent, ...]) -> Marker:
    # Include touching edges for spacing markers drawn in the gap.
    x0, y0, x1, y1 = marker.box
    ids = {
        e.object_id
        for e in extents
        if e.layer == marker.layer
        and e.box[0] <= x1
        and e.box[1] <= y1
        and e.box[2] >= x0
        and e.box[3] >= y0
    }
    return Marker(
        rule_id=marker.rule_id, layer=marker.layer, box=marker.box, object_ids=tuple(sorted(ids))
    )
