import json
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid5

import pytest

from cadence_mcp_bridge.analysis_store import AnalysisStore
from cadence_mcp_bridge.errors import InvalidInputError
from cadence_mcp_bridge.prelayout_campaign import CampaignInput, CampaignSupervisor, stage_request
from cadence_mcp_bridge.prelayout_cli import drive
from cadence_mcp_bridge.prelayout_fixture import HostFixture
from cadence_mcp_bridge.prelayout_hypothesis import make_hypothesis, verify_hypothesis
from cadence_mcp_bridge.prelayout_retained import ReportLeaf
from cadence_mcp_bridge.prelayout_search import SearchDefinition, propose_round
from cadence_mcp_bridge.prelayout_workflow import Phase, WorkflowManifest
from cadence_mcp_bridge.prelayout_workflow_evidence import Measures, WorkflowVerifier
from cadence_mcp_bridge.variable_contracts import canonical_digest

EXAMPLES = Path(__file__).resolve().parents[2] / "docs/examples/prelayout"
CID = "a02e98f1-ef3d-45ba-a8b7-a86f6b7c7a47"


def campaign(tmp_path: Path) -> CampaignSupervisor:
    definition = SearchDefinition.model_validate_json(
        (EXAMPLES / "inverter-search.json").read_bytes()
    )
    backend = HostFixture(definition)
    result = CampaignSupervisor(
        AnalysisStore(tmp_path / "campaign.db"), backend, clock=lambda: 91.0
    )
    result.create(CampaignInput(campaign_id=CID, definition=definition, retained=(backend.seed(),)))
    return result


def test_seal_before_claim_and_independent_outcome(tmp_path: Path) -> None:
    s = campaign(tmp_path)
    state = s.advance(CID)
    assert state.pending is None and not state.receipts and not state.observations
    request = stage_request(state)
    card = s.hypotheses(state, request.candidate.candidate_id)[0]
    assert request.hypothesis_sha256 == canonical_digest(card)
    assert card.evidence_mode == "host_fixture" and card.parent.execution_ids == ()
    axis = card.changes[0]
    assert axis.op_unit == "A" and axis.step == axis.proposed - axis.parent
    assert axis.targets[0].parent_geometry.fingers == axis.targets[0].proposed_geometry.fingers
    done = drive(s, CID)
    outcome = done.decisions[0].outcome
    assert outcome and outcome.hypothesis_sha256 == canonical_digest(card)
    assert outcome.candidate.execution_ids == done.observations[0].execution_ids
    assert {r.name for r in outcome.metric_outcomes} == {
        m.name for m in state.inputs.definition.metrics
    }
    assert s.hypotheses(done, card.candidate_id)[0] == card


@pytest.mark.parametrize("damage", ["remove", "modify"])
def test_missing_or_altered_card_stops_before_effect(tmp_path: Path, damage: str) -> None:
    s = campaign(tmp_path)
    state = s.advance(CID)
    candidate = state.queue[0].candidate_id
    with s.store.connection(create=False) as db:
        if damage == "remove":
            db.execute("DELETE FROM prelayout_hypothesis_v1 WHERE candidate=?", (candidate,))
        else:
            row = db.execute(
                "SELECT document FROM prelayout_hypothesis_v1 WHERE candidate=?", (candidate,)
            ).fetchone()
            altered = json.loads(row[0])
            altered["question"] = "altered after selection"
            db.execute(
                "UPDATE prelayout_hypothesis_v1 SET document=? WHERE candidate=?",
                (json.dumps(altered), candidate),
            )
    with pytest.raises(InvalidInputError, match="missing or altered"):
        s.advance(CID)


def test_old_pending_request_preserves_wire_without_retroactive_card(tmp_path: Path) -> None:
    s = campaign(tmp_path)
    state = s.advance(CID)
    state = state.model_copy(update={"hypothesis_pins": None})
    pending = stage_request(state)
    assert "hypothesis_sha256" not in pending.model_dump(mode="json")
    old = state.model_copy(update={"pending": pending}).model_dump(mode="json")
    old.pop("hypothesis_pins")
    assert "op_units" not in old["inputs"]
    with s.store.connection(create=False) as db:
        db.execute("DELETE FROM prelayout_hypothesis_v1")
        db.execute("UPDATE prelayout_search_v1 SET document=? WHERE id=?", (json.dumps(old), CID))
    restored = s.read(CID)
    assert s.hypotheses(restored) == ()
    assert restored.pending == pending
    reconciled = s.advance(CID)
    assert reconciled.receipts[0].operation_id == pending.operation_id
    assert reconciled.receipts[0].request_sha256 == canonical_digest(pending)
    assert reconciled.hypothesis_pins is None


