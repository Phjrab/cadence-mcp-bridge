"""Compile an append-only group of observed transient routes, with no native actions."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any, Literal, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge import _runner_bootstrap as installer
from cadence_mcp_bridge.domain_provisioning import _canonical
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.native_registration import (
    ReaderDefinition,
    RegistrationObservation,
    RegistrationProbeRequest,
    assemble,
)
from cadence_mcp_bridge.native_runtime import NativeRegistration, bundle, projection, source_assets
from cadence_mcp_bridge.onboarding import _local_path
from cadence_mcp_bridge.prelayout_operator import ContextPin
from cadence_mcp_bridge.prelayout_retained import ReportLeaf, leaf_bytes
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel


class ObservedTranRoute(VariableModel):
    operation_id: OperationId
    criterion: ReportLeaf
    probe_request: ReportLeaf
    observation: ReportLeaf
    reader: ReportLeaf
    diagnostic_input: ReportLeaf
    source_tree_sha256: Digest
    ade_state_tree_sha256: Digest


class TranRegistryGroup(VariableModel):
    schema_version: Literal[1] = 1
    compiler: ContextPin
    incumbent_manifest: ReportLeaf
    incumbent_declaration: ReportLeaf
    incumbent_compiled: ReportLeaf
    prelayout_geometry: bool = False
    tran_summary: bool = False
    cases: Annotated[tuple[ObservedTranRoute, ...], Field(min_length=1, max_length=8)]

    @model_validator(mode="after")
    def distinct_operations(self) -> Self:
        if len({case.operation_id for case in self.cases}) != len(self.cases):
            raise ValueError("each transient registration requires a distinct operation ID")
        return self


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _verify_observed(case: ObservedTranRoute) -> tuple[str, str]:
    request = RegistrationProbeRequest.model_validate_json(leaf_bytes(case.probe_request))
    observation = RegistrationObservation.model_validate_json(leaf_bytes(case.observation))
    reader = ReaderDefinition.model_validate_json(leaf_bytes(case.reader))
    leaf_bytes(case.criterion)
    raw = leaf_bytes(case.diagnostic_input)
    if (
        request.inputs.analysis != "tran"
        or request.baseline_netlist != case.diagnostic_input.path
        or _sha(raw) != observation.baseline_input_sha256
        or observation.ade.source_tree_sha256 != case.source_tree_sha256
        or observation.ade.ade_state_tree_sha256 != case.ade_state_tree_sha256
        or reader.transfer is not None
        or len(reader.nodes) + len(reader.sources) > 6
    ):
        raise ValueError("transient inputs, measurement or physical observation differ")
    return request.validation_request.design_id, request.validation_request.analysis_id


def _prepare(group: TranRegistryGroup, stage: Path) -> dict[str, Any]:
    context = group.compiler.resolve()
    prior = NativeRegistration.model_validate_json(leaf_bytes(group.incumbent_declaration))
    old = json.loads(leaf_bytes(group.incumbent_compiled))
    manifest = json.loads(leaf_bytes(group.incumbent_manifest))
    if (
        context.binding.operator_grant is not None
        or context.binding.runner_sha256 != group.incumbent_manifest.sha256
        or manifest["registration_sha256"] != group.incumbent_compiled.sha256
        or prior.identity_manifest_sha256 != old["identity_manifest_sha256"]
    ):
        raise ValueError("requires an incumbent-bound grantless compiler")
    keys = {_verify_observed(c) for c in group.cases}
    old_keys = {(r["design_id"], r["analysis_id"]) for r in old["routes"]}
    if len(keys) != len(group.cases) or keys & old_keys:
        raise ValueError("duplicate or already registered transient route")
    added = stage / "new-routes.json"
    assemble(
        context,
        [c.probe_request.path for c in group.cases],
        [c.observation.path for c in group.cases],
        [c.reader.path for c in group.cases],
        prior.identity_manifest_sha256,
        added,
    )
    addition = NativeRegistration.model_validate_json(added.read_bytes())
    combined = NativeRegistration.model_validate_json(
        prior.model_copy(update={"routes": (*prior.routes, *addition.routes)}).model_dump_json()
    )
    projected = projection(context, combined)
    rows = projected["routes"]
    if not isinstance(rows, list):
        raise ValueError("invalid compiled route inventory")
    surviving = [row for row in rows if (row["design_id"], row["analysis_id"]) not in keys]
    if dict(projected, routes=surviving, design_sha256=old["design_sha256"]) != old or len(
        rows
    ) != len(old["routes"]) + len(keys):
        raise ValueError("existing compiled routes or runtime identity changed")
    # Preserve original optional field spellings in previously enrolled declarations.
    declaration = json.loads(leaf_bytes(group.incumbent_declaration))
    declaration["routes"].extend(json.loads(added.read_bytes())["routes"])
    path = stage / "registration.json"
    path.write_bytes(_canonical(declaration))
    native = stage / "native-reviewed"
    built = bundle(
        context,
        path,
        native,
        prelayout_geometry=group.prelayout_geometry,
        tran_summary=group.tran_summary,
    )
    successor = json.loads((native / "manifest.json").read_bytes())
    if successor["files"]["registration.json"]["bytes"] > installer.LIMIT:
        raise ValueError("compiled registration exceeds the native installer's file bound")
    replaced = {**successor["files"], "registration.json": manifest["files"]["registration.json"]}
    changes = sorted(k for k, v in replaced.items() if manifest["files"].get(k) != v)
    if group.tran_summary and changes:
        if changes != ["rendering.py", "worker.py"]:
            raise ValueError("unexpected summary capability upgrade")
        prior_assets = source_assets(
            workspace_root=context.contracts.environment.paths.workspace_root,
            prelayout_geometry=group.prelayout_geometry,
        )
        for key in changes:
            raw = prior_assets[key]
            replaced[key] = {"sha256": _sha(raw), "bytes": len(raw)}
    if replaced != manifest["files"] or (native / "registration.json").read_bytes() != _canonical(
        projected
    ):
        raise ValueError("only the incumbent's registration asset may change")
    # Detect changes after the stock assembler's second reads.
    for case in group.cases:
        _verify_observed(case)
    return {
        "status": "TRAN_GROUP_COMPILED",
        "predecessor": group.incumbent_manifest.sha256,
        "successor": built["manifest_sha256"],
        "prior_routes": len(surviving),
        "routes": len(rows),
        "declaration_sha256": _sha(path.read_bytes()),
        "compiled_sha256": successor["registration_sha256"],
        "changed_executables": changes,
        "case_sha256": _sha(_canonical(group.model_dump(mode="json"))),
        "operation_ids": [c.operation_id for c in group.cases],
        "native_effects": 0,
        "execution_authorized": False,
    }


def compile_tran_group(group: TranRegistryGroup, output: Path) -> dict[str, Any]:
    """Verify original reads and publish the local package as an exclusive directory."""
    target = _local_path(output)
    if target.exists() or not target.parent.is_dir():
        raise ValueError("new bundle directory under an existing parent required")
    with TemporaryDirectory(dir=target.parent) as private:
        stage = Path(private) / "staged"
        stage.mkdir()
        report = _prepare(group, stage)
        (stage / "proof.json").write_bytes(_canonical(report))
        stage.rename(target)
    return report
