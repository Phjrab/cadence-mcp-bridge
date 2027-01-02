"""Check durable host behavior using a synthetic site, without VM access."""

import base64
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from cadence_mcp_bridge import generic_schematic_workflow as workflow
from cadence_mcp_bridge.analysis_store import AnalysisStore
from cadence_mcp_bridge.generic_schematic_readback import expected_rows


class FixtureSite:
    design_library = "LIB"
    identity_sha256 = "1" * 64
    model_include = "fixture.scs"

    def __init__(self, root):
        self.evidence_root = root
        self.runs = []
        self.receipts = {}
        self.mode = ""

    def file(self, name, content):
        raw = content if isinstance(content, bytes) else json.dumps(content).encode()
        (self.evidence_root / name).write_bytes(raw)
        return dict(path=name, sha256=hashlib.sha256(raw).hexdigest())

    def exchange(self, action, request):
        stage = request["stage"]
        row = {
            k: request[k]
            for k in ("operation_id", "stage", "case_sha256", "site_sha256", "predecessor_sha256")
        }
        if action == "status":
            return self.receipts.get(stage, dict(row, status="absent"))
        self.runs.append(stage)
        if self.mode == "lost_before_remote_claim":
            raise OSError("simulated loss")
        cells = request["case"]["definition"]["circuits"]
        views = {c["name"] + "/schematic": "a" * 64 for c in cells}
        views.update({c["name"] + "/symbol": "b" * 64 for c in cells if c["symbol"]})
        if stage in ("save", "reopen", "netlist"):
            artifacts = dict(oa=self.file(stage + "-oa.json", views))
            if stage == "reopen":
                definition = workflow.GenericSchematicCase.model_validate_json(
                    json.dumps(request["case"])
                ).definition
                rows = [
                    "|".join((*key, *value))
                    for key, value in expected_rows(
                        definition, design_library=self.design_library
                    ).items()
                ]
                if self.mode == "wrong_net":
                    idx = next(i for i, r in enumerate(rows) if r.startswith("TERMINAL|"))
                    rows[idx] += "_changed"
                frame = [f"GENERIC_READBACK|{request['operation_id']}", *rows, "COMPLETE"]
                artifacts["readback"] = self.file("detached.json", "\n".join(frame).encode())
            if stage == "netlist":
                for kind in ("ac", "dc"):
                    artifacts[kind] = self.file(kind + ".scs", kind)
        else:
            kind = stage.removeprefix("solve_")
            if kind == "dc":
                frame = dict(
                    analysis=kind,
                    axis=[0],
                    signals={
                        "/vout": dict(unit="V", real=[0.42]),
                        "/XCORE/MAMP:id": dict(unit="A", real=[2.5e-5]),
                    },
                )
            else:
                frame = dict(
                    analysis=kind,
                    axis=[1000, 1e6],
                    signals={
                        "/vout": dict(unit="V", real=[-3, -1], imag=[0, 0]),
                        "/vin": dict(unit="V", real=[1, 1], imag=[0, 0]),
                    },
                )
                if self.mode == "partial":
                    frame["axis"][-1] = 2000
            trace = self.file(stage + ".json", frame)
            used = self.file(kind + ".scs", kind)
            psf = self.file(
                stage + "-psf.json",
                dict(
                    input_sha256=used["sha256"],
                    trace_sha256=trace["sha256"],
                    operation_id=request["operation_id"],
                    psf_tree_sha256="9" * 64,
                ),
            )
            artifacts = dict(input=used, trace=trace, psf=psf)
        self.receipts[stage] = dict(row, status="succeeded", artifacts=artifacts)
        return self.receipts[stage]


