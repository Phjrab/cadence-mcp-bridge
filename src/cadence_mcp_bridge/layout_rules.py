"""Offline, operator-authored layout rules. No technology, deck or VM discovery."""

from __future__ import annotations

import hashlib
import json
import stat
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.layout_models import LayerPurpose, LayoutBBox, LayoutTechnology, PositiveDBU
from cadence_mcp_bridge.variable_contracts import BindingName, Digest, LogicalId, VariableModel

PACK_LIMIT = 1_048_576
DecimalText = Annotated[
    str, Field(pattern=r"^(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,18})?$", max_length=31)
]
SourceText = Annotated[
    str, Field(min_length=1, max_length=128, pattern=r"^[^\s\x00-\x1f\x7f][^\x00-\x1f\x7f]*$")
]
Pair = tuple[BindingName, BindingName]


class RuleSource(VariableModel):
    document: SourceText
    revision: SourceText
    page: Annotated[int, Field(ge=1, le=1_000_000)]
    item: SourceText


class ManualRule(VariableModel):
    id: SourceText
    layers: Pair
    source: RuleSource
    drc_confirmed: bool


class LengthRule(ManualRule):
    kind: Literal["min_width", "min_space", "min_enclosure", "min_extension"]
    value_um: DecimalText
    relative_to: Pair | None = None

    @model_validator(mode="after")
    def dimension(self) -> Self:
        if self.kind == "min_width" and self.relative_to is not None:
            raise ValueError("unary_width_required")
        if self.kind in ("min_width", "min_space") and Decimal(self.value_um) == 0:
            raise ValueError("positive_rule_dimension_required")
        return self


class AreaRule(ManualRule):
    kind: Literal["min_area"]
    value_um2: DecimalText

    @model_validator(mode="after")
    def area(self) -> Self:
        if Decimal(self.value_um2) <= 0:
            raise ValueError("positive_rule_area_required")
        return self


class DensityRule(ManualRule):
    kind: Literal["density"]
    fraction: DecimalText

    @model_validator(mode="after")
    def ratio(self) -> Self:
        if not 0 < Decimal(self.fraction) <= 1:
            raise ValueError("density_fraction_required")
        return self


class ObservedVia(VariableModel):
    """A single unmodified default via, in its observed R0 frame."""

    via_id: LogicalId
    definition: BindingName
    lower: LayerPurpose
    upper: LayerPurpose
    bbox_dbu: LayoutBBox


class PCellParameter(VariableModel):
    name: BindingName
    value_type: Literal["int", "float"]


class ObservedPCell(VariableModel):
    master_id: LogicalId
    library: BindingName
    cell: BindingName
    parameters: Annotated[tuple[PCellParameter, ...], Field(min_length=1, max_length=32)]

    @model_validator(mode="after")
    def names(self) -> Self:
        if len({p.name for p in self.parameters}) != len(self.parameters):
            raise ValueError("duplicate_pcell_parameter")
        return self


class RuleObservations(VariableModel):
    dbu_per_um: Annotated[int, Field(gt=0, le=1_000_000_000)]
    manufacturing_grid_um: DecimalText
    layers: Annotated[tuple[LayerPurpose, ...], Field(min_length=1, max_length=256)]
    vias: Annotated[tuple[ObservedVia, ...], Field(max_length=128)]
    pcells: Annotated[tuple[ObservedPCell, ...], Field(max_length=128)]

    @property
    def grid_dbu(self) -> int:
        with localcontext() as ctx:
            ctx.prec = 64
            value = Decimal(self.manufacturing_grid_um) * self.dbu_per_um
            if value != value.to_integral_value() or not 0 < value <= 2_147_483_647:
                raise ValueError("positive_integral_grid_dbu_required")
            return int(value)

    @model_validator(mode="after")
    def closed_inventory(self) -> Self:
        grid = self.grid_dbu
        if (
            len(set(self.layers)) != len(self.layers)
            or len({via.via_id for via in self.vias}) != len(self.vias)
            or len({via.definition for via in self.vias}) != len(self.vias)
            or len({p.master_id for p in self.pcells}) != len(self.pcells)
            or len({(p.library, p.cell) for p in self.pcells}) != len(self.pcells)
        ):
            raise ValueError("duplicate_observed_identity")
        for via in self.vias:
            if (
                via.lower not in self.layers
                or via.upper not in self.layers
                or via.lower.layer == via.upper.layer
                or any(
                    point.x % grid or point.y % grid
                    for point in (via.bbox_dbu.lower_left, via.bbox_dbu.upper_right)
                )
            ):
                raise ValueError("invalid_via_observation")
        return self

    def check_technology(self, tech: LayoutTechnology) -> None:
        if (
            self.dbu_per_um != tech.dbu_per_um
            or self.grid_dbu != tech.manufacturing_grid_dbu
            or not set(tech.allowed_layer_purposes) <= set(self.layers)
        ):
            raise LayoutRejected("layout_rule_pack_technology_mismatch")


