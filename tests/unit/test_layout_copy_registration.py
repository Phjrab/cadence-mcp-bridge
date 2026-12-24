"""Fictional registration metadata only. No jobs or runtime changes."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from test_layout_assura_controls import series

from cadence_mcp_bridge.layout_assura_controls import ControlSeries
from cadence_mcp_bridge.layout_copy_registration import (
    Asset,
    DestinationPlan,
    RuntimeIdentity,
    SiteBindings,
    check_copy_registration,
    reconcile_provider,
)
from cadence_mcp_bridge.layout_owned_guest import GuestCopyScope, GuestDestination, guest_asset
from cadence_mcp_bridge.layout_owned_native import OwnedTarget
from cadence_mcp_bridge.native_runtime import KIND, SOURCES
from cadence_mcp_bridge.variable_contracts import canonical_digest


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def inventory() -> tuple[RuntimeIdentity, bytes, bytes, dict[str, Asset]]:
    profile = (
        Path(__file__).resolve().parents[2] / "docs/examples/environment-v1.fictional.json"
    ).read_bytes()
    raw = {key: b"test " + key.encode() for key in SOURCES}
    raw.update({"profile.json": profile, "registration.json": b"mock"})
    files = {name: Asset(sha256=sha(body), bytes=len(body)) for name, body in raw.items()}
    body = dict(
        schema_version=3,
        kind=KIND,
        environment_id=json.loads(profile)["environment_id"],
        profile_sha256=sha(profile),
        registration_sha256=files["registration.json"].sha256,
        files={name: row.model_dump() for name, row in files.items()},
    )
    manifest = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    identity = RuntimeIdentity(
        runtime_manifest_sha256=sha(manifest),
        identity_manifest_sha256="1" * 64,
        resource_domain_sha256="2" * 64,
        profile_sha256=sha(profile),
        registration_sha256=files["registration.json"].sha256,
        provider_sha256=files["provider.py"].sha256,
    )
    return identity, manifest, profile, files


@pytest.mark.parametrize(
    "bad", ["missing", "profile", "length", "provider", "manifest", "registration"]
)
def test_reconcile_all_active_files(bad: str) -> None:
    identity, manifest, profile, files = inventory()
    binding = reconcile_provider(identity, manifest, profile, files)
    assert binding.runtime_manifest_sha256 == sha(manifest)
    assert binding.identity_manifest_sha256 == identity.identity_manifest_sha256
    assert canonical_digest(binding) != identity.provider_sha256
    if bad == "missing":
        files.pop("gate.py")
    if bad == "length":
        files["worker.py"] = files["worker.py"].model_copy(update={"bytes": 12345})
    if bad == "provider":
        identity = identity.model_copy(update={"provider_sha256": canonical_digest(binding)})
    if bad == "profile":
        profile += b" "
    if bad == "manifest":
        manifest += b" "
    if bad == "registration":
        identity = identity.model_copy(update={"registration_sha256": "7" * 64})
    with pytest.raises(ValueError, match="^copy_runtime_unverified$"):
        reconcile_provider(identity, manifest, profile, files)


def slot(name: str) -> OwnedTarget:
    return OwnedTarget(
        library=name,
        cell="Example",
        schematic_library="Source",
        schematic_cell="Example",
        technology_library="DemoTech",
    )


def plan() -> DestinationPlan:
    return DestinationPlan(
        runtime=inventory()[0],
        campaign_sha256="9" * 64,
        rule_pack_sha256="e" * 64,
        technology_sha256="3" * 64,
        clean=(slot("Baseline"),),
        spacing=(slot("Fault"), slot("FirstFixed")),
        disconnected=(slot("Break"), slot("SecondFixed")),
    )


@pytest.mark.parametrize("name", ["baseline", "SOURCE", "demotech", "Break", "FirstFixed"])
def test_overlapping_targets_between_histories(name: str) -> None:
    with pytest.raises(ValueError, match="copy_plan_collision_or_drift"):
        DestinationPlan.model_validate(
            {**plan().model_dump(), "spacing": (slot(name), slot("FirstFixed"))}
        )


def test_map_cannot_be_inferred_from_an_empty_directory() -> None:
    current = plan()
    with pytest.raises(ValueError, match="copy_map_incomplete"):
        current.check_names(("Source", "DemoTech"), complete=False)
    for visible in (
        (),
        ("Source",),
        ("Source", "DemoTech", "FAULT"),
        ("Source", "DemoTech", "source"),
    ):
        with pytest.raises(ValueError, match="copy_map_ambiguous"):
            current.check_names(visible, complete=True)


def configured() -> ControlSeries:
    # Simulate typed custody fields in memory. Nothing is installed.
    data = series().model_dump()
    for key, slots in zip(("clean", "spacing", "disconnected"), plan().cases, strict=True):
        case = data[key]
        case["evidence"] = "ASSURA"
        case["limits"]["provenance"] = "operator_transcribed"
        case["limits_sha256"] = "f" * 64
        case["max_iterations"] = len(slots)
        for device in case["catalog"]["devices"]:
            device["cdf"] = dict(
                schematic_instance_id=device["variant"],
                schematic_name=device["instance"],
                master=dict(
                    master_id="toy",
                    library="Parts",
                    cell="Toy",
                    parameters=(dict(name="span", value_type="int"),),
                ),
                effective_cdf=(dict(name="span", value_type="int", value="7"),),
                bbox_dbu=dict(lower_left=dict(x=0, y=0), upper_right=dict(x=8, y=28)),
            )
    return ControlSeries.model_validate(data)


@pytest.mark.parametrize(
    "bad",
    [
        "replay",
        "path",
        "map",
        "context",
        "site",
        "binding",
        "source",
        "authority",
        "short",
        "order",
        "synthetic",
    ],
)
def test_site_must_bind_every_case(bad: str) -> None:
    c = plan()
    s = configured()
    visible = ("Source", "DemoTech", "Parts", "Earlier")
    auth = ("c" * 64, "d" * 64, "f" * 64)

    def make(index: int) -> GuestCopyScope:
        case = s.cases[index]
        assert case.lvs.schematic
        return GuestCopyScope(
            design_id=case.design_id,
            context_sha256="1" * 64,
            authority_sha256=auth[index],
            site_sha256="2" * 64,
            worker_sha256=sha(guest_asset()),
            ocean_sha256="3" * 64,
            source_sha256=case.source_sha256,
            schematic_sha256=case.lvs.schematic.semantic_sha256,
            rule_pack_sha256=c.rule_pack_sha256,
            technology_sha256=c.technology_sha256,
            pdk_id="test",
            cell=case.cell,
            catalog=case.catalog,
            destinations=tuple(
                GuestDestination(
                    target=t,
                    paths_sha256=sha(("path" + t.library).encode()),
                    cds_sha256=sha(("map" + t.library).encode()),
                )
                for t in c.cases[index]
            ),
        )

    x, y, z = make(0), make(1), make(2)
    site = SiteBindings(
        runtime=c.runtime,
        plan_sha256=canonical_digest(c),
        series_sha256=canonical_digest(s),
        context_sha256=x.context_sha256,
        site_sha256=x.site_sha256,
        authorities=auth,
        scopes=(canonical_digest(x), canonical_digest(y), canonical_digest(z)),
    )
    check_copy_registration(c, s, (x, y, z), site, visible=visible, map_complete=True)
    with pytest.raises(ValueError, match="copy_registration_binding"):
        check_copy_registration(c, s, (x, y, z), site, visible=visible[:2], map_complete=True)
    d = z.model_dump()
    if bad == "replay":
        site = site.model_copy(
            update={"runtime": site.runtime.model_copy(update={"profile_sha256": "1" * 64})}
        )
    if bad in ("map", "path"):
        key = "paths_sha256" if bad == "path" else "cds_sha256"
        d["destinations"][0][key] = x.destinations[0].model_dump()[key]
    if bad in ("context", "site", "source", "authority"):
        d[bad + "_sha256"] = "8" * 64
    if bad == "short":
        d["destinations"] = d["destinations"][:1]
    if bad == "order":
        d["destinations"] = d["destinations"][::-1]
    if bad == "synthetic":
        s = series()
        site = site.model_copy(update={"series_sha256": canonical_digest(s)})
    z = GuestCopyScope.model_validate(d)
    site = site.model_copy(
        update={
            "scopes": (
                canonical_digest(x),
                canonical_digest(y),
                canonical_digest(z) if bad != "binding" else canonical_digest(x),
            )
        }
    )
    with pytest.raises(ValueError, match="copy_registration_"):
        check_copy_registration(c, s, (x, y, z), site, visible=visible, map_complete=True)