@pytest.fixture
def experiment(tmp_path, monkeypatch):
    path = (
        Path(__file__).resolve().parents[2]
        / "docs/examples/generic-schematic/common-source-r2.json"
    )
    case = workflow.GenericSchematicCase.model_validate_json(path.read_bytes())
    # The grammar and electrical netlist contract have independent tests. Here
    # deterministic fixture bytes exercise the stage chain and artifact hashing.
    monkeypatch.setattr(
        workflow,
        "_verify_deck",
        lambda site, case, kind, leaf: hashlib.sha256(leaf.read(site.evidence_root)).hexdigest(),
    )
    return case, FixtureSite(tmp_path), AnalysisStore(tmp_path / "site.sqlite")


def test_resume_and_remeasure_without_another_submission(experiment):
    case, site, store = experiment
    first = workflow.execute(case, site, store, stop_after="reopen")
    assert first["evidence_verified"] == ["save", "reopen"]
    assert first["library_visibility"]["status"] == "unverified"
    assert not first["complete"]
    result = workflow.execute(case, site, store)
    assert result["complete"] and result["functional_pass"]
    assert site.runs == list(case.stages)
    case_data = case.model_dump(mode="json")
    case_data["rules"][0]["minimum"] = 0.5
    changed = workflow.GenericSchematicCase.model_validate_json(json.dumps(case_data))
    replay = workflow.execute(changed, site, store, lookup_only=True)
    assert replay["complete"] and not replay["functional_pass"]
    assert replay["acquisition_sha256"] == result["acquisition_sha256"]
    assert replay["measurement_sha256"] != result["measurement_sha256"]
    assert replay["cost"]["site_calls"] == 0
    assert site.runs == list(case.stages)
    case_data["definition"]["analyses"][-1]["stop_hz"] = "2000000"
    different = workflow.GenericSchematicCase.model_validate_json(json.dumps(case_data))
    with pytest.raises(ValueError, match="original schematic"):
        workflow.execute(different, site, store)


def test_unknown_dispatch_never_repeats(experiment):
    case, site, store = experiment
    site.mode = "lost_before_remote_claim"
    with pytest.raises(OSError):
        workflow.execute(case, site, store)
    assert workflow.execute(case, site, store)["status"] == "unknown"
    assert site.runs == ["save"]


def test_rejects_partial_analysis_even_if_measurement_window_is_present(experiment):
    case, site, store = experiment
    site.mode = "partial"
    with pytest.raises(ValueError, match="analysis interval"):
        workflow.execute(case, site, store)


def test_original_artifacts_reverified_on_cached_read(experiment):
    case, site, store = experiment
    workflow.execute(case, site, store)
    (site.evidence_root / "detached.json").write_bytes(b"changed")
    with pytest.raises(ValueError):
        workflow.execute(case, site, store, lookup_only=True)


def test_verified_cache_does_not_load_retired_operator_files(experiment, monkeypatch):
    case, site, store = experiment
    first = workflow.execute(case, site, store)
    assert first["complete"]

    def unavailable(*args):
        raise AssertionError("replay tried to open retired operator bindings")

    monkeypatch.setattr(FixtureSite, "design_library", property(unavailable))
    monkeypatch.setattr(site, "exchange", unavailable)
    for lookup_only in (True, False):
        replay = workflow.execute(case, site, store, lookup_only=lookup_only)
        assert replay["complete"] and replay["cost"]["site_calls"] == 0
        assert first["measurement_sha256"] == replay["measurement_sha256"]

    # A changed child library is still a changed artifact, even on replay.
    readback = site.evidence_root / "detached.json"
    raw = readback.read_bytes()
    assert b"|LIB|" in raw
    readback.write_bytes(raw.replace(b"|LIB|", b"|OTHER|"))
    with pytest.raises(ValueError):
        workflow.execute(case, site, store, lookup_only=True)


def test_first_acquisition_never_uses_the_observed_library_as_authority(experiment, monkeypatch):
    case, site, store = experiment
    original = site.exchange

    def wrong_library(action, request):
        result = original(action, request)
        if action == "run" and request["stage"] == "reopen":
            site.design_library = "Other"
        return result

    monkeypatch.setattr(site, "exchange", wrong_library)
    with pytest.raises(ValueError, match="native OA"):
        workflow.execute(case, site, store)
    assert site.runs == ["save", "reopen"]


