"""Run an isolated prelayout campaign client against an immutable local definition."""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from cadence_mcp_bridge.analysis_store import AnalysisStore
from cadence_mcp_bridge.candidate_cli import read_candidate_document
from cadence_mcp_bridge.errors import BridgeError
from cadence_mcp_bridge.prelayout_campaign import (
    CampaignBackend,
    CampaignInput,
    CampaignSupervisor,
    Checkpoint,
    stage_request,
)
from cadence_mcp_bridge.prelayout_fixture import HostFixture, PlanningBackend
from cadence_mcp_bridge.prelayout_metrics import CostMeter, response_size
from cadence_mcp_bridge.prelayout_search import SearchDefinition, SearchObservation, propose_round
from cadence_mcp_bridge.variable_contracts import canonical_digest


def summary(state: Checkpoint, known_revision: str | None = None) -> dict[str, Any]:
    revision = canonical_digest(state)
    if known_revision == revision:
        return {"campaign_id": state.inputs.campaign_id, "revision": revision, "changed": False}
    pending = state.pending
    latest = state.observations[-1] if state.observations else None
    baseline_values = {v.name: v.baseline for v in state.inputs.definition.variables}
    base = next(
        (
            row
            for row in state.inputs.retained
            if row.values == baseline_values and row.status == "COMPLETE"
        ),
        None,
    )
    op_keys = list(dict.fromkeys(v.op_key for v in state.inputs.definition.variables if v.op_key))[
        :8
    ]
    return {
        "campaign_id": state.inputs.campaign_id,
        "revision": revision,
        "mode": state.mode,
        "round": state.round_index,
        "closed_candidates": len(state.observations),
        "queued_candidates": len(state.queue),
        "retained_count": len(state.inputs.retained),
        "stop_reason": state.stopped,
        "detail": state.last_reason,
        "phase": state.phase,
        "pending_operation": pending.operation_id if pending else None,
        "next_candidate": state.queue[0].candidate_id if state.queue else None,
        "next_hypothesis_sha256": (
            state.hypothesis_pins.get(state.queue[0].candidate_id)
            if state.queue and state.hypothesis_pins
            else None
        ),
        "analysis_slots_claimed": state.attempts_claimed,
        "last_observation": (
            {
                "candidate_id": latest.candidate_id,
                "status": latest.status,
                "metrics": latest.metrics,
                "reference_candidate": base.candidate_id if base else None,
                "delta_from_reference": (
                    {
                        key: value - base.metrics[key]
                        for key, value in latest.metrics.items()
                        if key in base.metrics
                    }
                    if base and latest.conditions_sha256 == base.conditions_sha256
                    else {}
                ),
                "operating_points": {key: latest.op[key] for key in op_keys if key in latest.op},
                "disposition": state.decisions[-1].observed if state.decisions else None,
                "artifact_sha256": latest.artifact_sha256,
            }
            if latest
            else None
        ),
    }


def drive(supervisor: CampaignSupervisor, campaign_id: str, *, steps: int = 100) -> Checkpoint:
    state = supervisor.read(campaign_id)
    for _ in range(steps):
        if state.stopped:
            break
        updated = supervisor.advance(campaign_id)
        # A durable job may be running. Return control with its ID, never poll in a tight loop.
        if updated == state or updated.pending is not None:
            return updated
        state = updated
    return state


def run_until_terminal(
    supervisor: CampaignSupervisor, campaign_id: str, sleep: Callable[[float], None] = time.sleep
) -> Checkpoint:
    """Wait for known running jobs in the CLI, without spending another admission."""
    delay = 1.0
    previous_id = None
    while True:
        try:
            state = drive(supervisor, campaign_id)
        except (TimeoutError, ConnectionError):
            state = supervisor.read(campaign_id)
            if state.pending is None:
                raise
            reason = "transport_interrupted_after_claim"
        else:
            if (
                state.pending is None
                or not state.pending_result
                or state.pending_result.status != "PENDING"
            ):
                return state
            reason = "awaiting_original_job"
        remaining = state.started + state.inputs.deadline_seconds - supervisor.clock()
        if remaining <= 0:
            return state
        assert state.pending is not None
        if previous_id != state.pending.operation_id:
            delay = 1.0
            previous_id = state.pending.operation_id
        supervisor.meter.retry_reasons[reason] += 1
        sleep(min(delay, remaining))
        delay = min(30.0, delay * 2)


