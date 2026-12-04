"""Resume an enrolled transient and project its immutable results into a compact journal."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.paper_tran import TranCase, TranJournal, run_case
from cadence_mcp_bridge.paper_tran_trace import span, tracing
from cadence_mcp_bridge.prelayout_retained import ReportLeaf, leaf_bytes
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel, canonical_digest


class RegisteredTran(VariableModel):
    kind: Literal["registered-tran"]
    operation_id: OperationId
    plan_sha256: Digest
    recipe: ReportLeaf


class Acquisition(VariableModel):
    operation_id: OperationId
    plan_sha256: Digest
    execution_input_sha256: Digest
    measurement: ReportLeaf
    artifacts_directory: Path
    site_catalog_sha256: Digest | None = None


class AdcAcquisition(Acquisition):
    kind: Literal["adc-acquisition"]


class ClockedAcquisition(Acquisition):
    kind: Literal["clocked-acquisition"]


class IrregularAcquisition(Acquisition):
    kind: Literal["irregular-acquisition"]


class SampledTransient(Acquisition):
    kind: Literal["sampled-transient"]
    evaluator: Literal["paired-sc-charge"]
    deck: ReportLeaf
    reader: ReportLeaf


Case = Annotated[
    RegisteredTran | AdcAcquisition | ClockedAcquisition | IrregularAcquisition | SampledTransient,
    Field(discriminator="kind"),
]


class PaperWorkflow(VariableModel):
    schema_version: Literal[1]
    cases: tuple[Case, ...] = Field(min_length=1, max_length=8)
    wait_seconds: int = Field(default=7200, ge=0, le=7500)

    @model_validator(mode="after")
    def unique(self) -> PaperWorkflow:
        ids = [case.operation_id for case in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("each case must have a distinct native operation ID")
        return self


class WorkflowReceipt(TranJournal):
    def __init__(self, path: Path, namespace: str, identity: str):
        self.bind(path, namespace, identity)


def _encode(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _check_inputs(case: Acquisition) -> bool:
    from cadence_mcp_bridge.paper_adc_measurement import read_manifest, verify_inputs

    raw = leaf_bytes(case.measurement)
    if not case.artifacts_directory.is_absolute():
        raise ValueError("absolute artifact directory required")
    if isinstance(case, SampledTransient):
        from cadence_mcp_bridge.paper_sc_charge import verify_charge_plan

        criteria = json.loads(raw)
        verify_charge_plan(criteria)
        if (criteria["operation_id"], criteria["input_sha256"], case.deck.sha256) != (
            case.operation_id,
            case.execution_input_sha256,
            case.execution_input_sha256,
        ):
            raise ValueError("sampled transient operating point differs")
        leaf_bytes(case.deck)
        leaf_bytes(case.reader)
        return all(
            (case.artifacts_directory / "results" / name).is_file()
            for name in ("result.json", "custody.json", "wave.tsv")
        )
    if isinstance(case, IrregularAcquisition):
        from cadence_mcp_bridge.paper_irregular import verify_plan

        irregular = verify_plan(raw, case.artifacts_directory)
        if (
            str(irregular.operation_id),
            irregular.plan_sha256,
            irregular.execution_input_sha256,
        ) != (case.operation_id, case.plan_sha256, case.execution_input_sha256):
            raise ValueError("irregular capture identity differs")
        files = irregular.files
        return all(
            (case.artifacts_directory / p).is_file()
            for p in (files.result, files.waveform, files.custody)
        )
    from cadence_mcp_bridge.paper_adc_case import ClockedWaveManifest

    source = (
        ClockedWaveManifest.model_validate_json(raw)
        if isinstance(case, ClockedAcquisition)
        else read_manifest(case.measurement.path)
    )
    if (str(source.operation_id), source.plan_sha256, source.execution_input_sha256) != (
        case.operation_id,
        case.plan_sha256,
        case.execution_input_sha256,
    ):
        raise ValueError("measurement/source identity differs from the enrolled operation")
    verify_inputs(source, case.artifacts_directory)
    leaf_bytes(case.measurement)
    paths = (source.files.result, source.files.waveform, source.files.custody)
    return all((case.artifacts_directory / p).is_file() for p in paths)


def _project(case: Acquisition, journal: Path) -> dict[str, Any]:
    with span("project", case.operation_id):
        return _publish(case, journal)


def _publish(case: Acquisition, journal: Path) -> dict[str, Any]:
    from cadence_mcp_bridge.paper_adc_measurement import measure

    root = journal.with_suffix(".reports") / case.operation_id
    root.mkdir(parents=True, exist_ok=True)
    if any(p.is_symlink() or p.is_junction() for p in (root, *root.parents)):
        raise ValueError("linked measurement output root")
    destination = root / case.measurement.sha256
    # Publish only complete outputs. A crash before the SQLite commit can be repaired
    # by re-verifying the originals and comparing the deterministic compact report.
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        out = Path(tmp) / "derived"
        out.mkdir()
        if isinstance(case, SampledTransient):
            from cadence_mcp_bridge.paper_sc_charge import measure as measure_sc

            compact = measure_sc(
                leaf_bytes(case.measurement),
                case.artifacts_directory,
                case.operation_id,
                case.plan_sha256,
                case.execution_input_sha256,
                case.reader.sha256,
            )
        elif isinstance(case, IrregularAcquisition):
            from cadence_mcp_bridge.paper_irregular import measure_irregular

            compact = measure_irregular(leaf_bytes(case.measurement), case.artifacts_directory)
        elif isinstance(case, ClockedAcquisition):
            from cadence_mcp_bridge.paper_adc_measurement import measure_apertures

            compact = measure_apertures(leaf_bytes(case.measurement), case.artifacts_directory, out)
        else:
            compact = measure(case.measurement.path, case.artifacts_directory, out)
        leaf_bytes(case.measurement)
        for key in ("operation_id", "plan_sha256", "execution_input_sha256"):
            if compact.get(key) != getattr(case, key):
                raise ValueError("measurement returned a different native identity")
        encoded = _encode(compact)
        if len(encoded) > 65536:
            raise ValueError("compact measurement exceeds 64 KiB")
        with (out / "workflow-summary.json").open("xb") as stream:
            stream.write(encoded)
        try:
            os.rename(out, destination)
        except OSError:
            leaf_bytes(
                ReportLeaf(
                    path=destination / "workflow-summary.json",
                    sha256=hashlib.sha256(encoded).hexdigest(),
                )
            )
    return {
        "status": "SUCCEEDED",
        "operation_id": case.operation_id,
        "plan_sha256": case.plan_sha256,
        "measurement": compact,
        "report_directory": str(destination),
    }


def _acquire(
    case: Acquisition,
    journal: Path,
    *,
    execute: bool,
    observe: bool,
    wait: int,
    poll_until: float | None,
    first_poll: int,
    poll_cap: int,
    ready: bool | None,
) -> dict[str, Any]:
    if ready is None:
        ready = _check_inputs(case)
    if ready:
        return _project(case, journal)
    if not (execute or observe) or not case.site_catalog_sha256:
        return {
            "stage": "acquisition",
            "status": "AWAITING_NATIVE_EVIDENCE",
            "operation_id": case.operation_id,
        }
    from cadence_mcp_bridge.paper_tran_site import enrolled_site

    site = enrolled_site(case)
    claim = WorkflowReceipt(journal, "paper-native:" + case.operation_id, case.plan_sha256)
    submitted = False
    phase = site.status()
    if phase == "ABSENT":
        if claim.claimed("submit") or site.previously_attempted():
            return {
                "stage": "acquisition",
                "status": "UNKNOWN_OUTCOME",
                "operation_id": case.operation_id,
            }
        if not execute:
            return {
                "stage": "acquisition",
                "status": "NOT_SUBMITTED",
                "operation_id": case.operation_id,
            }
        site.confirmed()
        submitted = claim.claim("submit")
        phase = site.submit_once() if submitted else site.status()
    deadline = time.monotonic() + wait
    if poll_until is not None:
        deadline = min(deadline, poll_until)
    interval = first_poll if submitted else 2
    while (
        phase
        in {"CLAIMED", "PREPARED", "ACCEPTED", "ADMITTED", "DISPATCHED", "RUNNING", "EXTRACTING"}
        and time.monotonic() < deadline
    ):
        with span("poll_wait", case.operation_id):
            time.sleep(min(interval, max(0, deadline - time.monotonic())))
        phase = site.status()
        interval = min(interval * 2, poll_cap)
    if phase != "SUCCEEDED":
        return {"stage": "acquisition", "status": phase, "operation_id": case.operation_id}
    site.fetch()
    return _project(case, journal)


def evaluate(
    bundle: PaperWorkflow,
    journal: Path,
    *,
    execute: bool = False,
    observe: bool = False,
    if_result: str | None = None,
    wait_seconds: int | None = None,
    first_poll: int = 2,
    poll_cap: int = 60,
) -> dict[str, Any]:
    if wait_seconds is not None and not 0 <= wait_seconds <= 7500:
        raise ValueError("wait-seconds must be 0 to 7500")
    if not 2 <= first_poll <= 600 or not 2 <= poll_cap <= 60:
        raise ValueError("first poll must be 2 to 600 seconds and poll cap 2 to 60")
    poll_until = None if wait_seconds is None else time.monotonic() + wait_seconds
    identity = canonical_digest(bundle)
    whole = WorkflowReceipt(journal, "paper-workflow:" + identity, identity)
    if previous := whole.result():
        if if_result and if_result == previous["original_result_sha256"]:
            return {"status": "UNCHANGED", "original_result_sha256": if_result, "cache_hit": True}
        return {**previous, "cache_hit": True}
    recipes: dict[str, TranCase] = {}
    ready: bool | None = None
    for case in bundle.cases:
        if isinstance(case, Acquisition):
            with span("preflight", case.operation_id):
                present = _check_inputs(case)
                if len(bundle.cases) == 1:
                    ready = present
        else:
            source = TranCase.model_validate_json(leaf_bytes(case.recipe))
            if (source.submission.operation_id, source.submission.expected_plan_sha256) != (
                case.operation_id,
                case.plan_sha256,
            ):
                raise ValueError("workflow differs from the enrolled transient recipe")
            recipes[case.operation_id] = source
    cases: list[dict[str, Any]] = []
    for case in bundle.cases:
        key = canonical_digest(case)
        checkpoint = WorkflowReceipt(journal, "paper-measurement:" + key, key)
        value = checkpoint.result()
        if value is None:
            if isinstance(case, Acquisition):
                value = _acquire(
                    case,
                    journal,
                    execute=execute,
                    observe=observe,
                    wait=bundle.wait_seconds,
                    poll_until=poll_until,
                    first_poll=first_poll,
                    poll_cap=poll_cap,
                    ready=ready,
                )
            else:
                recipe = recipes[case.operation_id]
                stock = TranJournal(journal, recipe)
                if not (execute or observe) and stock.result() is None:
                    value = {
                        "stage": "simulation",
                        "status": "AWAITING_NATIVE_EVIDENCE",
                        "operation_id": case.operation_id,
                    }
                else:
                    with span("registered", case.operation_id):
                        value = asyncio.run(
                            run_case(recipe, stock, execute=execute, poll_until=poll_until)
                        )
                    value.pop("cache_hit", None)
            if value["status"] != "SUCCEEDED":
                return {**value, "completed_cases": len(cases), "cache_hit": False}
            value = checkpoint.finish(value, value)
        cases.append(value)
    body: dict[str, Any] = {"status": "SUCCEEDED", "workflow_sha256": identity, "cases": cases}
    if len(bundle.cases) == 2 and all(isinstance(c, AdcAcquisition) for c in bundle.cases):
        body["comparison"] = _adc_comparison(bundle, cases)
    return {**whole.finish(body, body), "cache_hit": False}


def _adc_comparison(bundle: PaperWorkflow, results: list[dict[str, Any]]) -> dict[str, Any]:
    from cadence_mcp_bridge.paper_adc_measurement import read_manifest

    left, right = [
        read_manifest(c.measurement.path) for c in bundle.cases if isinstance(c, AdcAcquisition)
    ]
    if (
        right.source_operation_id != left.operation_id
        or right.parent_revision_sha256 != left.execution_input_sha256
    ):
        return {
            "status": "NOT_COMPARABLE",
            "reason": "candidate does not identify this baseline as its parent",
        }
    if (
        left.qualification_offsets_fs,
        left.auxiliary_columns,
        left.acquisition,
        left.rtl,
        left.signals,
        left.compiler_sha256,
        left.vvp_sha256,
    ) != (
        right.qualification_offsets_fs,
        right.auxiliary_columns,
        right.acquisition,
        right.rtl,
        right.signals,
        right.compiler_sha256,
        right.vvp_sha256,
    ):
        return {
            "status": "NOT_COMPARABLE",
            "reason": "apertures, stimulus, RTL or spectral protocol differs",
        }
    before, after = (r["measurement"]["variants"] for r in results)
    rows = []
    for v in left.rtl:
        for a, b in zip(before[v.variant]["bands"], after[v.variant]["bands"], strict=True):
            if (a["window"], a["bandwidth_hz"]) != (b["window"], b["bandwidth_hz"]):
                raise ValueError("spectrum band differs from comparison recipe")
            deltas = {
                k: b[k] - a[k] if a[k] is not None and b[k] is not None else None
                for k in ("sinad_db", "enob_bits", "snr_db", "thd_dbc")
            }
            rows.append(
                {
                    "variant": v.variant,
                    "window": a["window"],
                    "bandwidth_hz": a["bandwidth_hz"],
                    "fft_count": v.fft_count,
                    "earliest_fir_input": after[v.variant]["earliest_fir_input"],
                    "candidate_minus_baseline": deltas,
                }
            )
    return {
        "status": "COMPARED",
        "baseline": str(left.operation_id),
        "candidate": str(right.operation_id),
        "bands": rows,
    }


def workflow_cli(args: argparse.Namespace) -> int:
    if args.tran_action == "workflow-schema":
        print(json.dumps(PaperWorkflow.model_json_schema()))
        return 0
    bundle = PaperWorkflow.model_validate_json(
        leaf_bytes(ReportLeaf(path=args.recipe.absolute(), sha256=args.sha256))
    )
    if args.execute and args.if_result_sha256:
        raise ValueError("digest observation cannot authorize execution")
    journal = args.journal.absolute()
    with tracing(journal, args.trace) as path, span("client") as timing:
        result = evaluate(
            bundle,
            journal,
            execute=args.execute,
            observe=args.observe,
            if_result=args.if_result_sha256,
            wait_seconds=args.wait_seconds,
            first_poll=args.first_poll_seconds,
            poll_cap=args.poll_cap_seconds,
        )
        terminal = result["status"] in ("SUCCEEDED", "UNCHANGED")
        if args.compact:
            result = compact_result(result)
            if not terminal:
                state_digest = hashlib.sha256(
                    _encode([canonical_digest(bundle), result])
                ).hexdigest()
                result["observation_sha256"] = state_digest
                if args.if_result_sha256 == state_digest:
                    result["observed_status"] = result["status"]
                    result["status"] = "UNCHANGED"
        if path is not None:
            result = {**result, "trace": str(path)}
        encoded = _encode(result)
        timing.update(
            workflow_sha256=canonical_digest(bundle),
            status=result["status"],
            cache_hit=result["cache_hit"],
            json_bytes=len(encoded),
        )
        print(encoded.decode("ascii"))
        return 0 if terminal else 2


def compact_result(result: dict[str, Any]) -> dict[str, Any]:
    """Keep electrical verdicts distinct from successful acquisition."""
    if "cases" not in result:
        return result
    rows = []
    for case in result["cases"]:
        metrics = case.get("measurement", {})
        row = {
            k: case[k]
            for k in ("operation_id", "status", "original_result_sha256", "report_directory")
            if k in case
        }
        row["measurement"] = {
            k: metrics[k]
            for k in (
                "scope",
                "passed",
                "actual_wave_rows",
                "qualified_edges",
                "edges",
                "ones",
                "transitions",
                "wave_sha256",
                "qualification_offsets_fs",
            )
            if k in metrics
        }
        rows.append(row)
    return {**result, "cases": rows}
