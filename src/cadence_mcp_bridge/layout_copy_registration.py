"""Offline runtime reconciliation and control destinations. No activation path."""

from __future__ import annotations

import hashlib
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge.authenticated_provider import NativeProviderBinding
from cadence_mcp_bridge.environments import EnvironmentProfile
from cadence_mcp_bridge.layout_assura_controls import ControlSeries
from cadence_mcp_bridge.layout_documents import strict_document
from cadence_mcp_bridge.layout_models import ZERO_DIGEST
from cadence_mcp_bridge.layout_owned_guest import GuestCopyScope
from cadence_mcp_bridge.layout_owned_native import OwnedTarget
from cadence_mcp_bridge.native_runtime import KIND, SOURCES
from cadence_mcp_bridge.variable_contracts import (
    BindingName,
    Digest,
    VariableModel,
    canonical_digest,
)


class Asset(VariableModel):
    sha256: Digest
    bytes: Annotated[int, Field(ge=1, le=1 << 30)]


class _Manifest(VariableModel):
    schema_version: Literal[3]
    kind: str
    environment_id: str
    profile_sha256: Digest
    registration_sha256: Digest
    files: dict[str, Asset]


class RuntimeIdentity(VariableModel):
    """Independent observed anchors. The remote entry and host binding differ."""

    runtime_manifest_sha256: Digest
    identity_manifest_sha256: Digest
    resource_domain_sha256: Digest
    registration_sha256: Digest
    profile_sha256: Digest
    provider_sha256: Digest

    @model_validator(mode="after")
    def measured(self) -> Self:
        if ZERO_DIGEST in self.model_dump().values():
            raise ValueError("copy_runtime_missing_anchor")
        return self


def reconcile_provider(
    identity: RuntimeIdentity,
    manifest: bytes,
    profile: bytes,
    observed: dict[str, Asset],
) -> NativeProviderBinding:
    """Check all files against a locked measurement and the active pointer.

    The operator independently authenticates the active history, identity seal,
    registration header, context and live bytes. Never rehash a guessed registry.
    """
    try:
        pins = RuntimeIdentity.model_validate(identity.model_dump())
        if (
            not 0 < len(manifest) <= 65536
            or not 0 < len(profile) <= 1 << 20
            or hashlib.sha256(manifest).hexdigest() != pins.runtime_manifest_sha256
            or hashlib.sha256(profile).hexdigest() != pins.profile_sha256
        ):
            raise ValueError
        environment = strict_document(EnvironmentProfile, profile)
        body = strict_document(_Manifest, manifest)
        assets = body.files
        if (
            body.kind != KIND
            or body.environment_id != environment.environment_id
            or body.profile_sha256 != pins.profile_sha256
            or body.registration_sha256 != pins.registration_sha256
            or set(assets) != {*SOURCES, "profile.json", "registration.json"}
            or assets != observed
            or any(item.sha256 == ZERO_DIGEST for item in assets.values())
            or assets["registration.json"].sha256 != pins.registration_sha256
            or assets["profile.json"] != Asset(sha256=pins.profile_sha256, bytes=len(profile))
            or assets["provider.py"].sha256 != pins.provider_sha256
        ):
            raise ValueError
    except Exception:
        raise ValueError("copy_runtime_unverified") from None
    return NativeProviderBinding(
        schema_version=1,
        runtime_manifest_sha256=pins.runtime_manifest_sha256,
        identity_manifest_sha256=pins.identity_manifest_sha256,
    )


Slots = Annotated[tuple[OwnedTarget, ...], Field(min_length=1, max_length=100)]