def prepare_geometry(args: argparse.Namespace, state: Checkpoint) -> dict[str, Any]:
    from hashlib import sha256

    from cadence_mcp_bridge.prelayout_native import (
        PrelayoutNativeRegistration,
        compile_search_candidate,
        render_prelayout_native_edits,
    )
    from cadence_mcp_bridge.schematic_plan import RevisionBinding

    if not state.queue or not args.native_registration or not args.owned_child:
        raise ValueError("geometry preparation requires a planned point, registration and child")
    if state.mode == "host_fixture":
        raise ValueError("synthetic fixture cannot prepare native geometry")
    path, pin = args.native_registration
    registration = PrelayoutNativeRegistration.model_validate_json(
        read_candidate_document(Path(path), expected_sha256=pin)
    )
    path, pin = args.owned_child
    child = RevisionBinding.model_validate_json(
        read_candidate_document(Path(path), expected_sha256=pin)
    )
    plan = compile_search_candidate(registration, child, state.inputs.definition, state.queue[0])
    program = render_prelayout_native_edits(registration, plan)
    return {
        "campaign_id": state.inputs.campaign_id,
        "candidate_id": state.queue[0].candidate_id,
        "hypothesis_sha256": stage_request(state).hypothesis_sha256,
        "plan": plan.model_dump(mode="json"),
        "plan_sha256": plan.plan_sha256,
        "program_sha256": sha256(program).hexdigest(),
        "program_bytes": len(program),
        "execution_authorized": False,
    }


def final_report(state: Checkpoint) -> dict[str, Any]:
    rows = (*state.inputs.retained, *state.observations)
    plan = propose_round(state.inputs.definition, rows)
    return {
        **summary(state),
        "frontier": plan.frontier,
        "results": [
            {
                "candidate_id": row.candidate_id,
                "round": row.round_index,
                "values": row.values,
                "metrics": row.metrics,
                "operating_points": row.op,
                "status": row.status,
                "artifact_sha256": row.artifact_sha256,
                "source_execution_ids": row.execution_ids,
            }
            for row in rows
        ],
        "decisions": [d.model_dump(mode="json") for d in state.decisions],
        "planned": [p.model_dump(mode="json") for p in state.queue],
        "stage_request": (
            stage_request(state).model_dump(mode="json")
            if state.queue and not state.stopped
            else None
        ),
        "pending_predecessors": state.pending.predecessors if state.pending else (),
    }


def _serve(supervisor: CampaignSupervisor, campaign_id: str) -> None:
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations

    server = MCPServer(name="cadence-prelayout", log_level="WARNING")
    read = ToolAnnotations(read_only_hint=True, open_world_hint=False)

    @server.tool(annotations=read, structured_output=True)
    def cadence_prelayout_status(known_revision: str | None = None) -> dict[str, Any]:
        """Read the selected campaign. An unchanged checkpoint returns only its reference."""
        return summary(supervisor.read(campaign_id), known_revision)

    @server.tool(structured_output=True)
    async def cadence_prelayout_advance() -> dict[str, Any]:
        """Advance the already configured local campaign up to its next decision or wait."""
        import asyncio

        from cadence_mcp_bridge.prelayout_timing import trace_fixed_calls

        current = CampaignSupervisor(supervisor.store, supervisor.backend, supervisor.clock)
        with trace_fixed_calls(current.meter) as trace, current.meter.phase("orchestration"):
            state = await asyncio.to_thread(drive, current, campaign_id)
        return {**summary(state), "cost": current.meter.snapshot(), "transport": trace.snapshot()}

    server.run("stdio")


