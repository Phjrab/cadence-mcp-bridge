"""Execute a registered multi-target geometry operation through two fixed native phases."""

from __future__ import annotations

import os
from collections.abc import Mapping
from hashlib import sha256
from pathlib import Path
from typing import Literal, Protocol

from pydantic import Field

from cadence_mcp_bridge.analysis_store import MAX_RECORDS, AnalysisStore
from cadence_mcp_bridge.errors import ConfigurationError, InvalidInputError
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.prelayout_campaign import StageRequest, StageResult
from cadence_mcp_bridge.prelayout_geometry_source import (
    GeometryAnalysisEvidence,
    GeometryModeSource,
    GeometrySource,
    RetainedGeometryTransport,
    _json_leaf,
    _physical_receipt,
)
from cadence_mcp_bridge.prelayout_native import (
    PrelayoutEditProgram,
    PrelayoutNativePlan,
    PrelayoutNativeRegistration,
    PrelayoutObservation,
    PrelayoutOwnedBinding,
    PrelayoutStageEnrollment,
    compile_search_candidate,
    prepare_prelayout_edit_program,
    verify_prelayout_save_only,
)
from cadence_mcp_bridge.prelayout_retained import ReportLeaf
from cadence_mcp_bridge.prelayout_search import SearchDefinition
from cadence_mcp_bridge.research_measurements import _read_op_artifact
from cadence_mcp_bridge.schematic_plan import RevisionBinding
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel, canonical_digest

Phase = Literal["EDIT_SAVE", "DETACHED_BOTH_MODES"]


class OwnedGeometryJob(VariableModel):
    """Operator-owned paths. The campaign request supplies none of these."""

    registration: ReportLeaf
    child: ReportLeaf
    binding: ReportLeaf
    copy_receipt: ReportLeaf
    preservation: ReportLeaf
    original_dc: ReportLeaf
    original_ac: ReportLeaf
    approval_sha256: Digest
    writer_limit_bytes: int = Field(ge=1, le=8 << 20)


class MultiGeometryScope(VariableModel):
    """Complete admission identity independently checked by the installed worker."""

    enrollment: PrelayoutStageEnrollment
    registration_sha256: Digest
    child_sha256: Digest
    request_sha256: Digest
    binding: PrelayoutOwnedBinding
    program: PrelayoutEditProgram
    owned_copy_receipt_sha256: Digest
    approval_sha256: Digest
    writer_limit_bytes: int = Field(ge=1, le=8 << 20)
    max_ocean_starts: Literal[2] = 2
    max_spectre_starts: Literal[0] = 0
    max_reservations: Literal[0] = 0


class GeometrySaveBytes(VariableModel):
    """Original guest bytes from the one owned edit and save."""

    baseline: bytes = Field(min_length=1, max_length=1 << 19)
    saved: bytes = Field(min_length=1, max_length=1 << 19)


class GeometryDetachedBytes(VariableModel):
    """Original guest bytes from the independent reopen and both HNL modes."""

    reopened: bytes = Field(min_length=1, max_length=1 << 19)
    dc_receipt: bytes = Field(min_length=1, max_length=1 << 19)
    ac_receipt: bytes = Field(min_length=1, max_length=1 << 19)
    dc_input: bytes = Field(min_length=1, max_length=1 << 18)
    ac_input: bytes = Field(min_length=1, max_length=1 << 18)
    terminal: bytes = Field(min_length=1, max_length=1 << 19)


class FixedGeometryPhaseRunner(Protocol):
    """Authenticated resident worker, bound at startup, with no command argument.

    Read calls report durable native claims and receipts, never dispatch. An
    implementation must use the stock native lock, validate runner, grant, expiry,
    exact operation/owned-copy and caps, and claim phases before every effect.
    Read methods return None when there is no successful original phase receipt.
    """

    def preflight(self, scope: MultiGeometryScope) -> bool: ...
    def lookup_save(self, scope: MultiGeometryScope) -> GeometrySaveBytes | None: ...
    def lookup_detached(self, scope: MultiGeometryScope) -> GeometryDetachedBytes | None: ...
    def edit_save(
        self, scope: MultiGeometryScope, program: bytes, callback: bytes
    ) -> GeometrySaveBytes: ...
    def reopen_and_netlist(
        self, scope: MultiGeometryScope, original_save_sha256: Digest
    ) -> GeometryDetachedBytes: ...


class GeometryPhaseState(VariableModel):
    operation_id: OperationId
    phase: Phase
    scope_sha256: Digest
    predecessor_sha256: Digest | None


