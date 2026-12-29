"""Opt-in deployed dispatcher, fixed SKILL assets and native phase custody."""

import hashlib
import io
import re
import tokenize
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_prelayout_geometry_source import put, source_files
from test_prelayout_native import fixture

from cadence_mcp_bridge.native_runtime import source_assets
from cadence_mcp_bridge.prelayout_geometry_assets import (
    GeometryAdmissionProfile,
    geometry_phase_assets,
    prepare_geometry_approval_assets,
)
from cadence_mcp_bridge.prelayout_geometry_executor import (
    MultiGeometryProvider,
    MultiGeometryScope,
    OwnedGeometryJob,
)


def prepared_frame(tmp_path: Path):
    definition, request, enrollment, source = source_files(tmp_path)
    job = OwnedGeometryJob(
        registration=source.registration,
        child=source.child,
        binding=source.binding,
        copy_receipt=put(tmp_path / "copy-proof", b'{"fixture":"copy"}'),
        preservation=source.preservation,
        original_dc=source.dc.original_input,
        original_ac=source.ac.original_input,
        approval_sha256="2" * 64,
        writer_limit_bytes=2 << 20,
    )
    stub = SimpleNamespace()
    from cadence_mcp_bridge.analysis_store import AnalysisStore

    provider = MultiGeometryProvider(
        definition,
        {request.operation_id: job},
        stub,
        AnalysisStore(tmp_path / "db"),
        tmp_path,
        managed_root="/vm/work/.cadence_mcp",
    )
    _, _, _, scope, _, _ = provider._package(enrollment, request)
    guest = {"__name__": "_test_registered_geometry_guest"}
    exec(compile(source_assets(prelayout_geometry=True)["provider.py"], "provider", "exec"), guest)
    canonical = guest["canonical"]
    scope_doc = scope.model_dump(mode="json")
    frame = {
        "schema_version": 1,
        "endpoint": "prelayout_geometry_v1",
        "action": "preflight",
        "runtime_manifest_sha256": enrollment.runner_sha256,
        "identity_manifest_sha256": "4" * 64,
        "context_sha256": "5" * 64,
        "resource_domain_sha256": "6" * 64,
        "ledger_ref": "result-reservations.json",
        "operation_id": request.operation_id,
        "scope_sha256": hashlib.sha256(canonical(scope_doc)).hexdigest(),
        "scope": scope_doc,
        "arguments": {},
    }

    def pin(pattern, value):
        if not re.fullmatch(pattern, value):
            raise ValueError("invalid token")

    ops = SimpleNamespace(
        sha=lambda val: pin(r"[a-f0-9]{64}", val),
        uuid=lambda val: pin(r"[a-f0-9-]{36}", val),
    )
    return guest, frame, ops


def test_only_opt_in_bundle_changes_provider_source():
    old, enabled = source_assets(), source_assets(prelayout_geometry=True)
    assert old.keys() == enabled.keys()
    assert {name for name in old if old[name] != enabled[name]} == {"provider.py"}
    assert b"prelayout_geometry_v1" not in old["provider.py"]
    assert b"geometry_dispatch(here, expected, manifest, assets, profile)" in enabled["provider.py"]
    tokens = tokenize.tokenize(io.BytesIO(enabled["provider.py"]).readline)
    assert not any(
        token.type == tokenize.STRING and token.string[:2].lower() == "rb" for token in tokens
    )


def test_public_geometry_ledger_ref_resolves_to_the_stock_private_counter():
    guest = {"__name__": "_test_registered_geometry_guest"}
    exec(compile(source_assets(prelayout_geometry=True)["provider.py"], "provider", "exec"), guest)
    from cadence_mcp_bridge import _shared_reservations as accounting

    matches = guest["_g_ledger_matches"]
    assert matches("shared-ledger", "sim-mcp-v2-jobs/counter.json", accounting)
    assert not matches("sim-mcp-v2-jobs/counter.json", "sim-mcp-v2-jobs/counter.json", accounting)
    assert not matches("shared-ledger", "jobs/unrelated-counter.json", accounting)


def test_two_phases_have_balanced_fixed_only_templates():
    registration, _, _, plan, binding, *_ = fixture()
    assets = geometry_phase_assets(registration, plan, binding, "AmplifierTb")
    edit, read = assets["edit.il"], assets["reopen.il"]
    for raw in (edit, read):
        nesting = 0
        for char in re.sub(rb'"(?:[^"\\\n]|\\.)*"|;[^\n]*', b"", raw):
            if char == ord("("):
                nesting += 1
            if char == ord(")"):
                nesting -= 1
                assert nesting >= 0
        assert nesting == 0
        assert b"NHOLD" in raw and b"OWNED_COMMAND" not in raw
    assert edit.count(b"@GEOMETRY_EDIT_SOURCE@") == 1
    assert b"dbSave(cv)" in edit and b"mcpPrelayoutApplyOwned(cv)" in edit
    assert read.count(b"@GEOMETRY_FIXED_HNL@") == 1
    assert b"dbSave(" not in read and b"dbPurge(" not in read and b"sevRun" not in read