def test_wrong_native_terminal_stops_before_netlist(experiment):
    case, site, store = experiment
    site.mode = "wrong_net"
    with pytest.raises(ValueError, match="native OA"):
        workflow.execute(case, site, store)
    assert site.runs == ["save", "reopen"]


def test_verified_netlist_prefix_resumes_only_unclaimed_mode(experiment, monkeypatch):
    from types import SimpleNamespace

    from cadence_mcp_bridge import generic_schematic_operator as operator
    from cadence_mcp_bridge.operator_locations import DesignLocation

    case, site, store = experiment
    runs = []
    barrier = None
    views = {
        cell.name + "/" + view: "a" * 64
        for cell in case.definition.circuits
        for view in (["schematic", "symbol"] if cell.symbol else ["schematic"])
    }

    def native(
        release, request, *, native_stage, stage_id, native_id, views, action, case, location
    ):
        assert location.library_path == "/vm/work/LIB"
        assert action == "run"
        runs.append(native_stage)
        evidence = dict(views=expected_views)
        if native_stage == "reopen":
            checks = [
                "|".join((*k, *v))
                for k, v in expected_rows(
                    case.definition, design_library=site.design_library
                ).items()
            ]
            frame = "\n".join([f"GENERIC_READBACK|{stage_id}", *checks, "COMPLETE"]).encode()
            evidence["readback"] = base64.b64encode(frame).decode()
            evidence["ordinary_library"] = location.design_library
            evidence["ordinary_path_sha256"] = hashlib.sha256(
                location.library_path.encode()
            ).hexdigest()
        elif native_stage in {"dc", "ac"}:
            raw = native_stage.encode()
            evidence.update(
                raw=base64.b64encode(raw).decode(),
                original_input_sha256=hashlib.sha256(raw).hexdigest(),
            )
        return json.dumps(
            dict(
                status="succeeded",
                stage=native_stage,
                operation=stage_id,
                request_pin=workflow.digest({k: v for k, v in request.items() if k != "case"}),
                evidence=evidence,
            )
        ).encode()

    expected_views = views

    def exchange(action, request):
        response = operator.operator_reply(
            dict(action=action, request=request, evidence_root=str(site.evidence_root)),
            SimpleNamespace(location=lambda: DesignLocation("/vm/work", "LIB")),
        )
        if barrier and action == "status" and request["stage"] == "netlist":
            barrier.wait(5)
        return response

    monkeypatch.setattr(operator, "_perform", native)
    monkeypatch.setattr(site, "exchange", exchange)
    reopened = workflow.execute(case, site, store, stop_after="reopen")
    assert reopened["library_visibility"]["status"] == "visible"
    assert reopened["library_visibility"]["required_views"] == sorted(views)
    original_open = Path.open

    def stop_after_first_mode(path, mode="r", *args, **kwargs):
        if path.name == "ac-claim.json" and mode == "xb":
            raise OSError("lost host between modes")
        return original_open(path, mode, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(Path, "open", stop_after_first_mode)
        with pytest.raises(OSError, match="between modes"):
            workflow.execute(case, site, store, stop_after="netlist")
    query = workflow.execute(case, site, store, lookup_only=True, stop_after="netlist")
    assert query["status"] == "running" and query["detail"] == "native_netlist_verified_prefix:ac"
    assert runs == ["save", "reopen", "dc"]
    barrier = Barrier(2)
    with ThreadPoolExecutor(2) as workers:
        futures = [
            workers.submit(workflow.execute, case, site, store, stop_after="netlist")
            for _ in range(2)
        ]
        finished = [f.result(timeout=10) for f in futures]
    assert sorted(x["status"] for x in finished) == ["running", "succeeded"]
    assert runs == ["save", "reopen", "dc", "ac"]
    assert (
        workflow.execute(case, site, store, lookup_only=True, stop_after="netlist")["cost"][
            "site_calls"
        ]
        == 0
    )
