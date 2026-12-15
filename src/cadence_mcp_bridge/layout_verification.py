"""Bound, engine-neutral layout verification data and an unimplemented execution protocol.

Parsing is not an execution receipt. No capability observation, authority, or
rule confirmation is produced by these models.
"""

from __future__ import annotations

from typing import Annotated, Literal, Protocol, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge.layout_models import ZERO_DIGEST, LayoutPoint
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.physical_capabilities import Version
from cadence_mcp_bridge.schematic_plan import RevisionBinding
from cadence_mcp_bridge.variable_contracts import (
    BindingName,
    Digest,
    LogicalId,
    VariableModel,
    canonical_digest,
)

Engine = Literal["assura", "pvs", "calibre"]
CheckKind = Literal["drc", "lvs"]
RuleId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$")]
ReportName = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_$!#.\[\]<>-]{0,95}$")]
Count = Annotated[int, Field(ge=0, le=4096)]


class LayoutCheckRequest(VariableModel):
    """Only identity and expected hashes. The operator fixes the profile for the revision."""

    schema_version: Literal[1] = 1
    operation_id: OperationId
    kind: CheckKind
    binding: RevisionBinding
    expected_layout_sha256: Digest
    expected_profile_sha256: Digest

    @model_validator(mode="after")
    def fork_required(self) -> Self:
        if self.binding.parent_revision_id is None or ZERO_DIGEST in (
            self.binding.parent_revision_sha256,
            self.binding.source_baseline_sha256,
            self.expected_layout_sha256,
            self.expected_profile_sha256,
        ):
            raise ValueError("layout_check_verified_fork_required")
        return self


class SchematicReference(VariableModel):
    revision_id: LogicalId
    top: BindingName
    semantic_sha256: Digest


class FixedCheckProfile(VariableModel):
    """Operator-controlled, path-free identity. No command, file locator or option strings."""

    schema_version: Literal[1] = 1
    kind: CheckKind
    engine: Engine
    tool_version: Version
    deck_id: LogicalId
    deck_version: Version
    deck_sha256: Digest
    options_id: LogicalId
    options_sha256: Digest
    rule_pack_sha256: Digest
    layout_top: BindingName
    dbu_per_um: Annotated[int, Field(gt=0, le=1_000_000_000)]
    schematic: SchematicReference | None = None

    @model_validator(mode="after")
    def references(self) -> Self:
        if (self.schematic is not None) != (self.kind == "lvs"):
            raise ValueError("layout_check_schematic_scope")
        if ZERO_DIGEST in (self.deck_sha256, self.options_sha256, self.rule_pack_sha256) or (
            self.schematic is not None and self.schematic.semantic_sha256 == ZERO_DIGEST
        ):
            raise ValueError("layout_check_profile_pin_required")
        return self

    @property
    def sha256(self) -> str:
        return canonical_digest(self)


class LayoutReportContext(VariableModel):
    """Private sidecar for one completed file. Keep its origin independent of report text."""

    schema_version: Literal[1] = 1
    request: LayoutCheckRequest
    profile: FixedCheckProfile
    report_sha256: Digest

    @model_validator(mode="after")
    def pins(self) -> Self:
        if (
            self.request.kind != self.profile.kind
            or self.request.expected_profile_sha256 != self.profile.sha256
            or self.report_sha256 == ZERO_DIGEST
        ):
            raise ValueError("layout_check_profile_mismatch")
        return self


class DrcMarker(VariableModel):
    layer: BindingName
    kind: Literal["point", "box", "polygon", "edges"]
    coordinates_dbu: Annotated[tuple[LayoutPoint, ...], Field(min_length=1, max_length=64)]

    @model_validator(mode="after")
    def shape(self) -> Self:
        pts = self.coordinates_dbu
        if self.kind == "point" and len(pts) != 1:
            raise ValueError("layout_check_point")
        if self.kind == "box" and (len(pts) != 2 or pts[0].x >= pts[1].x or pts[0].y >= pts[1].y):
            raise ValueError("layout_check_box")
        if self.kind == "polygon" and len(set(pts)) < 3:
            raise ValueError("layout_check_polygon")
        if self.kind == "edges" and (
            len(pts) % 2 or any(a == b for a, b in zip(pts[::2], pts[1::2], strict=True))
        ):
            raise ValueError("layout_check_edges")
        return self


class DrcRuleResult(VariableModel):
    rule_id: RuleId
    violation_count: Count
    violations: Annotated[tuple[DrcMarker, ...], Field(max_length=4096)]

    @model_validator(mode="after")
    def count(self) -> Self:
        if self.violation_count != len(self.violations):
            raise ValueError("layout_drc_rule_count")
        return self


class DrcResult(VariableModel):
    schema_version: Literal[1] = 1
    kind: Literal["drc"] = "drc"
    context: LayoutReportContext
    total_violations: Count
    rules: Annotated[tuple[DrcRuleResult, ...], Field(min_length=1, max_length=512)]

    @model_validator(mode="after")
    def totals(self) -> Self:
        if self.context.request.kind != self.kind or (
            len({r.rule_id for r in self.rules}) != len(self.rules)
            or sum(r.violation_count for r in self.rules) != self.total_violations
        ):
            raise ValueError("layout_drc_inconsistent_summary")
        return self


Mismatches = Annotated[tuple[ReportName, ...], Field(max_length=4096)]


class LvsResult(VariableModel):
    schema_version: Literal[1] = 1
    kind: Literal["lvs"] = "lvs"
    context: LayoutReportContext
    matches: bool
    mismatched_nets: Mismatches
    mismatched_devices: Mismatches

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (
            self.context.request.kind != self.kind
            or self.matches == bool(self.mismatched_nets or self.mismatched_devices)
            or any(
                len(names) != len(set(names))
                for names in (self.mismatched_nets, self.mismatched_devices)
            )
        ):
            raise ValueError("layout_lvs_inconsistent_summary")
        return self


VerificationResult = Annotated[DrcResult | LvsResult, Field(discriminator="kind")]


class ParsedLayoutReport(VariableModel):
    """An offline parse is never native execution or approval evidence."""

    schema_version: Literal[1] = 1
    evidence: Literal["OFFLINE_PARSE"] = "OFFLINE_PARSE"
    execution_verified: Literal[False] = False
    result: VerificationResult


class LayoutVerificationExecutor(Protocol):
    """Contract only. Resolve one immutable profile per owned revision and kind.

    A future implementation must check custody, profile and live revision,
    require an independently clean DRC for LVS, preserve uncertain outcomes,
    and bind each terminal result to the exact request. No runner is registered.
    """

    async def submit_once(self, request: LayoutCheckRequest) -> VerificationResult: ...

    async def lookup(self, request: LayoutCheckRequest) -> VerificationResult | None: ...