class MultiGeometryProvider:
    """Concrete campaign provider for an authenticated fixed two-phase worker.

    A host claim is sticky even when the wire disappears. Only the original
    operation's native receipt may resolve it. Lookup is read-only on both hosts.
    No general remote execution or campaign-supplied source is exposed.
    """

    def __init__(
        self,
        definition: SearchDefinition,
        jobs: Mapping[str, OwnedGeometryJob],
        runner: FixedGeometryPhaseRunner,
        store: AnalysisStore,
        evidence_root: Path,
        *,
        managed_root: str,
    ) -> None:
        self._managed_root = managed_root
        if len(jobs) > 16:
            raise ValueError("geometry job catalog exceeds the bounded campaign size")
        self._definition = SearchDefinition.model_validate_json(definition.model_dump_json())
        self._jobs = {key: value.model_copy(deep=True) for key, value in jobs.items()}
        self._runner = runner
        self._store = store
        self._root = evidence_root.absolute()

    def _package(
        self, enrollment: PrelayoutStageEnrollment, request: StageRequest
    ) -> tuple[
        OwnedGeometryJob,
        PrelayoutNativeRegistration,
        PrelayoutNativePlan,
        MultiGeometryScope,
        bytes,
        bytes,
    ]:
        job = self._jobs[request.operation_id]
        if (
            request.phase != "geometry"
            or request.predecessors
            or request.definition_sha256 != canonical_digest(self._definition)
            or request.conditions_sha256 != self._definition.conditions_sha256
            or (
                enrollment.operation_id,
                enrollment.campaign_id,
                enrollment.phase,
                enrollment.request_sha256,
            )
            != (request.operation_id, request.campaign_id, request.phase, canonical_digest(request))
        ):
            raise ValueError("native geometry request differs from its enrolled stage")
        registration = _json_leaf(PrelayoutNativeRegistration, job.registration)
        child = _json_leaf(RevisionBinding, job.child)
        binding = _json_leaf(PrelayoutOwnedBinding, job.binding)
        plan = compile_search_candidate(registration, child, self._definition, request.candidate)
        if (
            (binding.operation_id, binding.plan_sha256, binding.scope_sha256)
            != (request.operation_id, enrollment.plan_sha256, enrollment.scope_sha256)
            or plan.plan_sha256 != enrollment.plan_sha256
            or binding.source_preservation_sha256 != job.preservation.sha256
            or job.original_dc.sha256 != registration.dc_input_sha256
            or job.original_ac.sha256 != registration.ac_input_sha256
        ):
            raise ValueError("native geometry plan or source evidence differs from the fixed scope")
        for ref, limit in (
            (job.copy_receipt, 1 << 20),
            (job.preservation, 1 << 20),
            (job.original_dc, 1 << 18),
            (job.original_ac, 1 << 18),
        ):
            if not _read_op_artifact(ref.path, ref.sha256, limit=limit):
                raise ValueError("owned geometry source receipt is empty")
        manifest, program, callback = prepare_prelayout_edit_program(
            registration, plan, binding, managed_root=self._managed_root
        )
        scope = MultiGeometryScope(
            enrollment=enrollment,
            registration_sha256=canonical_digest(registration),
            child_sha256=canonical_digest(child),
            request_sha256=canonical_digest(request),
            binding=binding,
            program=manifest,
            owned_copy_receipt_sha256=job.copy_receipt.sha256,
            approval_sha256=job.approval_sha256,
            writer_limit_bytes=job.writer_limit_bytes,
        )
        return job, registration, plan, scope, program, callback

    @staticmethod
    def _intent(
        scope: MultiGeometryScope, phase: Phase, previous: Digest | None = None
    ) -> GeometryPhaseState:
        return GeometryPhaseState(
            operation_id=scope.binding.operation_id,
            phase=phase,
            scope_sha256=canonical_digest(scope),
            predecessor_sha256=previous,
        )

    def _claim(self, intent: GeometryPhaseState) -> bool:
        with self._store.connection(create=True) as db:
            self._store._lifecycle_capacity(db)
            db.execute(
                "CREATE TABLE IF NOT EXISTS prelayout_geometry_phases_v1 "
                "(id TEXT NOT NULL, phase TEXT NOT NULL, document TEXT NOT NULL, "
                "PRIMARY KEY(id, phase))"
            )
            entry = db.execute(
                "SELECT document FROM prelayout_geometry_phases_v1 WHERE id=? AND phase=?",
                (intent.operation_id, intent.phase),
            ).fetchone()
            if entry is not None:
                if GeometryPhaseState.model_validate_json(entry[0]) != intent:
                    raise ValueError("native geometry phase already binds different inputs")
                return False
            limit = db.execute("SELECT COUNT(*) FROM prelayout_geometry_phases_v1").fetchone()[0]
            if limit >= MAX_RECORDS:
                raise ConfigurationError("native geometry phase journal is full")
            db.execute(
                "INSERT INTO prelayout_geometry_phases_v1 VALUES (?, ?, ?)",
                (intent.operation_id, intent.phase, intent.model_dump_json()),
            )
        return True

    def _claimed(self, intent: GeometryPhaseState) -> bool:
        try:
            with self._store.connection(create=False, read_only=True) as db:
                if (
                    db.execute(
                        "SELECT 1 FROM sqlite_master WHERE name='prelayout_geometry_phases_v1'"
                    ).fetchone()
                    is None
                ):
                    return False
                row = db.execute(
                    "SELECT document FROM prelayout_geometry_phases_v1 WHERE id=? AND phase=?",
                    (intent.operation_id, intent.phase),
                ).fetchone()
        except InvalidInputError:
            return False
        if row is None:
            return False
        if GeometryPhaseState.model_validate_json(row[0]) != intent:
            raise ValueError("original geometry phase has a different binding")
        return True

    def _directory(self, operation_id: str) -> Path:
        target = self._root / operation_id
        if any(p.is_symlink() or p.is_junction() for p in (target, *target.parents)):
            raise ValueError("geometry output directory is redirected")
        return target

    @staticmethod
    def _persist(directory: Path, name: str, original: bytes) -> ReportLeaf:
        path = directory / name
        digest = sha256(original).hexdigest()
        try:
            with path.open("xb") as stream:
                stream.write(original)
                stream.flush()
                os.fsync(stream.fileno())
        except FileExistsError:
            if _read_op_artifact(path, digest, limit=1 << 20) != original:
                raise ValueError(
                    "original geometry bytes disagree with retained evidence"
                ) from None
        return ReportLeaf(path=path, sha256=digest)

    def _verify_save(
        self,
        registration: PrelayoutNativeRegistration,
        plan: PrelayoutNativePlan,
        scope: MultiGeometryScope,
        values: GeometrySaveBytes,
    ) -> tuple[ReportLeaf, ReportLeaf]:
        directory = self._directory(scope.binding.operation_id)
        directory.mkdir(parents=True, exist_ok=True)
        baseline = self._persist(directory, "baseline.json", values.baseline)
        saved = self._persist(directory, "saved.json", values.saved)
        verify_prelayout_save_only(
            registration,
            plan,
            scope.binding,
            _physical_receipt(PrelayoutObservation, baseline, None),
            _physical_receipt(PrelayoutObservation, saved, baseline.sha256),
        )
        return baseline, saved

    def _publish(
        self,
        job: OwnedGeometryJob,
        request: StageRequest,
        scope: MultiGeometryScope,
        saved: tuple[ReportLeaf, ReportLeaf],
        captures: GeometryDetachedBytes,
    ) -> RetainedGeometryTransport:
        folder = self._directory(request.operation_id)
        ref_request = self._persist(folder, "request.json", request.model_dump_json().encode())
        ref_enrollment = self._persist(
            folder, "enrollment.json", scope.enrollment.model_dump_json().encode()
        )
        source = GeometrySource(
            request=ref_request,
            enrollment=ref_enrollment,
            registration=job.registration,
            child=job.child,
            binding=job.binding,
            preservation=job.preservation,
            baseline=saved[0],
            saved=saved[1],
            reopened=self._persist(folder, "reopened.json", captures.reopened),
            dc=GeometryModeSource(
                original_input=job.original_dc,
                candidate_input=self._persist(folder, "actual-dc.scs", captures.dc_input),
                receipt=self._persist(folder, "dc.json", captures.dc_receipt),
            ),
            ac=GeometryModeSource(
                original_input=job.original_ac,
                candidate_input=self._persist(folder, "actual-ac.scs", captures.ac_input),
                receipt=self._persist(folder, "ac.json", captures.ac_receipt),
            ),
            terminal=self._persist(folder, "terminal.json", captures.terminal),
        )
        verifier = RetainedGeometryTransport(self._definition, {request.operation_id: source})
        if verifier.lookup(scope.enrollment, request) is None:
            raise ValueError("missing verified geometry terminal")
        self._persist(folder, "source.json", source.model_dump_json().encode())
        return verifier

    def _retained(self, operation_id: str) -> RetainedGeometryTransport | None:
        path = self._directory(operation_id) / "source.json"
        if not path.exists():
            return None
        if path.is_symlink() or path.is_junction():
            raise ValueError("retained geometry catalog is redirected")
        with path.open("rb") as stream:
            raw = stream.read((1 << 19) + 1)
        if len(raw) > 1 << 19:
            raise ValueError("retained geometry catalog is too large")
        source = GeometrySource.model_validate_json(raw)
        return RetainedGeometryTransport(self._definition, {operation_id: source})

    @staticmethod
    def _unknown(scope: MultiGeometryScope, message: str) -> StageResult:
        return StageResult(
            operation_id=scope.binding.operation_id,
            request_sha256=scope.request_sha256,
            status="UNKNOWN",
            reason=message,
        )

    def preflight(self, enrollment: PrelayoutStageEnrollment, request: StageRequest) -> bool:
        if request.operation_id not in self._jobs:
            return False
        _, _, _, scope, _, _ = self._package(enrollment, request)
        return self._runner.preflight(scope)

    def lookup(
        self, enrollment: PrelayoutStageEnrollment, request: StageRequest
    ) -> StageResult | None:
        if request.operation_id not in self._jobs:
            return None
        _, _, _, scope, _, _ = self._package(enrollment, request)
        return self._lookup(scope, request)

    def _lookup(self, scope: MultiGeometryScope, request: StageRequest) -> StageResult | None:
        retained = self._retained(request.operation_id)
        if retained is not None:
            return retained.lookup(scope.enrollment, request)
        if self._claimed(self._intent(scope, "EDIT_SAVE")):
            return self._unknown(scope, "read original phase receipts to reconcile")
        return None

    def submit_once(
        self, enrollment: PrelayoutStageEnrollment, request: StageRequest
    ) -> StageResult:
        job, registration, plan, scope, program, callback = self._package(enrollment, request)
        prior = self._lookup(scope, request)
        if prior is not None:
            return prior
        if not self._runner.preflight(scope):
            return self._unknown(scope, "native geometry preflight denied")
        if not self._claim(self._intent(scope, "EDIT_SAVE")):
            return self._unknown(scope, "original geometry edit is already claimed")
        original = self._runner.lookup_save(scope)
        if original is None:
            original = self._runner.edit_save(scope, program, callback)
        saved = self._verify_save(registration, plan, scope, original)
        return self._detach(job, request, scope, saved)

    def _detach(
        self,
        job: OwnedGeometryJob,
        request: StageRequest,
        scope: MultiGeometryScope,
        saved: tuple[ReportLeaf, ReportLeaf],
    ) -> StageResult:
        original = self._runner.lookup_detached(scope)
        intent = self._intent(scope, "DETACHED_BOTH_MODES", saved[1].sha256)
        if original is None:
            if not self._runner.preflight(scope) or not self._claim(intent):
                return self._unknown(
                    scope, "detached geometry phase requires original reconciliation"
                )
            original = self._runner.reopen_and_netlist(scope, saved[1].sha256)
        elif not self._claimed(intent):
            raise ValueError("detached receipt has no exact same-ID phase intent")
        checked = self._publish(job, request, scope, saved, original)
        result = checked.lookup(scope.enrollment, request)
        assert result is not None
        return result

    def reconcile(self, enrollment: PrelayoutStageEnrollment, request: StageRequest) -> StageResult:
        """Import only original native receipts after lost replies, with zero launches."""
        job, registration, plan, scope, _, _ = self._package(enrollment, request)
        if not self._claimed(self._intent(scope, "EDIT_SAVE")):
            return self._unknown(scope, "native geometry stage has no exact claim")
        original = self._runner.lookup_save(scope)
        detached = self._runner.lookup_detached(scope)
        if original is None or detached is None:
            return self._unknown(scope, "original phase receipt is absent")
        saved = self._verify_save(registration, plan, scope, original)
        if not self._claimed(self._intent(scope, "DETACHED_BOTH_MODES", saved[1].sha256)):
            raise ValueError("detached receipt has no exact same-ID phase intent")
        result = self._publish(job, request, scope, saved, detached).lookup(enrollment, request)
        assert result is not None
        return result

    def resume_reopen(
        self, enrollment: PrelayoutStageEnrollment, request: StageRequest
    ) -> StageResult:
        """Explicit follow-on for a known good save. Never repeat edit or detached work."""
        job, registration, plan, scope, _, _ = self._package(enrollment, request)
        if not self._claimed(self._intent(scope, "EDIT_SAVE")):
            return self._unknown(scope, "native geometry edit was not claimed")
        original = self._runner.lookup_save(scope)
        if original is None:
            return self._unknown(scope, "original save is unconfirmed")
        saved = self._verify_save(registration, plan, scope, original)
        return self._detach(job, request, scope, saved)

    def analysis_evidence(
        self, geometry_op_id: str, phase: Literal["dc", "dc_op", "ac"]
    ) -> GeometryAnalysisEvidence:
        verified = self._retained(geometry_op_id)
        if verified is None:
            raise ValueError("geometry is not verified for analysis")
        return verified.analysis_evidence(geometry_op_id, phase)