class LayoutRuleScope(VariableModel):
    """Pinned both in the provider and in its independent fixed worker registration."""

    pdk_id: LogicalId
    technology_library: BindingName
    technology_sha256: Digest
    rule_pack_sha256: Digest
    dbu_per_um: Annotated[int, Field(gt=0, le=1_000_000_000)]
    manufacturing_grid_dbu: PositiveDBU
    layers: Annotated[tuple[LayerPurpose, ...], Field(min_length=1, max_length=256)]


class LayoutRulePack(VariableModel):
    schema_version: Literal["layout-rule-pack-v1"] = Field(alias="schema")
    provenance: Literal["synthetic_placeholder", "operator_transcribed"]
    pdk_id: LogicalId
    technology_sha256: Digest
    observed: RuleObservations
    rules: Annotated[
        tuple[Annotated[LengthRule | AreaRule | DensityRule, Field(discriminator="kind")], ...],
        Field(min_length=1, max_length=4096),
    ]

    @model_validator(mode="after")
    def closed_rules(self) -> Self:
        pairs = {(p.layer, p.purpose) for p in self.observed.layers}
        widths: set[Pair] = set()
        if len({rule.id for rule in self.rules}) != len(self.rules):
            raise ValueError("duplicate_rule_id")
        for rule in self.rules:
            if rule.layers not in pairs or (
                isinstance(rule, LengthRule)
                and rule.relative_to is not None
                and rule.relative_to not in pairs
            ):
                raise ValueError("unobserved_rule_layer")
            if rule.kind == "min_width":
                if rule.layers in widths:
                    raise ValueError("ambiguous_rule_width")
                widths.add(rule.layers)
            if self.provenance == "synthetic_placeholder" and rule.drc_confirmed:
                raise ValueError("synthetic_confirmation_forbidden")
        return self

    def minimum_width_dbu(self, pair: Pair) -> int:
        for rule in self.rules:
            if rule.kind == "min_width" and rule.layers == pair:
                # Round the threshold up, never round requested geometry.
                with localcontext() as ctx:
                    ctx.prec = 64
                    scaled = Decimal(rule.value_um) * self.observed.dbu_per_um
                    return int(scaled.to_integral_value(rounding="ROUND_CEILING"))
        raise LayoutRejected("layout_rule_pack_min_width_required")

    def scope(self, technology_library: str, file_sha256: str) -> LayoutRuleScope:
        return LayoutRuleScope(
            pdk_id=self.pdk_id,
            technology_library=technology_library,
            technology_sha256=self.technology_sha256,
            rule_pack_sha256=file_sha256,
            dbu_per_um=self.observed.dbu_per_um,
            manufacturing_grid_dbu=self.observed.grid_dbu,
            layers=self.observed.layers,
        )


def _unique_pairs(rows: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(rows)
    if len(rows) != len(result):
        raise ValueError("duplicate_json_field")
    return result


def read_rule_pack(path: Path, expected_sha256: str | None = None) -> tuple[LayoutRulePack, str]:
    """Validate and hash the same bounded bytes. Never echo local paths or rule data."""
    try:
        path = path.absolute()
        if any(p.is_symlink() or p.is_junction() for p in (path, *path.parents)):
            raise ValueError("indirection")
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > PACK_LIMIT:
            raise ValueError("bounded_regular_document_required")
        with path.open("rb") as stream:
            raw = stream.read(PACK_LIMIT + 1)
        if len(raw) > PACK_LIMIT:
            raise ValueError("oversized")
        digest = hashlib.sha256(raw).hexdigest()
        if expected_sha256 is not None and digest != expected_sha256:
            raise LayoutRejected("layout_rule_pack_hash_mismatch")
        json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
        return LayoutRulePack.model_validate_json(raw), digest
    except LayoutRejected:
        raise
    except (OSError, ValueError, RecursionError, OverflowError):
        raise LayoutRejected("layout_rule_pack_invalid_or_unreadable") from None
