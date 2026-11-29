"""Run two measured polarities, reject crossed originals, and reconcile a lost submission."""

import hashlib
import json
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest

from cadence_mcp_bridge import paper_tran_site
from cadence_mcp_bridge.paper_tran_workflow import PaperWorkflow, evaluate


def h(raw):
    return hashlib.sha256(raw).hexdigest()


def put(path, obj):
    raw = obj if isinstance(obj, bytes) else json.dumps(obj, sort_keys=True).encode()
    path.write_bytes(raw)
    return {"path": str(path), "sha256": h(raw)}


def sc_fixture(tmp_path, *, rail=False):
    op = str(uuid4())
    plan = "1" * 64
    parent = str(uuid4())
    results = tmp_path / "results"
    results.mkdir()
    deck = put(tmp_path / "study.scs", b"fixture circuit")
    reader = put(tmp_path / "reader.ocn", b"fixture reader")
    names = ["vin", "vcm", "phi1", "phi2", "phi1n", "phi2n"]
    for arm in ("A", "B"):
        names.extend(
            [
                "reset" + arm,
                "resetb" + arm,
                "out" + arm,
                "XSC" + arm + ".int_in",
                "XSC" + arm + ".SAMPLE.sc_left",
                "XSC" + arm + ".SAMPLE.sc_right",
            ]
        )
    offsets = {"early_sample": 300, "sample": 400, "early_transfer": 700, "transfer": 800}
    events = [k * 10000 + v for k in range(3) for v in offsets.values()]
    criterion = put(
        tmp_path / "criteria.json",
        {
            "operation_id": op,
            "input_sha256": deck["sha256"],
            "parent_operation": parent,
            "parent_input_sha256": "2" * 64,
            "strobe_fs": events,
            "signal_order": names,
            "controls": {
                "branches": ["A", "B"],
                "clock_period_fs": 10000,
                "source_inputs_v": [0.5, 0.51, 0.49],
            },
            "phase_offsets_fs": offsets,
            "primary_windows": {"positive": [1], "negative": [2]},
            "limits": {
                "cs_ff": 600,
                "cf_ff": 300,
                "reference_v": 0.5,
                "virtual_ground_v": 0.01,
                "rail_min_v": 0.05,
                "rail_max_v": 0.95,
                "plate_tracking_v": 0.002,
                "settling_v": 0.002,
                "increment_relative_tolerance": 0.5,
                "reset_sensitivity_increment_difference_v": 0.005,
            },
        },
    )
    case = dict(
        kind="sampled-transient",
        evaluator="paired-sc-charge",
        operation_id=op,
        plan_sha256=plan,
        artifacts_directory=str(tmp_path),
        measurement=criterion,
        execution_input_sha256=deck["sha256"],
        reader=reader,
        deck=deck,
        site_catalog_sha256="5" * 64,
    )
    bundle = PaperWorkflow.model_validate_json(
        json.dumps({"schema_version": 1, "cases": [case], "wait_seconds": 0})
    )
    headers = ["time_s", *("/" + name.replace(".", "/") for name in names)]
    lines = ["\t".join(headers)]
    for fs in events:
        cycle, pos = divmod(fs, 10000)
        vin = [0.5, 0.51, 0.49][cycle]
        sample = pos < 500
        vals = [fs * 1e-15, vin, 0.5, int(sample), int(not sample), int(not sample), int(sample)]
        for arm in ("A", "B"):
            voltage = 0.52 if cycle == 1 else 0.5
            vals.extend(
                [0, 1, 0.99 if arm == "A" and rail else voltage, 0.5, vin if sample else 0.5, 0.5]
            )
        lines.append("\t".join(map(str, vals)))
    wave = ("\n".join(lines) + "\n").encode()

    def materialize():
        put(results / "wave.tsv", wave)
        common = dict(
            operation_id=op,
            plan_sha256=plan,
            input_sha256=deck["sha256"],
            source_input_sha256="2" * 64,
            psf_tree_sha256="3" * 64,
            wave_sha256=h(wave),
        )
        raw = put(
            results / "result.json",
            dict(
                common,
                source_operation_id=parent,
                criteria_sha256=criterion["sha256"],
                reader_sha256=reader["sha256"],
                wave_bytes=len(wave),
                samples=len(events),
                columns=headers,
            ),
        )
        put(
            results / "custody.json",
            dict(
                common,
                reservation_closure={"verified": True},
                raw_bytes=len(wave),
                result_sha256=raw["sha256"],
                events=[{"phase": "SUCCEEDED", "evidence_sha256": raw["sha256"]}],
            ),
        )

    return bundle, materialize


