"""Checkpointed finite geometry search. Only a registered backend can spend resources."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from hashlib import sha256
from typing import Annotated, Any, Literal, Protocol
from uuid import UUID

from pydantic import Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from cadence_mcp_bridge.analysis_store import MAX_RECORDS, AnalysisStore
from cadence_mcp_bridge.errors import ConfigurationError, InvalidInputError
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.prelayout_hypothesis import (
    CandidateHypothesis,
    OutcomeAssessment,
    VerifiedSizingEvidence,
    assess_outcome,
    make_hypothesis,
    verify_hypothesis,
)
from cadence_mcp_bridge.prelayout_metrics import CostMeter
from cadence_mcp_bridge.prelayout_search import (
    SearchDefinition,
    SearchObservation,
    SearchProposal,
    dc_screen,
    propose_round,
)
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel, canonical_digest

Stage = Literal["geometry", "dc_op", "ac"]
Mode = Literal["host_fixture", "registered_native", "plan_only"]
Values = dict[str, Annotated[float, Field(allow_inf_nan=False)]]
CARD_TABLE = (
    "CREATE TABLE IF NOT EXISTS prelayout_hypothesis_v1 "
    "(campaign TEXT, candidate TEXT, document TEXT NOT NULL, PRIMARY KEY(campaign,candidate))"
)


class CampaignInput(VariableModel):
    campaign_id: OperationId
    definition: SearchDefinition
    retained: tuple[SearchObservation, ...] = Field(default=(), max_length=16)
    spectre_ceiling: int = Field(default=32, ge=0, le=32)
    deadline_seconds: int = Field(default=3600, ge=1, le=3600)
    op_units: dict[str, Annotated[str, Field(min_length=1, max_length=32)]] = Field(
        default_factory=dict, max_length=64
    )

    @model_serializer(mode="wrap")
    def original_policy(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        doc: dict[str, Any] = handler(self)
        if not self.op_units:
            doc.pop("op_units", None)
        return doc

    @model_validator(mode="after")
    def historical_only(self) -> CampaignInput:
        if any(row.round_index != 0 for row in self.retained):
            raise ValueError("initial observations must be retained history")
        return self


class StageRequest(VariableModel):
    operation_id: OperationId
    campaign_id: OperationId
    definition_sha256: Digest
    conditions_sha256: Digest
    candidate: SearchProposal
    phase: Stage
    predecessors: tuple[Digest, ...]
    hypothesis_sha256: Digest | None = None

    @model_serializer(mode="wrap")
    def original_wire(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        doc: dict[str, Any] = handler(self)
        if self.hypothesis_sha256 is None:
            doc.pop("hypothesis_sha256", None)
        return doc


class StageResult(VariableModel):
    operation_id: OperationId
    request_sha256: Digest
    status: Literal["PENDING", "UNKNOWN", "SUCCEEDED", "CANDIDATE_FAILED", "EXTRACTION_FAILED"]
    artifact_sha256: Digest | None = None
    source_execution_id: OperationId | None = None
    verified_geometry: VerifiedSizingEvidence | None = None
    metrics: Values = Field(default_factory=dict, max_length=64)
    op: Values = Field(default_factory=dict, max_length=448)
    reason: str = Field(default="", max_length=512)

    @model_serializer(mode="wrap")
    def retain_existing_receipt(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        doc: dict[str, Any] = handler(self)
        if self.verified_geometry is None:
            doc.pop("verified_geometry", None)
        return doc

    @model_validator(mode="after")
    def terminal_evidence(self) -> StageResult:
        if (
            self.status in ("SUCCEEDED", "CANDIDATE_FAILED", "EXTRACTION_FAILED")
            and not self.artifact_sha256
        ):
            raise ValueError("terminal result requires its authenticated artifact")
        return self


class CampaignBackend(Protocol):
    """Bound by the local operator. lookups must never dispatch or reserve."""

    mode: Mode
    binding_sha256: str

    def available(self, request: StageRequest) -> bool: ...
    def submit(self, request: StageRequest) -> StageResult: ...
    def lookup(self, request: StageRequest) -> StageResult: ...


class Decision(VariableModel):
    proposal: SearchProposal
    operations: tuple[OperationId, ...]
    artifacts: tuple[Digest, ...]
    observed: str
    outcome: OutcomeAssessment | None = None


class Checkpoint(VariableModel):
    inputs: CampaignInput
    binding_sha256: Digest
    mode: Mode
    started: float
    observations: tuple[SearchObservation, ...] = ()
    queue: tuple[SearchProposal, ...] = ()
    round_index: int = 0
    phase: Stage = "geometry"
    receipts: tuple[StageResult, ...] = ()
    pending: StageRequest | None = None
    pending_result: StageResult | None = None
    attempts_claimed: int = 0
    stopped: str | None = None
    last_reason: str | None = None
    decisions: tuple[Decision, ...] = ()
    # Historical pending requests retain their original wire and lookup IDs.
    hypothesis_pins: dict[str, Digest] | None = None


def stage_request(checkpoint: Checkpoint) -> StageRequest:
    candidate = checkpoint.queue[0]
    # Stable opaque IDs in the existing native operation UUID format.
    key = f"{checkpoint.inputs.campaign_id}/{candidate.candidate_id}/{checkpoint.phase}"
    return StageRequest(
        operation_id=str(UUID(bytes=sha256(key.encode()).digest()[:16], version=4)),
        campaign_id=checkpoint.inputs.campaign_id,
        definition_sha256=canonical_digest(checkpoint.inputs.definition),
        conditions_sha256=checkpoint.inputs.definition.conditions_sha256,
        candidate=candidate,
        phase=checkpoint.phase,
        predecessors=tuple(r.artifact_sha256 for r in checkpoint.receipts if r.artifact_sha256),
        hypothesis_sha256=(
            checkpoint.hypothesis_pins[candidate.candidate_id]
            if checkpoint.hypothesis_pins is not None
            else None
        ),
    )


class CampaignSupervisor:
    def __init__(
        self,
        store: AnalysisStore,
        backend: CampaignBackend,
        clock: Callable[[], float] = time.time,
        meter: CostMeter | None = None,
    ) -> None:
        self.store = store
        self.backend = backend
        self.clock = clock
        self.meter = meter if meter is not None else CostMeter()

    def create(self, inputs: CampaignInput) -> Checkpoint:
        propose_round(inputs.definition, inputs.retained)
        initial = Checkpoint(
            inputs=inputs,
            binding_sha256=self.backend.binding_sha256,
            mode=self.backend.mode,
            started=self.clock(),
            hypothesis_pins={},
        )
        with self.store.connection(create=True) as db:
            self.store._lifecycle_capacity(db)
            db.execute(
                "CREATE TABLE IF NOT EXISTS prelayout_search_v1 "
                "(id TEXT PRIMARY KEY, document TEXT NOT NULL)"
            )
            db.execute(CARD_TABLE)
            row = db.execute(
                "SELECT document FROM prelayout_search_v1 WHERE id=?", (inputs.campaign_id,)
            ).fetchone()
            if row is not None:
                existing = Checkpoint.model_validate_json(row[0])
                self._bound(existing)
                if existing.inputs != inputs:
                    raise InvalidInputError("campaign ID already binds different inputs")
                return existing
            if db.execute("SELECT COUNT(*) FROM prelayout_search_v1").fetchone()[0] >= MAX_RECORDS:
                raise ConfigurationError("campaign journal is full")
            db.execute(
                "INSERT INTO prelayout_search_v1 VALUES (?,?)",
                (inputs.campaign_id, self._encode(initial)),
            )
        return initial

    def _bound(self, state: Checkpoint) -> None:
        if state.mode != self.backend.mode or state.binding_sha256 != self.backend.binding_sha256:
            raise InvalidInputError("campaign backend changed")

    @staticmethod
    def _encode(state: Checkpoint) -> str:
        raw = state.model_dump_json()
        if len(raw.encode()) > 1024 * 1024:
            raise ConfigurationError("campaign checkpoint exceeds limit")
        return raw

    def read(self, campaign_id: str) -> Checkpoint:
        with self.store.connection(create=False, read_only=True) as db:
            row = db.execute(
                "SELECT document FROM prelayout_search_v1 WHERE id=?", (campaign_id,)
            ).fetchone()
            if row is None:
                raise InvalidInputError("unknown campaign")
            state = Checkpoint.model_validate_json(row[0])
            if state.hypothesis_pins is None:
                has_table = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='prelayout_hypothesis_v1'"
                ).fetchone()
                if (
                    has_table
                    and db.execute(
                        "SELECT 1 FROM prelayout_hypothesis_v1 WHERE campaign=? LIMIT 1",
                        (campaign_id,),
                    ).fetchone()
                ):
                    raise InvalidInputError("campaign lost its original hypothesis pins")
        if state.inputs.campaign_id != campaign_id:
            raise InvalidInputError("campaign identity mismatch")
        self._bound(state)
        if state.queue and state.hypothesis_pins is not None:
            card = self.hypotheses(state, state.queue[0].candidate_id)[0]
            parent = next(
                (
                    row
                    for row in (*state.inputs.retained, *state.observations)
                    if row.candidate_id == card.parent.candidate_id
                ),
                None,
            )
            if (
                parent is None
                or state.mode != card.evidence_mode
                or (state.pending and state.pending != stage_request(state))
            ):
                raise InvalidInputError("planned stage differs from its sealed hypothesis")
            verify_hypothesis(card, campaign_id, state.inputs.definition, state.queue[0], parent)
        return state

    def hypotheses(
        self, state: Checkpoint, candidate: str | None = None
    ) -> tuple[CandidateHypothesis, ...]:
        if state.hypothesis_pins is None:
            return ()
        pins = (
            state.hypothesis_pins
            if candidate is None
            else {candidate: state.hypothesis_pins.get(candidate)}
        )
        with self.store.connection(create=False, read_only=True) as db:
            rows = db.execute(
                "SELECT candidate,document FROM prelayout_hypothesis_v1 WHERE campaign=?"
                + (" AND candidate=?" if candidate is not None else "")
                + " ORDER BY rowid",
                (state.inputs.campaign_id, candidate)
                if candidate is not None
                else (state.inputs.campaign_id,),
            ).fetchall()
        cards = tuple(CandidateHypothesis.model_validate_json(doc) for _, doc in rows)
        if set(pins) != {c.candidate_id for c in cards} or any(
            c.campaign_id != state.inputs.campaign_id or canonical_digest(c) != pins[c.candidate_id]
            for c in cards
        ):
            raise InvalidInputError("missing or altered pre-execution hypothesis")
        return cards

    def _replace(
        self, old: Checkpoint, new: Checkpoint, cards: tuple[CandidateHypothesis, ...] = ()
    ) -> bool:
        with self.store.connection(create=False) as db:
            self.store._lifecycle_capacity(db)
            key = old.inputs.campaign_id
            current = db.execute(
                "SELECT document FROM prelayout_search_v1 WHERE id=?", (key,)
            ).fetchone()
            if current is None or Checkpoint.model_validate_json(current[0]) != old:
                return False
            if cards:
                db.execute(CARD_TABLE)
                db.executemany(
                    "INSERT INTO prelayout_hypothesis_v1 VALUES (?,?,?)",
                    [(old.inputs.campaign_id, c.candidate_id, c.model_dump_json()) for c in cards],
                )
            db.execute(
                "UPDATE prelayout_search_v1 SET document=? WHERE id=?", (self._encode(new), key)
            )
            return True

    def _finish(self, state: Checkpoint, result: StageResult) -> Checkpoint:
        request = state.pending
        if request is None or (result.operation_id, result.request_sha256) != (
            request.operation_id,
            canonical_digest(request),
        ):
            raise InvalidInputError("stage result does not belong to pending request")
        if result.status in ("PENDING", "UNKNOWN", "EXTRACTION_FAILED"):
            return state.model_copy(
                update={"pending_result": result, "last_reason": result.reason or result.status}
            )
        receipts = (*state.receipts, result)
        patch: dict[str, object] = {
            "pending": None,
            "pending_result": None,
            "last_reason": None,
            "receipts": receipts,
        }
        status: Literal["COMPLETE", "DC_REJECTED", "CANDIDATE_FAILED"] = "COMPLETE"
        reason = result.reason
        if result.status == "CANDIDATE_FAILED":
            status = "CANDIDATE_FAILED"
        elif request.phase == "geometry":
            patch["phase"] = "dc_op"
            return state.model_copy(update=patch)
        elif request.phase == "dc_op":
            causes = dc_screen(state.inputs.definition, result.metrics, result.op)
            missing = [cause for cause in causes if cause.startswith("missing-")]
            if missing:
                return state.model_copy(
                    update={
                        "pending_result": result,
                        "last_reason": "missing retained DC/OP: " + ", ".join(missing),
                    }
                )
            if not causes:
                patch["phase"] = "ac"
                return state.model_copy(update=patch)
            status, reason = "DC_REJECTED", ", ".join(causes)
        elif request.phase == "ac":
            missing = [
                metric.name
                for metric in state.inputs.definition.metrics
                if metric.phase == "ac" and metric.name not in result.metrics
            ]
            if missing:
                return state.model_copy(
                    update={
                        "pending_result": result,
                        "last_reason": "missing retained AC: " + ", ".join(missing),
                    }
                )
        metrics: dict[str, float] = {}
        op: dict[str, float] = {}
        for receipt in receipts:
            for target, addition in ((metrics, receipt.metrics), (op, receipt.op)):
                if any(k in target and target[k] != v for k, v in addition.items()):
                    raise InvalidInputError("inconsistent measurement in stage results")
                target.update(addition)
        proof = sha256(json.dumps([r.artifact_sha256 for r in receipts]).encode()).hexdigest()
        observation = SearchObservation(
            candidate_id=request.candidate.candidate_id,
            round_index=state.round_index,
            values=request.candidate.values,
            conditions_sha256=request.conditions_sha256,
            status=status,
            artifact_sha256=proof,
            metrics=metrics,
            op=op,
            execution_ids=tuple(r.source_execution_id or r.operation_id for r in receipts),
        )
        decision = Decision(
            proposal=request.candidate,
            operations=tuple(r.operation_id for r in receipts),
            artifacts=tuple(r.artifact_sha256 for r in receipts if r.artifact_sha256),
            observed=reason or status,
            outcome=(
                assess_outcome(
                    self.hypotheses(state, request.candidate.candidate_id)[0],
                    observation,
                    receipts[0].artifact_sha256 if receipts[0].status == "SUCCEEDED" else None,
                    receipts[0].verified_geometry,
                )
                if state.hypothesis_pins is not None
                else None
            ),
        )
        return state.model_copy(
            update={
                **patch,
                "observations": (*state.observations, observation),
                "decisions": (*state.decisions, decision),
                "queue": state.queue[1:],
                "receipts": (),
                "phase": "geometry",
                "last_reason": reason or None,
            }
        )

    def advance(self, campaign_id: str) -> Checkpoint:
        """Claim at most one externally effective stage. On lost replies only look up that ID."""
        state = self.read(campaign_id)
        cards: tuple[CandidateHypothesis, ...] = ()
        if state.stopped:
            return state
        if state.pending is not None:
            with self.meter.phase("lookup"):
                new = self._finish(state, self.backend.lookup(state.pending))
        elif self.clock() - state.started >= state.inputs.deadline_seconds:
            new = state.model_copy(update={"stopped": "deadline"})
        elif not state.queue:
            with self.meter.phase("plan"):
                planned = propose_round(
                    state.inputs.definition, (*state.inputs.retained, *state.observations)
                )
            pins = state.hypothesis_pins
            if planned.proposals:
                cards = tuple(
                    make_hypothesis(
                        campaign_id,
                        state.inputs.definition,
                        (*state.inputs.retained, *state.observations),
                        proposal,
                        planned.round_index,
                        self.clock(),
                        state.mode,
                        state.inputs.op_units,
                    )
                    for proposal in planned.proposals
                )
                pins = {**(pins or {}), **{c.candidate_id: canonical_digest(c) for c in cards}}
            new = state.model_copy(
                update={
                    "hypothesis_pins": pins,
                    "round_index": planned.round_index,
                    "queue": planned.proposals,
                    "stopped": planned.stop_reason,
                    "last_reason": None,
                }
            )
        else:
            request = stage_request(state)
            cost = int(request.phase in ("dc_op", "ac"))
            claimed = state.attempts_claimed + cost
            if claimed > state.inputs.spectre_ceiling:
                new = state.model_copy(update={"stopped": "spectre_budget"})
            elif not self.backend.available(request):
                new = state.model_copy(update={"last_reason": "stage_registration_unavailable"})
            else:
                new = state.model_copy(
                    update={"pending": request, "attempts_claimed": claimed, "last_reason": None}
                )
                if not self._replace(state, new):
                    return self.read(campaign_id)
                # The durable claim survives exceptions, parent exit and uncertain transport.
                state = new
                with self.meter.phase(request.phase):
                    new = self._finish(state, self.backend.submit(request))
        if state != new and not self._replace(state, new, cards):
            return self.read(campaign_id)
        return new