def test_joint_hypothesis_binds_entire_vector_and_measured_parent(tmp_path: Path) -> None:
    state = campaign(tmp_path).read(CID)
    definition, history = state.inputs.definition, list(state.inputs.retained)
    seed = history[0]
    for index, probe in enumerate(propose_round(definition, history).proposals):
        metrics = {
            **seed.metrics,
            "bandwidth-hz": seed.metrics["bandwidth-hz"] + (12000 if index == 0 else -12000),
        }
        history.append(
            seed.model_copy(
                update={
                    "candidate_id": probe.candidate_id,
                    "values": probe.values,
                    "round_index": 1,
                    "metrics": metrics,
                }
            )
        )
    plan = propose_round(definition, history)
    proposal = plan.proposals[0]
    card = make_hypothesis(
        CID, definition, history, proposal, plan.round_index, 100.0, "host_fixture", {}
    )
    assert card.objective == "bandwidth-hz" and card.purpose == "joint_interaction"
    parent = next(row for row in history if row.candidate_id == proposal.parent_id)
    assert parent.metrics["bandwidth-hz"] == seed.metrics["bandwidth-hz"] + 12000
    assert len(proposal.edits) == 2
    verify_hypothesis(card, CID, definition, proposal, parent)
    with pytest.raises(ValueError, match="edit vector"):
        verify_hypothesis(
            card,
            CID,
            definition,
            proposal.model_copy(update={"edits": proposal.edits[:-1]}),
            parent,
        )
    with pytest.raises(ValueError, match="axis"):
        verify_hypothesis(
            card.model_copy(
                update={
                    "changes": (
                        card.changes[0].model_copy(update={"op_value": 777}),
                        card.changes[1],
                    )
                }
            ),
            CID,
            definition,
            proposal,
            parent,
        )


def test_no_native_card_from_synthetic_seed(tmp_path: Path) -> None:
    s = campaign(tmp_path)
    state = s.advance(CID)
    with pytest.raises(ValueError, match="original parent"):
        make_hypothesis(
            CID,
            state.inputs.definition,
            state.inputs.retained,
            state.queue[0],
            1,
            100.0,
            "registered_native",
            {},
        )


def test_fixed_workflow_accepts_only_original_prospective_hash_and_measured_input(
    tmp_path: Path,
) -> None:
    s = campaign(tmp_path)
    state = s.advance(CID)
    request = stage_request(state)
    card = s.hypotheses(state, request.candidate.candidate_id)[0]

    def file(name: str, raw: bytes) -> ReportLeaf:
        path = tmp_path / name
        path.write_bytes(raw)
        return ReportLeaf(path=path, sha256=sha256(raw).hexdigest())

    canonical = json.dumps(
        card.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    ).encode()
    leaf = file("original.json", canonical)
    measures = Measures.model_validate_json(
        json.dumps(
            {
                "dc_signals": {},
                "gain": {
                    "reference_frequency_hz": 1.0,
                    "bandwidth_drop_db": 3.0,
                    "minimum_search_stop_hz": 1e9,
                    "maximum_adjacent_frequency_ratio": 1.16,
                },
                "gain_metric": "gain-db",
                "bandwidth_metric": "bandwidth-hz",
                "unity_metric": "unity-hz",
            }
        )
    )
    manifest = WorkflowManifest(
        schema_version=1,
        campaign_id=CID,
        candidate_id=card.candidate_id,
        definition=file("definition.json", state.inputs.definition.model_dump_json().encode()),
        proposal=file("proposal.json", request.candidate.model_dump_json().encode()),
        parent=file("parent.json", state.inputs.retained[0].model_dump_json().encode()),
        measurement_profile=file("metrics.json", measures.model_dump_json().encode()),
        hypothesis=leaf,
        operation_ids={
            p: str(UUID(bytes=uuid5(UUID(CID), p.value).bytes, version=4)) for p in Phase
        },
        archive=dict.fromkeys(Phase, leaf),
    )
    assert manifest.hypothesis and manifest.hypothesis.sha256 == request.hypothesis_sha256
    verifier = WorkflowVerifier(manifest, measures)
    with pytest.raises(ValueError, match="native work"):
        verifier.require_native_hypothesis()
    altered = manifest.model_copy(update={"hypothesis": file("pretty.json", canonical + b"\n")})
    with pytest.raises(ValueError, match="canonical"):
        WorkflowVerifier(altered, measures)
    archived = WorkflowVerifier(manifest.model_copy(update={"hypothesis": None}), measures)
    assert archived.card is None