@pytest.mark.parametrize("rail", [False, True])
def test_archived_charge_verdict_and_unchanged_without_remote(tmp_path, monkeypatch, rail):
    bundle, capture = sc_fixture(tmp_path, rail=rail)
    capture()
    monkeypatch.setattr(
        paper_tran_site, "enrolled_site", lambda _: pytest.fail("unexpected remote")
    )
    journal = tmp_path / "results.db"
    first = evaluate(bundle, journal)
    metric = first["cases"][0]["measurement"]
    assert metric["passed"] is not rail and metric["actual_wave_rows"] == 12
    assert set(metric["arms"]) == {"A", "B"} and len(metric["arms"]["A"]) == 2
    assert first["status"] == "SUCCEEDED"
    (tmp_path / "results/wave.tsv").unlink()
    assert evaluate(bundle, journal, execute=True, if_result=first["original_result_sha256"]) == {
        "status": "UNCHANGED",
        "cache_hit": True,
        "original_result_sha256": first["original_result_sha256"],
    }


def test_failed_reply_hash_mismatch_and_same_id_no_repeat(tmp_path, monkeypatch):
    bundle, capture = sc_fixture(tmp_path)
    job = Mock()
    job.status.return_value = "ABSENT"
    job.previously_attempted.return_value = False
    job.submit_once.side_effect = OSError("lost transport")
    monkeypatch.setattr(paper_tran_site, "enrolled_site", lambda _: job)
    journal = tmp_path / "results.db"
    assert evaluate(bundle, journal)["status"] == "AWAITING_NATIVE_EVIDENCE"
    with pytest.raises(OSError, match="lost transport"):
        evaluate(bundle, journal, execute=True)
    assert evaluate(bundle, journal, execute=True)["status"] == "UNKNOWN_OUTCOME"
    job.submit_once.assert_called_once()
    job.status.return_value = "SUCCEEDED"
    job.fetch.side_effect = capture
    assert evaluate(bundle, journal, observe=True)["status"] == "SUCCEEDED"
    job.fetch.assert_called_once()
    job.submit_once.assert_called_once()
    transport = tmp_path / "results/custody.json"
    wrong = json.loads(transport.read_bytes())
    wrong["operation_id"] = str(uuid4())
    put(transport, wrong)
    with pytest.raises(ValueError, match="source, recipe or parent"):
        evaluate(bundle, tmp_path / "other.db")


def test_changed_source_refused_before_new_claim(tmp_path, monkeypatch):
    bundle, _ = sc_fixture(tmp_path)
    Path(bundle.cases[0].measurement.path).write_text("{}")
    monkeypatch.setattr(
        paper_tran_site, "enrolled_site", lambda _: pytest.fail("late source check")
    )
    with pytest.raises(ValueError):
        evaluate(bundle, tmp_path / "db", execute=True)


def test_missing_previous_transfer_rejected_before_native_lookup(tmp_path, monkeypatch):
    bundle, _ = sc_fixture(tmp_path)
    case = bundle.model_dump(mode="json")
    original = Path(case["cases"][0]["measurement"]["path"])
    criterion = json.loads(original.read_bytes())
    criterion["strobe_fs"].remove(criterion["phase_offsets_fs"]["transfer"])
    case["cases"][0]["measurement"] = put(original, criterion)
    revised = PaperWorkflow.model_validate_json(json.dumps(case))
    monkeypatch.setattr(
        paper_tran_site, "enrolled_site", lambda _: pytest.fail("invalid grid reached native site")
    )
    with pytest.raises(ValueError, match="missing SC window"):
        evaluate(revised, tmp_path / "db", execute=True)
