"""Operator-only client for a manifest-bound, resident two-phase geometry provider.

The dedicated endpoint must authenticate the operator grant and scope and own the
native claim before it changes a view. Catalogs select jobs, never commands.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping
from hashlib import sha256
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge.authenticated_provider import (
    AuthenticatedOperatorProvider,
    NativeProviderBinding,
)
from cadence_mcp_bridge.domain_provisioning import _canonical, _closed_document
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.operator_confirmation import _ssh
from cadence_mcp_bridge.operator_operations import bounded_document
from cadence_mcp_bridge.operator_transport import run_fixed
from cadence_mcp_bridge.prelayout_geometry_executor import (
    GeometryDetachedBytes,
    GeometrySaveBytes,
    MultiGeometryScope,
)
from cadence_mcp_bridge.prelayout_retained import ReportLeaf
from cadence_mcp_bridge.runtime_context import ExecutionContext
from cadence_mcp_bridge.ssh_backend import OpenSshBackend
from cadence_mcp_bridge.variable_contracts import Digest, LogicalId, VariableModel, canonical_digest

ENDPOINT = "prelayout_geometry_v1"
WIRE_LIMIT = 1 << 20
Action = Literal["preflight", "lookup_save", "lookup_detached", "edit_save", "reopen_and_netlist"]


class GeometryReply(VariableModel):
    schema_version: Literal[1]
    endpoint: Literal["prelayout_geometry_v1"]
    action: Action
    runtime_manifest_sha256: Digest
    identity_manifest_sha256: Digest
    context_sha256: Digest
    scope_sha256: Digest
    operation_id: OperationId
    request_sha256: Digest
    status: Literal["READY", "UNAVAILABLE", "NOT_FOUND", "ORIGINAL"]
    artifacts: dict[str, str]


class GeometryProviderBinding(VariableModel):
    """Local operator binding exclusively for these independent physical copies."""

    schema_version: Literal[1]
    endpoint: Literal["prelayout_geometry_v1"]
    runtime_manifest_sha256: Digest
    identity_manifest_sha256: Digest
    context_sha256: Digest
    resource_domain_sha256: Digest
    ledger_ref: LogicalId
    operations: Annotated[dict[OperationId, OperationId], Field(min_length=1, max_length=16)]

    @model_validator(mode="after")
    def distinct_copies(self) -> Self:
        copies = set(self.operations.values())
        if len(copies) != len(self.operations) or copies.intersection(self.operations):
            raise ValueError("geometry operations require separately identified owned copies")
        return self


class InstalledGeometryRunner:
    def __init__(
        self, context: ExecutionContext, geometry_provider: ReportLeaf | None = None
    ) -> None:
        binding = context.binding
        dedicated = geometry_provider is not None
        if geometry_provider is None:
            if binding.native_provider_binding is None or binding.native_provider_sha256 is None:
                raise ValueError("geometry writer requires an operator's installed native provider")
            geometry_provider = ReportLeaf(
                path=binding.native_provider_binding, sha256=binding.native_provider_sha256
            )
        elif (
            not geometry_provider.path.is_absolute()
            or binding.native_provider_binding is not None
            or binding.operator_grant is not None
        ):
            raise ValueError(
                "dedicated geometry provider requires an absolute pin and a grantless context"
            )
        raw = bounded_document(geometry_provider.path)
        if sha256(raw).hexdigest() != geometry_provider.sha256:
            raise ValueError("geometry writer provider binding changed")
        self.dedicated_binding = None
        if dedicated:
            _closed_document(raw, max_bytes=WIRE_LIMIT)
            dedicated_binding = GeometryProviderBinding.model_validate_json(raw)
            if (
                dedicated_binding.context_sha256,
                dedicated_binding.resource_domain_sha256,
                dedicated_binding.ledger_ref,
            ) != (context.context_sha256, context.resource_domain_sha256, binding.ledger_ref):
                raise ValueError("dedicated geometry provider belongs to another operator context")
            native = NativeProviderBinding(
                schema_version=1,
                runtime_manifest_sha256=dedicated_binding.runtime_manifest_sha256,
                identity_manifest_sha256=dedicated_binding.identity_manifest_sha256,
            )
            self.dedicated_binding = dedicated_binding
        else:
            native = NativeProviderBinding.model_validate_json(raw)
        self.provider = AuthenticatedOperatorProvider(context, native)
        self.binding_path = geometry_provider.path
        self.binding_sha256 = geometry_provider.sha256

    def _call(
        self,
        action: Action,
        scope: MultiGeometryScope,
        arguments: Mapping[str, str] | None = None,
    ) -> GeometryReply:
        provider = self.provider
        context, binding = provider.context, provider.binding
        if self.dedicated_binding is not None and (
            self.dedicated_binding.operations.get(scope.binding.operation_id)
            != scope.binding.owned_copy_operation_id
            or scope.enrollment.phase != "geometry"
        ):
            raise ValueError("geometry operation and owned copy were not enrolled together")
        if scope.enrollment.runner_sha256 != binding.runtime_manifest_sha256 or (
            scope.enrollment.operation_id != scope.binding.operation_id
            or scope.enrollment.scope_sha256 != scope.binding.scope_sha256
            or scope.enrollment.plan_sha256 != scope.binding.plan_sha256
            or sha256(bounded_document(self.binding_path)).hexdigest() != self.binding_sha256
        ):
            raise ValueError(
                "geometry phase requires its original runner, scope and operator identity"
            )
        scope_pin = canonical_digest(scope)
        frame = _canonical(
            {
                "schema_version": 1,
                "endpoint": ENDPOINT,
                "action": action,
                "runtime_manifest_sha256": binding.runtime_manifest_sha256,
                "identity_manifest_sha256": binding.identity_manifest_sha256,
                "context_sha256": context.context_sha256,
                "resource_domain_sha256": context.resource_domain_sha256,
                "ledger_ref": context.binding.ledger_ref,
                "operation_id": scope.binding.operation_id,
                "scope_sha256": scope_pin,
                "scope": scope.model_dump(mode="json"),
                "arguments": dict(arguments or {}),
            }
        )
        code, stdout, stderr = run_fixed(
            _ssh(provider.environment)
            + [provider.runner, binding.runtime_manifest_sha256, ENDPOINT],
            frame,
            OpenSshBackend._ssh_environment(),
            timeout=60,
            limit=WIRE_LIMIT,
        )
        if code or stderr:
            raise ValueError("registered geometry endpoint unavailable or phase rejected")
        _closed_document(stdout, max_bytes=WIRE_LIMIT)
        reply = GeometryReply.model_validate_json(stdout)
        if (
            reply.action,
            reply.runtime_manifest_sha256,
            reply.identity_manifest_sha256,
            reply.context_sha256,
            reply.scope_sha256,
            reply.operation_id,
            reply.request_sha256,
        ) != (
            action,
            binding.runtime_manifest_sha256,
            binding.identity_manifest_sha256,
            context.context_sha256,
            scope_pin,
            scope.binding.operation_id,
            sha256(frame).hexdigest(),
        ) or (reply.status != "ORIGINAL" and reply.artifacts):
            raise ValueError("geometry worker response does not match this exact phase")
        return reply

    def preflight(self, scope: MultiGeometryScope) -> bool:
        reply = self._call("preflight", scope)
        if reply.status not in ("READY", "UNAVAILABLE"):
            raise ValueError("geometry preflight requires a native readiness response")
        return reply.status == "READY"

    @staticmethod
    def _original(
        reply: GeometryReply, schema: type[GeometrySaveBytes] | type[GeometryDetachedBytes]
    ) -> dict[str, bytes]:
        if reply.status != "ORIGINAL" or reply.artifacts.keys() != schema.model_fields.keys():
            raise ValueError("geometry provider requires exact original phase artifacts")
        return {name: base64.b64decode(raw, validate=True) for name, raw in reply.artifacts.items()}

    def lookup_save(self, scope: MultiGeometryScope) -> GeometrySaveBytes | None:
        reply = self._call("lookup_save", scope)
        return (
            None
            if reply.status == "NOT_FOUND"
            else GeometrySaveBytes(**self._original(reply, GeometrySaveBytes))
        )

    def lookup_detached(self, scope: MultiGeometryScope) -> GeometryDetachedBytes | None:
        reply = self._call("lookup_detached", scope)
        return (
            None
            if reply.status == "NOT_FOUND"
            else GeometryDetachedBytes(**self._original(reply, GeometryDetachedBytes))
        )

    def edit_save(
        self, scope: MultiGeometryScope, program: bytes, callback: bytes
    ) -> GeometrySaveBytes:
        if (sha256(program).hexdigest(), sha256(callback).hexdigest()) != (
            scope.program.edit_source_sha256,
            scope.program.callback_source_sha256,
        ):
            raise ValueError("native edit programs differ from the registered generated sources")
        reply = self._call(
            "edit_save",
            scope,
            {
                "program_base64": base64.b64encode(program).decode("ascii"),
                "callback_base64": base64.b64encode(callback).decode("ascii"),
            },
        )
        return GeometrySaveBytes(**self._original(reply, GeometrySaveBytes))

    def reopen_and_netlist(
        self, scope: MultiGeometryScope, original_save_sha256: Digest
    ) -> GeometryDetachedBytes:
        if len(original_save_sha256) != 64 or any(
            c not in "0123456789abcdef" for c in original_save_sha256
        ):
            raise ValueError("independent reopen requires the original save digest")
        reply = self._call(
            "reopen_and_netlist", scope, {"original_save_sha256": original_save_sha256}
        )
        return GeometryDetachedBytes(**self._original(reply, GeometryDetachedBytes))
