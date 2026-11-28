from pathlib import Path
from threading import Event, Thread

import pytest

from cadence_mcp_bridge.analysis_store import AnalysisStore
from cadence_mcp_bridge.errors import InvalidInputError
from cadence_mcp_bridge.prelayout_campaign import (
    CampaignInput,
    CampaignSupervisor,
    StageRequest,
    StageResult,
)
from cadence_mcp_bridge.prelayout_cli import drive, summary
from cadence_mcp_bridge.prelayout_fixture import HostFixture
from cadence_mcp_bridge.prelayout_search import SearchDefinition

EXAMPLES = Path(__file__).resolve().parents[2] / "docs/examples/prelayout"
CID = "53c9048c-5556-440e-9b4f-ecdc94718564"


def fixture(
    path: Path, *, spectre: int = 32, backend: type[HostFixture] = HostFixture
) -> tuple[CampaignSupervisor, CampaignInput]:
    definition = SearchDefinition.model_validate_json(
        (EXAMPLES / "inverter-search.json").read_bytes()
    )
    driver = backend(definition)
    inputs = CampaignInput(
        campaign_id=CID, definition=definition, retained=(driver.seed(),), spectre_ceiling=spectre
    )
    runner = CampaignSupervisor(AnalysisStore(path / "campaign.db"), driver, clock=lambda: 100.0)
    runner.create(inputs)
    return runner, inputs


def test_resume_retains_lost_reply_and_request_identity(tmp_path: Path) -> None:
    calls: list[str] = []

    class LostAfterDispatch(HostFixture):
        def submit(self, request: StageRequest) -> StageResult:
            calls.append(request.operation_id)
            raise TimeoutError("response lost")

    runner, inputs = fixture(tmp_path, backend=LostAfterDispatch)
    runner.advance(CID)
    with pytest.raises(TimeoutError):
        runner.advance(CID)
    pending = runner.read(CID).pending
    assert pending and calls == [pending.operation_id]
    reopened = CampaignSupervisor(
        runner.store, LostAfterDispatch(inputs.definition), clock=lambda: 101.0
    )
    state = reopened.advance(CID)
    assert state.pending is None and state.phase == "dc_op" and len(calls) == 1
    assert state.receipts[0].operation_id == pending.operation_id
    assert reopened.create(inputs) == state
    with pytest.raises(InvalidInputError):
        reopened.create(inputs.model_copy(update={"spectre_ceiling": 2}))


def test_two_clients_can_only_submit_one_stage(tmp_path: Path) -> None:
    active, release = Event(), Event()
    calls = []

    class Held(HostFixture):
        def submit(self, request: StageRequest) -> StageResult:
            calls.append(request.operation_id)
            active.set()
            assert release.wait(30)
            return super().lookup(request)

        def lookup(self, request: StageRequest) -> StageResult:
            return super().lookup(request).model_copy(update={"status": "PENDING"})

    runner, _ = fixture(tmp_path, backend=Held)
    runner.advance(CID)
    thread = Thread(target=runner.advance, args=(CID,))
    thread.start()
    try:
        assert active.wait(30)
        waiting = runner.advance(CID)
        assert waiting.pending and calls == [waiting.pending.operation_id]
    finally:
        release.set()
        thread.join(30)
    # A racing read may publish PENDING first; reconciliation remains lookup-only.
    assert len(calls) == 1


def test_screen_rejection_saves_ac_and_keeps_decision_trace(tmp_path: Path) -> None:
    phases = []

    class Screened(HostFixture):
        def submit(self, request: StageRequest) -> StageResult:
            phases.append(request.phase)
            result = super().submit(request)
            if request.phase == "dc_op":
                return result.model_copy(update={"metrics": {**result.metrics, "vout-v": 0.0}})
            return result

    runner, _ = fixture(tmp_path, spectre=1, backend=Screened)
    state = drive(runner, CID)
    assert state.stopped == "spectre_budget" and "ac" not in phases
    assert state.observations[0].status == "DC_REJECTED"
    assert state.decisions[0].observed == "limit:vout-v"
    assert len(state.decisions[0].artifacts) == 2
    assert state.observations[0].execution_ids == state.decisions[0].operations
    assert summary(state, summary(state)["revision"])["changed"] is False


def test_expired_campaign_reconciles_pending_but_never_submits_more(tmp_path: Path) -> None:
    runner, _ = fixture(tmp_path)
    runner.advance(CID)
    runner.clock = lambda: 4000.0
    state = runner.advance(CID)
    assert state.stopped == "deadline" and state.pending is None and state.attempts_claimed == 0