class DestinationPlan(VariableModel):
    """Each position is the same local revision number in a distinct case."""

    runtime: RuntimeIdentity
    campaign_sha256: Digest
    rule_pack_sha256: Digest
    technology_sha256: Digest
    clean: Slots
    spacing: Slots
    disconnected: Slots

    @property
    def cases(self) -> tuple[Slots, Slots, Slots]:
        return self.clean, self.spacing, self.disconnected

    @model_validator(mode="after")
    def disjoint(self) -> Self:
        first = self.clean[0]
        occupied = {first.schematic_library.casefold(), first.technology_library.casefold()}
        if ZERO_DIGEST in self.model_dump().values() or len(occupied) != 2:
            raise ValueError("copy_plan_missing_scope")
        for group in self.cases:
            for slot in group:
                name = slot.library.casefold()
                if (
                    name in occupied
                    or slot.cell != first.cell
                    or slot.schematic_cell != first.cell
                    or slot.schematic_library != first.schematic_library
                    or slot.technology_library != first.technology_library
                ):
                    raise ValueError("copy_plan_collision_or_drift")
                occupied.add(name)
        return self

    def check_names(self, visible: tuple[BindingName, ...], *, complete: bool) -> None:
        """Require the site's full resolved map, including prior owned libraries."""
        if complete is not True:
            raise ValueError("copy_map_incomplete")
        names = {name.casefold() for name in visible}
        first = self.clean[0]
        if (
            len(names) != len(visible)
            or first.schematic_library not in visible
            or first.technology_library not in visible
            or any(t.library.casefold() in names for group in self.cases for t in group)
        ):
            raise ValueError("copy_map_ambiguous")


class SiteBindings(VariableModel):
    """Pins from the trusted operator. Never infer these from candidate scopes."""

    runtime: RuntimeIdentity
    plan_sha256: Digest
    series_sha256: Digest
    context_sha256: Digest
    site_sha256: Digest
    authorities: tuple[Digest, Digest, Digest]
    scopes: tuple[Digest, Digest, Digest]


def check_copy_registration(
    plan: DestinationPlan,
    series: ControlSeries,
    scopes: tuple[GuestCopyScope, GuestCopyScope, GuestCopyScope],
    site: SiteBindings,
    *,
    visible: tuple[BindingName, ...],
    map_complete: bool,
) -> None:
    """Check the complete family before binding individual guest adapters.

    The caller must independently verify the paths, alias-free effective map,
    physical roots, live scope pins, authority, hard quotas and source protection.
    A successful comparison has no operational authority.
    """
    plan = DestinationPlan.model_validate_json(plan.model_dump_json())
    series = ControlSeries.model_validate_json(series.model_dump_json())
    site = SiteBindings.model_validate_json(site.model_dump_json())
    plan.check_names(visible, complete=map_complete)
    masters = series.clean.catalog.devices
    if (
        len(scopes) != 3
        or series.clean.evidence != "ASSURA"
        or not masters
        or any(not device.cdf or device.cdf.master.library not in visible for device in masters)
        or ZERO_DIGEST in site.model_dump().values()
        or ZERO_DIGEST in site.authorities + site.scopes
        or plan.runtime != site.runtime
        or plan.campaign_sha256 != series.campaign_sha256
        or canonical_digest(plan) != site.plan_sha256
        or canonical_digest(series) != site.series_sha256
    ):
        raise ValueError("copy_registration_binding")
    paths: set[str] = set()
    maps: set[str] = set()
    first = scopes[0]
    for i, (group, grant, registered) in enumerate(
        zip(plan.cases, series.cases, scopes, strict=True)
    ):
        scope = GuestCopyScope.model_validate_json(registered.model_dump_json())
        if (
            canonical_digest(scope) != site.scopes[i]
            or scope.context_sha256 != site.context_sha256
            or scope.authority_sha256 != site.authorities[i]
            or scope.site_sha256 != site.site_sha256
            or scope.ocean_sha256 != first.ocean_sha256
            or scope.pdk_id != first.pdk_id
            or scope.design_id != grant.design_id
            or scope.cell != grant.cell
            or scope.catalog != grant.catalog
            or scope.source_sha256 != grant.source_sha256
            or not grant.lvs.schematic
            or scope.schematic_sha256 != grant.lvs.schematic.semantic_sha256
            or scope.rule_pack_sha256 != grant.drc.rule_pack_sha256
            or scope.rule_pack_sha256 != plan.rule_pack_sha256
            or scope.technology_sha256 != plan.technology_sha256
            or len(group) != grant.max_iterations
            or tuple(d.target for d in scope.destinations) != group
        ):
            raise ValueError("copy_registration_scope")
        for d in scope.destinations:
            if d.paths_sha256 in paths or d.cds_sha256 in maps:
                raise ValueError("copy_registration_reused_destination")
            paths.add(d.paths_sha256)
            maps.add(d.cds_sha256)