def run_cli(args: argparse.Namespace) -> int:
    meter = CostMeter()
    transport_cost = {}
    try:
        with meter.phase("source"):
            data = read_candidate_document(args.definition)
            definition = SearchDefinition.model_validate_json(data)
            backend: CampaignBackend
            seeds: tuple[SearchObservation, ...]
            if args.host_fixture:
                backend = HostFixture(definition)
                seeds = (backend.seed(),)
            else:
                backend = PlanningBackend()
                seeds = TypeAdapter(tuple[SearchObservation, ...]).validate_json(
                    read_candidate_document(args.retained)
                )
        inputs = CampaignInput(
            campaign_id=args.campaign_id,
            definition=definition,
            retained=seeds,
            spectre_ceiling=args.spectre_ceiling,
            deadline_seconds=args.deadline_seconds,
            op_units=dict(getattr(args, "op_unit", ()) or ()),
        )
        store = AnalysisStore(args.journal)
        if args.native_catalog and args.host_fixture:
            raise ValueError("host fixture cannot use a native catalog")
        native_backend = None
        if args.native_catalog:
            from cadence_mcp_bridge.prelayout_operator import operator_backend

            path, pin = args.native_catalog
            native_backend, catalog = operator_backend(Path(path), pin, inputs, store)
            backend = native_backend
        supervisor = CampaignSupervisor(store, backend, meter=meter)
        if args.action == "init":
            with meter.phase("plan"):
                state = supervisor.create(inputs)
        else:
            state = supervisor.read(inputs.campaign_id)
            if state.inputs != inputs:
                raise ValueError("resume requires original inputs, limits and mode")
            if args.action == "enroll":
                from cadence_mcp_bridge.prelayout_operator import enroll_next

                if native_backend is None or not state.queue or state.stopped or state.pending:
                    raise ValueError(
                        "enroll requires an untouched planned stage and a native catalog"
                    )
                enroll_next(native_backend, catalog, stage_request(state))
            if args.action == "serve":
                _serve(supervisor, inputs.campaign_id)
                return 0
            if args.action in ("run", "advance", "resume-geometry"):
                from cadence_mcp_bridge.prelayout_timing import trace_fixed_calls

                with trace_fixed_calls(meter) as trace, meter.phase("orchestration"):
                    if args.action == "resume-geometry":
                        from cadence_mcp_bridge.prelayout_operator import resume_geometry

                        if (
                            native_backend is None
                            or not state.pending
                            or state.pending.phase != "geometry"
                        ):
                            raise ValueError("geometry recovery needs its pending native stage")
                        resume_geometry(native_backend, catalog, state.pending)
                    if args.action == "run":
                        state = run_until_terminal(supervisor, inputs.campaign_id)
                    else:
                        state = drive(supervisor, inputs.campaign_id, steps=1)
                transport_cost = {"transport": trace.snapshot()}
        with meter.phase("report"):
            if args.action == "prepare-geometry":
                payload = prepare_geometry(args, state)
            elif args.action == "hypothesis":
                if not state.queue or state.hypothesis_pins is None:
                    raise ValueError("no prospective hypothesis for a queued candidate")
                card = supervisor.hypotheses(state, state.queue[0].candidate_id)[0]
                payload = {
                    "hypothesis_sha256": canonical_digest(card),
                    "hypothesis": card.model_dump(mode="json"),
                }
            elif args.action == "report":
                payload = final_report(state)
                payload["hypotheses"] = [
                    c.model_dump(mode="json") for c in supervisor.hypotheses(state)
                ]
            else:
                payload = summary(state)
            size = response_size(payload)
        print(
            json.dumps(
                {**payload, **transport_cost, "cost": meter.snapshot(), "payload_size": size},
                ensure_ascii=True,
                allow_nan=False,
            )
        )
        return 0
    except (OSError, ValueError, BridgeError) as error:
        print(str(error), file=sys.stderr)
        return 2
