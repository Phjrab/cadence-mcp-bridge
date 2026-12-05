"""Run an enrolled single transient case and replay compact results by its exact operation ID."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, model_validator

from cadence_mcp_bridge.analysis_store import AnalysisStore
from cadence_mcp_bridge.errors import BridgeError
from cadence_mcp_bridge.native_service import (
    NativeOperationQuery,
    NativeOperationService,
    NativeOperationSubmission,
)
from cadence_mcp_bridge.prelayout_operator import ContextPin
from cadence_mcp_bridge.prelayout_retained import ReportLeaf
from cadence_mcp_bridge.prelayout_workflow_evidence import document, leaf_bytes
from cadence_mcp_bridge.research_generation_provider import registered_research_generation
from cadence_mcp_bridge.research_generation_service import ResearchGenerationQuery
from cadence_mcp_bridge.research_measurements import _read_op_artifact
from cadence_mcp_bridge.research_tran_vector import TranVectorPlan, measure_vector, render_reader
from cadence_mcp_bridge.research_transient import ResearchTransientQuery, evaluate_verified_result
from cadence_mcp_bridge.result_reports import make_report
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel, canonical_digest


class GenerationStage(VariableModel):
    context: ContextPin
    registration: ReportLeaf
    enrollment_directory: Path
    query: ResearchGenerationQuery


class TranCase(VariableModel):
    schema_version: Literal[1] = 1
    generation: GenerationStage | None = None
    context: ContextPin
    runtime_manifest: ReportLeaf
    compiled_registration: ReportLeaf
    submission: NativeOperationSubmission
    source_tree_sha256: Digest
    static_statements_sha256: Digest
    measurements: tuple[ResearchTransientQuery, ...] = Field(default=(), max_length=12)
    deadline_seconds: int = Field(default=180, ge=1, le=1800)

    @model_validator(mode="after")
    def distinct_operations(self) -> TranCase:
        if self.generation and self.generation.query.operation_id == self.submission.operation_id:
            raise ValueError("generation and analysis require distinct operation IDs")
        for query in self.measurements:
            if (query.operation_id, query.expected_plan_sha256) != (
                self.submission.operation_id,
                self.submission.expected_plan_sha256,
            ):
                raise ValueError("measurement belongs to another operation")
        return self


class TranJournal:
    """One atomic phase claim per ID. A missing reply is reconciled by the original service."""

    def __init__(self, path: Path, case: TranCase):
        self.bind(path, case.submission.operation_id, canonical_digest(case))

    def bind(self, path: Path, operation: str, identity: str) -> None:
        self.store = AnalysisStore(path)
        self.identity = identity
        self.op = operation
        with self.store.connection(create=True) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS paper_tran_cases("
                "op TEXT PRIMARY KEY, identity TEXT NOT NULL, "
                "result TEXT, original TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS paper_tran_claims(op TEXT NOT NULL, "
                "phase TEXT NOT NULL, PRIMARY KEY(op,phase))"
            )
            db.execute(
                "INSERT OR IGNORE INTO paper_tran_cases(op,identity) VALUES(?,?)",
                (self.op, self.identity),
            )
            if (
                db.execute(
                    "SELECT identity FROM paper_tran_cases WHERE op=?", (self.op,)
                ).fetchone()[0]
                != self.identity
            ):
                raise ValueError("operation ID belongs to a different transient recipe")

    def claimed(self, phase: str) -> bool:
        with self.store.connection(create=False, read_only=True) as db:
            return (
                db.execute(
                    "SELECT 1 FROM paper_tran_claims WHERE op=? AND phase=?", (self.op, phase)
                ).fetchone()
                is not None
            )

    def claim(self, phase: str) -> bool:
        with self.store.connection(create=False) as db:
            return (
                db.execute(
                    "INSERT OR IGNORE INTO paper_tran_claims(op, phase) VALUES(?,?)",
                    (self.op, phase),
                ).rowcount
                == 1
            )

    def result(self) -> dict[str, Any] | None:
        with self.store.connection(create=False, read_only=True) as db:
            row = db.execute(
                "SELECT result FROM paper_tran_cases WHERE op=?", (self.op,)
            ).fetchone()
        return json.loads(row[0]) if row[0] else None

    def finish(self, result: dict[str, Any], original: dict[str, object]) -> dict[str, Any]:
        body = json.dumps(
            original, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":")
        )
        if len(body.encode()) > 2 << 20:
            raise ValueError("native original result exceeds receipt limit")
        terminal = {**result, "original_result_sha256": hashlib.sha256(body.encode()).hexdigest()}
        with self.store.connection(create=False) as db:
            db.execute(
                "UPDATE paper_tran_cases SET result=?, original=? WHERE op=? AND result IS NULL",
                (json.dumps(terminal), body, self.op),
            )
        saved = self.result()
        if saved != terminal:
            raise ValueError("a conflicting transient terminal already exists")
        return terminal


def _route(case: TranCase) -> dict[str, Any]:
    ctx = case.context.resolve()
    manifest = document(case.runtime_manifest)
    if (
        ctx.binding.runner_sha256 != case.runtime_manifest.sha256
        or manifest["registration_sha256"] != case.compiled_registration.sha256
    ):
        raise ValueError("transient route differs from the enrolled runtime")
    routes = document(case.compiled_registration)["routes"]
    request = case.submission.request
    match = [
        r
        for r in routes
        if (r["design_id"], r["analysis_id"]) == (request.design_id, request.analysis_id)
    ]
    if len(match) != 1:
        raise ValueError("exactly one registered transient case required")
    route: dict[str, Any] = match[0]
    if (
        route["analysis"],
        route["ade"]["source_tree_sha256"],
        route["ade"]["static_statements_sha256"],
    ) != ("tran", case.source_tree_sha256, case.static_statements_sha256):
        raise ValueError("registered analysis or physical/electrical identity differs")
    return route


async def run_case(
    case: TranCase, journal: TranJournal, *, execute: bool, poll_until: float | None = None
) -> dict[str, Any]:
    if previous := journal.result():
        return dict(previous, cache_hit=True)
    route = _route(case)
    if route.get("reader", {}).get("schema_version") == 4 and case.measurements:
        raise ValueError("full waveform queries require a dense reader or a separate PSF read")
    if stage := case.generation:
        service = registered_research_generation(
            stage.context.resolve(), leaf_bytes(stage.registration), stage.enrollment_directory
        )
        state = service.status(stage.query)
        if state.status == "NOT_SUBMITTED" and execute and journal.claim("generation"):
            state = service.submit(stage.query)
        if state.status != "VERIFIED":
            return {
                "stage": "generation",
                "status": state.status,
                "operation_id": stage.query.operation_id,
            }
        handoff = service.registration_handoff(stage.query)
        if (handoff.bench_cell, handoff.bench_tree_sha256, handoff.static_statements_sha256) != (
            route["source_cell"],
            case.source_tree_sha256,
            case.static_statements_sha256,
        ):
            raise ValueError(
                "saved/reopened generated source does not match the registered analysis"
            )
    sub = case.submission
    query = NativeOperationQuery(
        operation_id=sub.operation_id, expected_plan_sha256=sub.expected_plan_sha256
    )
    native = NativeOperationService(case.context.resolve())
    if execute and not journal.claimed("simulation"):
        plan = await native.plan(sub.request)
        if plan.plan_sha256 != query.expected_plan_sha256 or plan.plan.analysis != "tran":
            raise ValueError("stock plan differs from authorized transient submission")
        state_native = await native.observe(
            query, sub.request if journal.claim("simulation") else None
        )
    else:
        state_native = await native.observe(query)
    until = time.monotonic() + case.deadline_seconds
    if poll_until is not None:
        until = min(until, poll_until)
    interval = 0.5
    while (
        state_native.progress.phase
        not in ("SUCCEEDED", "FAILED", "CANCELLED", "EXTRACTION_FAILED", "UNKNOWN_OUTCOME")
        and time.monotonic() < until
    ):
        await asyncio.sleep(min(interval, max(0, until - time.monotonic())))
        state_native = await native.observe(query)
        interval = min(interval * 2, 15)
    if state_native.progress.phase != "SUCCEEDED":
        return {
            "stage": "simulation",
            "status": state_native.progress.phase,
            "operation_id": sub.operation_id,
        }
    durable = AnalysisStore(native.context.binding.analysis_journal).operation(sub.operation_id)
    if (
        durable.plan.plan_sha256 != query.expected_plan_sha256
        or durable.progress != state_native.progress
    ):
        raise ValueError("retained durable event and original transient differ")
    observed, result = await native.provider.analog_result(sub.operation_id, durable.plan)
    observed.check(durable)
    if observed.progress != durable.progress:
        raise ValueError("measurement retrieval changed terminal progress")
    report = make_report(durable, result)
    measurements = [
        evaluate_verified_result(q, durable, result, report)["measurements"]
        for q in case.measurements
    ]
    body = {
        "status": "SUCCEEDED",
        "operation_id": sub.operation_id,
        "plan_sha256": query.expected_plan_sha256,
        "recipe_sha256": canonical_digest(case),
        "execution_input_sha256": report.execution_input_sha256,
        "terminal_receipt_sha256": durable.progress.provider_receipt_sha256,
        "metric_scope": "ALL_REGISTERED_SAVED_SAMPLES",
        "measurements": measurements,
        "metrics": [x.model_dump(mode="json") for x in report.metrics],
    }
    return dict(journal.finish(body, result), cache_hit=False)


def run_cli(args: argparse.Namespace) -> int:
    try:
        if args.tran_action in ("workflow", "workflow-schema"):
            from cadence_mcp_bridge.paper_tran_workflow import workflow_cli

            return workflow_cli(args)
        if args.tran_action in ("bit-reader", "bits"):
            from cadence_mcp_bridge.paper_clock_bits import (
                FRAME_BYTES,
                ClockBitPlan,
                read_clock_bits,
                render_clock_reader,
            )

            bit_plan = ClockBitPlan.model_validate_json(
                _read_op_artifact(args.plan.absolute(), args.sha256, limit=1 << 20)
            )
            if args.tran_action == "bits":
                frame = _read_op_artifact(
                    args.frame.absolute(), args.frame_sha256, limit=FRAME_BYTES
                )
                result = read_clock_bits(bit_plan, frame, args.frame_sha256)
                print(json.dumps(result, allow_nan=False))
            else:
                program = render_clock_reader(bit_plan).encode("ascii")
                with args.output.open("xb") as output_file:
                    output_file.write(program)
                print(json.dumps({"reader_sha256": hashlib.sha256(program).hexdigest()}))
            return 0
        if args.tran_action in ("registry", "registry-schema"):
            from cadence_mcp_bridge.paper_tran_registry import TranRegistryGroup, compile_tran_group

            if args.tran_action == "registry-schema":
                print(json.dumps(TranRegistryGroup.model_json_schema()))
                return 0
            group = TranRegistryGroup.model_validate_json(
                _read_op_artifact(args.group.absolute(), args.sha256, limit=1 << 20)
            )
            print(json.dumps(compile_tran_group(group, args.output), allow_nan=False))
            return 0
        if args.tran_action == "run":
            case = TranCase.model_validate_json(
                _read_op_artifact(args.recipe.absolute(), args.sha256, limit=1 << 20)
            )
            output = asyncio.run(
                run_case(case, TranJournal(args.journal.absolute(), case), execute=args.execute)
            )
            if (
                args.if_result_sha256
                and output.get("cache_hit") is True
                and args.if_result_sha256 == output["original_result_sha256"]
            ):
                output = {
                    "status": "UNCHANGED",
                    "operation_id": case.submission.operation_id,
                    "original_result_sha256": args.if_result_sha256,
                    "cache_hit": True,
                }
        else:
            plan = TranVectorPlan.model_validate_json(
                _read_op_artifact(args.plan.absolute(), args.sha256, limit=1 << 20)
            )
            if args.tran_action == "reader":
                data = render_reader(plan).encode("ascii")
                with args.output.open("xb") as target:
                    target.write(data)
                output = {
                    "status": "READER_PREPARED",
                    "program_sha256": hashlib.sha256(data).hexdigest(),
                    "new_simulations": 0,
                }
            else:
                query = ResearchTransientQuery.model_validate_json(
                    _read_op_artifact(args.query.absolute(), args.query_sha256, limit=1 << 20)
                )
                full = measure_vector(plan, query, args.wave.absolute(), args.wave_sha256)
                output = {
                    "status": "VECTOR_EVALUATED",
                    "source": full["source"],
                    "raw_sha256": full["raw_sha256"],
                    "samples": full["original_samples"],
                    "measurements": full["measurements"],
                    "new_simulations": 0,
                }
        print(json.dumps(output, allow_nan=False, separators=(",", ":")))
        success = ("SUCCEEDED", "UNCHANGED", "READER_PREPARED", "VECTOR_EVALUATED")
        return 0 if output.get("status") in success else 2
    except (ValueError, KeyError, OSError, BridgeError, sqlite3.Error) as exc:
        print(json.dumps({"status": "REJECTED", "reason": str(exc)}))
        return 2