def test_closed_guest_endpoint_rejects_other_runner_spend_or_arguments(tmp_path: Path):
    guest, frame, ops = prepared_frame(tmp_path)
    validator = guest["_g_request"]
    canonical = guest["canonical"]

    def check(value):
        return validator(
            canonical(value),
            frame["runtime_manifest_sha256"],
            frame["identity_manifest_sha256"],
            ops,
        )

    assert check(frame) == frame
    with pytest.raises(ValueError, match="runtime_binding"):
        check(dict(frame, runtime_manifest_sha256="f" * 64))
    with pytest.raises(ValueError, match="closed_fields"):
        check(dict(frame, arguments={"cmd": "something"}))
    illegal = dict(frame["scope"], max_reservations=1)
    illegal_sha = hashlib.sha256(canonical(illegal)).hexdigest()
    with pytest.raises(ValueError, match="finite_scope"):
        check(dict(frame, scope=illegal, scope_sha256=illegal_sha))
    with pytest.raises(ValueError, match="closed_fields"):
        check(dict(frame, action="edit_save", arguments={"program_base64": "valid-looking"}))


def test_local_approval_and_guest_agree_on_nonrecursive_scope_digest(tmp_path: Path):
    guest, frame, ops = prepared_frame(tmp_path)
    registration, _, _, plan, *_ = fixture()
    scope = MultiGeometryScope.model_validate(frame["scope"])
    profile = GeometryAdmissionProfile(
        context_sha256=frame["context_sha256"],
        resource_domain_sha256=frame["resource_domain_sha256"],
        identity_manifest_sha256=frame["identity_manifest_sha256"],
        ledger_ref=frame["ledger_ref"],
        valid_until_unix=2000,
        owned_library_path="/vm/operator/cds_work/Owned",
        owned_bench_cell="AmplifierTb",
        owned_ade_path="/vm/operator/cds_work/OwnedADE",
        owned_symbol_sha256="a" * 64,
        owned_ade_sha256="b" * 64,
        copy_complete_sha256="c" * 64,
        source_trees={"/vm/operator/cds_work/Original": "d" * 64},
        source_dc_analysis_id="fixture-dc",
        source_ac_analysis_id="fixture-ac",
        retained_policy_sha256="e" * 64,
    )
    actual, files = prepare_geometry_approval_assets(scope, registration, plan, profile)
    frame["scope"] = actual.model_dump(mode="json")
    grant_path = "/vm/operator/cds_work/.cadence_mcp/prelayout-geometry-grants-v1/"
    grant_path += actual.approval_sha256
    guest["read"] = lambda path: files[path.rsplit("/", 1)[-1]]
    guest["_g_absolute"] = lambda path: path
    ops.private = lambda *args: None
    slot, original = guest["_g_approval"](
        frame,
        "/vm/operator/cds_work/.cadence_mcp",
        ops,
        1000,
        True,
    )
    assert slot == grant_path
    assert original["edit_template_sha256"] == hashlib.sha256(files["edit.il"]).hexdigest()
    with pytest.raises(ValueError, match="dedicated_approval"):
        guest["_g_approval"](frame, "/vm/operator/cds_work/.cadence_mcp", ops, 2001, True)
    assert (
        guest["_g_approval"](frame, "/vm/operator/cds_work/.cadence_mcp", ops, 2001, False)[1]
        == original
    )
    frame["scope"]["writer_limit_bytes"] += 1
    with pytest.raises(ValueError, match="dedicated_approval"):
        guest["_g_approval"](frame, "/vm/operator/cds_work/.cadence_mcp", ops, 1000, True)


def test_lookup_never_creates_phase_and_original_bytes_require_exact_predecessor(
    tmp_path: Path,
):
    guest, frame, _ = prepared_frame(tmp_path)
    canonical = guest["canonical"]
    folder = tmp_path / "managed"
    folder.mkdir()
    phase = guest["_GeometryAction"]
    loaded = {
        key: SimpleNamespace(JOBS="native-mcp-v1-jobs")
        for key in ("operations", "reservations", "copying", "confirmation", "probe")
    }
    action = phase(
        frame,
        canonical(frame),
        {"paths": {"managed_root": str(folder)}},
        frame["runtime_manifest_sha256"],
        {},
        None,
        None,
        loaded,
    )
    assert action._receipt("edit", guest["_G_SAVE"]) is None
    assert not list(folder.iterdir())
    old = Path(action._phase("edit"))
    old.mkdir(parents=True)
    kept = {"baseline": b'{"old":"original"}', "saved": b'{"saved":"original"}'}
    for name, value in kept.items():
        (old / f"{name}.json").write_bytes(value)
    (old / "intent.json").write_bytes(
        canonical(
            {
                "scope_sha256": frame["scope_sha256"],
                "operation_id": frame["operation_id"],
                "phase": "edit",
                "previous": None,
            }
        )
    )
    (old / "complete.json").write_bytes(
        canonical({name: hashlib.sha256(value).hexdigest() for name, value in kept.items()})
    )
    # These synthetic opaque files stand for already-durable stock phase output.
    guest["read"] = lambda path: Path(path).read_bytes()
    assert action._receipt("edit", guest["_G_SAVE"]) == kept
    (old / "saved.json").write_bytes(b"altered")
    with pytest.raises(ValueError, match="retained_leaf"):
        action._receipt("edit", guest["_G_SAVE"])
