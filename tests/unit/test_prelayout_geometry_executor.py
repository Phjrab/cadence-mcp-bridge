"""Exercise the new registered multi-target provider with a retained worker fixture."""

from pathlib import Path

import pytest
from test_prelayout_geometry_source import put, source_files

from cadence_mcp_bridge.analysis_store import AnalysisStore
from cadence_mcp_bridge.prelayout_geometry_executor import (
    GeometryDetachedBytes,
    GeometrySaveBytes,
    MultiGeometryProvider,
    OwnedGeometryJob,
)


def setup_provider(tmp_path: Path):
    inputs = tmp_path / "operator-evidence"
    inputs.mkdir()
    definition, request, enrollment, source = source_files(inputs)

    class Runner:
        ready = True
        saves = 0
        reopens = 0
        lose_save = False
        lose_detached = False
        save_edge = None
        detached_edge = None

        def preflight(self, scope):
            assert scope.enrollment == enrollment
            assert scope.binding.owned_library == "Owned"
            assert scope.max_ocean_starts == 2
            assert scope.max_spectre_starts == scope.max_reservations == 0
            return self.ready

        def lookup_save(self, scope):
            assert scope.enrollment == enrollment
            return self.save_edge

        def lookup_detached(self, scope):
            assert scope.enrollment == enrollment
            return self.detached_edge

        def edit_save(self, scope, program, callback):
            assert scope.enrollment == enrollment
            assert b"mcpPrelayoutApplyOwned(cv)" in program
            assert b"NINPUT" in program and b"PLOAD" in program
            assert b"headless_wlm_v1" in callback
            assert self.saves == 0
            self.saves += 1
            self.save_edge = GeometrySaveBytes(
                baseline=source.baseline.path.read_bytes(), saved=source.saved.path.read_bytes()
            )
            if self.lose_save:
                raise TimeoutError("lost edit/save response after native completion")
            return self.save_edge

        def reopen_and_netlist(self, scope, original_save_sha256):
            assert scope.enrollment == enrollment
            assert original_save_sha256 == source.saved.sha256
            assert self.saves == 1 and self.reopens == 0
            self.reopens += 1
            self.detached_edge = GeometryDetachedBytes(
                reopened=source.reopened.path.read_bytes(),
                dc_receipt=source.dc.receipt.path.read_bytes(),
                ac_receipt=source.ac.receipt.path.read_bytes(),
                dc_input=source.dc.candidate_input.path.read_bytes(),
                ac_input=source.ac.candidate_input.path.read_bytes(),
                terminal=source.terminal.path.read_bytes(),
            )
            if self.lose_detached:
                raise TimeoutError("lost detached response after native completion")
            return self.detached_edge

    job = OwnedGeometryJob(
        registration=source.registration,
        child=source.child,
        binding=source.binding,
        copy_receipt=put(inputs / "copy-receipt", {"fixture": "original-owned-copy"}),
        preservation=source.preservation,
        original_dc=source.dc.original_input,
        original_ac=source.ac.original_input,
        approval_sha256="2" * 64,
        writer_limit_bytes=2 << 20,
    )
    runner = Runner()
    store = AnalysisStore(tmp_path / "native.sqlite")
    archive = tmp_path / "retained"

    def fresh():
        return MultiGeometryProvider(
            definition,
            {request.operation_id: job},
            runner,
            store,
            archive,
            managed_root="/vm/work/.cadence_mcp",
        )

    return fresh, runner, enrollment, request, source, archive


def test_one_edit_and_detached_handoff_for_both_original_modes(tmp_path: Path):
    fresh, runner, enrollment, request, source, archive = setup_provider(tmp_path)
    provider = fresh()
    assert provider.lookup(enrollment, request) is None
    assert not archive.exists()
    runner.ready = False
    assert provider.submit_once(enrollment, request).status == "UNKNOWN"
    assert runner.saves == runner.reopens == 0
    runner.ready = True
    success = provider.submit_once(enrollment, request)
    assert success.status == "SUCCEEDED"
    assert fresh().lookup(enrollment, request) == success
    assert fresh().submit_once(enrollment, request) == success
    assert runner.saves == runner.reopens == 1
    for phase, mode in (("dc_op", source.dc), ("ac", source.ac)):
        evidence = fresh().analysis_evidence(request.operation_id, phase)
        assert evidence.diagnostic_input_sha256 == mode.candidate_input.sha256
        assert evidence.geometry_artifact_sha256 == success.artifact_sha256
        assert evidence.saved_revision_sha256 == "e" * 64


def test_lost_native_save_requires_exact_same_id_reopen_only(tmp_path: Path):
    fresh, runner, enrollment, request, _, archive = setup_provider(tmp_path)
    runner.lose_save = True
    with pytest.raises(TimeoutError):
        fresh().submit_once(enrollment, request)
    assert fresh().lookup(enrollment, request).status == "UNKNOWN"
    assert fresh().submit_once(enrollment, request).status == "UNKNOWN"
    assert fresh().reconcile(enrollment, request).status == "UNKNOWN"
    assert runner.saves == 1 and runner.reopens == 0
    assert not archive.exists()
    assert fresh().resume_reopen(enrollment, request).status == "SUCCEEDED"
    assert runner.saves == runner.reopens == 1


def test_lost_detached_reply_recovers_original_receipts_without_dispatch(tmp_path: Path):
    fresh, runner, enrollment, request, _, archive = setup_provider(tmp_path)
    runner.lose_detached = True
    with pytest.raises(TimeoutError):
        fresh().submit_once(enrollment, request)
    assert fresh().lookup(enrollment, request).status == "UNKNOWN"
    assert not (archive / request.operation_id / "source.json").exists()
    assert fresh().reconcile(enrollment, request).status == "SUCCEEDED"
    assert runner.saves == runner.reopens == 1


def test_invalid_save_blocks_detached_and_unbound_operations_cannot_start(tmp_path: Path):
    fresh, runner, enrollment, request, source, _ = setup_provider(tmp_path)
    wrong = request.model_copy(update={"conditions_sha256": "f" * 64})
    with pytest.raises(ValueError, match="differs from its enrolled stage"):
        fresh().submit_once(enrollment, wrong)
    assert runner.saves == runner.reopens == 0
    runner.save_edge = GeometrySaveBytes(
        baseline=source.baseline.path.read_bytes(),
        saved=source.saved.path.read_bytes().replace(b'"saved"', b'"reopened"', 1),
    )
    with pytest.raises(ValueError, match="save identity"):
        fresh().submit_once(enrollment, request)
    assert runner.saves == runner.reopens == 0
    with pytest.raises(ValueError, match="not verified"):
        fresh().analysis_evidence(request.operation_id, "ac")
