"""Conserved real-file accounting/policy transitions on disposable domains only."""

import json
from pathlib import Path

import pytest
from test_domain_provisioning import domain as domain
from test_domain_provisioning import request
from test_shared_reservations import binding, job, snapshot
from test_shared_reservations import root as root

from cadence_mcp_bridge import _domain_migration as migration
from cadence_mcp_bridge import _runner_bootstrap as installer
from cadence_mcp_bridge import _shared_reservations as ledger
from cadence_mcp_bridge import domain_provisioning
from cadence_mcp_bridge.__main__ import build_parser
from cadence_mcp_bridge.environments import load_environment


def upgrade(root):
    manifest = ledger.read(str(root / ledger.REGISTRY / "manifest.json"))
    record = dict(
        schema_version=6,
        kind="EXPLICIT_RETAINED_RESULT_LIMIT_16GIB",
        root_sha256=manifest["root_sha256"],
        resource_domain_sha256=manifest["resource_domain_sha256"],
        identity_manifest_sha256=ledger.digest(ledger.canonical(manifest)),
        policy_sha256=ledger.RESULT_POLICY_SHA,
        baseline=ledger.read(str(root / ledger.LEDGER)),
        plan_sha256="e" * 64,
        operator_authority="SYNTHETIC FIXTURE ONLY NOT HUMAN CONSENT",
    )
    ledger.write_new(str(root / ledger.REGISTRY / ledger.RESULT_POLICY_FILE), record)
    return manifest


@pytest.mark.parametrize("upgraded", [False, True])
def test_crossing_old_limit_requires_explicit_policy_and_preserves_replay(root, upgraded):
    if upgraded:
        upgrade(root)
    permit = binding(
        root,
        max_attempts=10,
        max_reserved_bytes=10 * ledger.LEGACY_RESERVATION,
        reserve_bytes=ledger.LEGACY_RESERVATION,
    )
    for _ in range(6):
        ledger.reserve(str(root), job(root), permit)
    before = snapshot(root)
    op = job(root)
    if not upgraded:
        with pytest.raises(ValueError, match="cumulative_capacity"):
            ledger.reserve(str(root), op, permit)
        for path, raw in before.items():
            assert (root / path).read_bytes() == raw
    else:
        result = ledger.reserve(str(root), op, permit)
        used = ledger.read(str(root / ledger.LEDGER))
        assert used["count"] == 89 and used["result_reserved_bytes"] > ledger.CEILING_BYTES
        after = snapshot(root)
        assert ledger.reserve(str(root), op, permit) == result
        assert snapshot(root) == after
        (root / ledger.REGISTRY / ledger.RESULT_POLICY_FILE).unlink()  # Disposable fixture only.
        with pytest.raises(ValueError, match="counter_policy_capacity"):
            ledger.lookup(str(root), op, permit)
        assert ledger.read(str(root / ledger.LEDGER)) == used


@pytest.mark.parametrize(
    "field,value",
    [
        ("policy_sha256", "0" * 64),
        ("identity_manifest_sha256", "0" * 64),
        ("operator_authority", ""),
        ("schema_version", True),
        ("resource_domain_sha256", "0" * 64),
    ],
)
def test_policy_tampering_rejects_without_spending(root, field, value):
    upgrade(root)
    path = root / ledger.REGISTRY / ledger.RESULT_POLICY_FILE
    record = ledger.read(str(path))
    record[field] = value
    path.write_bytes(ledger.canonical(record))
    op = job(root)
    before = snapshot(root)
    with pytest.raises(ValueError, match="retained_policy_binding"):
        ledger.reserve(str(root), op, binding(root))
    assert snapshot(root) == before


def setup_registered(domain, monkeypatch):
    root, value, _, _ = domain
    migration.apply(request(domain), "a" * 64)
    home = root.parent / "home"
    home.mkdir(mode=0o700)
    index_dir = home / ".cadence_mcp-domain"
    index_dir.mkdir(mode=0o700)
    anchor = ledger.read(str(root / ledger.REGISTRY / "manifest.json"))
    ledger.write_new(
        str(index_dir / "manifest.json"),
        dict(
            schema_version=1,
            root=str(root),
            resource_domain_sha256=anchor["resource_domain_sha256"],
            identity_manifest_sha256=ledger.digest(ledger.canonical(anchor)),
            plan_sha256="b" * 64,
        ),
    )
    monkeypatch.setattr(migration.os.path, "expanduser", lambda _: str(index_dir / "manifest.json"))
    return root, value


def test_apply_repeat_and_interrupted_postcheck_preserve_existing_files(domain, monkeypatch):
    root, value = setup_registered(domain, monkeypatch)
    before = snapshot(root)
    proposal = migration.result_limit_plan(value, "a" * 64)
    assert snapshot(root) == before
    req = dict(
        plan=proposal["plan"],
        expected_plan_sha256=proposal["plan_sha256"],
        operator_authority="SYNTHETIC NOT USER APPROVAL",
    )
    original = ledger.effective_policy

    def fail_after_write(*args):
        if (root / ledger.REGISTRY / ledger.RESULT_POLICY_FILE).exists():
            raise OSError("synthetic interrupted postcheck")
        return original(*args)

    monkeypatch.setattr(ledger, "effective_policy", fail_after_write)
    with pytest.raises(OSError, match="interrupted"):
        migration.apply_result_limit(req, "a" * 64)
    monkeypatch.setattr(ledger, "effective_policy", original)
    result = migration.apply_result_limit(req, "a" * 64)
    assert result["created"] is False and result["result_ceiling_bytes"] == 17179869184
    assert result["execution_authorized"] is False and result["ledger_modified"] is False
    for path, raw in before.items():
        assert (root / path).read_bytes() == raw
    after = snapshot(root)
    assert migration.apply_result_limit(req, "a" * 64)["created"] is False
    assert snapshot(root) == after


def test_consumption_after_plan_rejects_without_reset(domain, monkeypatch):
    root, value = setup_registered(domain, monkeypatch)
    proposal = migration.result_limit_plan(value, "a" * 64)
    req = dict(
        plan=proposal["plan"],
        expected_plan_sha256=proposal["plan_sha256"],
        operator_authority="SYNTHETIC NOT USER APPROVAL",
    )
    counter = ledger.read(str(root / ledger.LEDGER))
    counter["count"] += 1
    counter["result_reserved_bytes"] += ledger.LEGACY_RESERVATION
    (root / ledger.LEDGER).write_bytes(ledger.canonical(counter))
    before = snapshot(root)
    with pytest.raises(ValueError, match="snapshot_drift"):
        migration.apply_result_limit(req, "a" * 64)
    assert snapshot(root) == before


def test_current_policy_record_binds_latest_limits_and_preserves_prior_files():
    policy_dir = Path(__file__).resolve().parents[2] / "docs/policy"
    record = json.loads((policy_dir / "PHASE_RESULT_LIMIT_V6.json").read_bytes())
    assert ledger.digest(ledger.canonical(record)) == ledger.RESULT_POLICY_SHA
    assert record["max_new_results_bytes"] == 17179869184
    assert record["max_spectre_attempts"] == 500
    assert record["maximum_corrections_same_change"] == 20
    assert ledger.CEILING_BYTES == 10737418240
    assert (
        json.loads((policy_dir / "PHASE_RESULT_LIMIT_V4.json").read_bytes())[
            "max_new_results_bytes"
        ]
        == 10737418240
    )


@pytest.mark.parametrize("failure", ["partial", "file_fsync", "after_rename"])
def test_policy_publication_interruption_retains_evidence_and_same_plan_recovers(
    domain, monkeypatch, failure
):
    root, value = setup_registered(domain, monkeypatch)
    before = snapshot(root)
    proposal = migration.result_limit_plan(value, "a" * 64)
    request = dict(
        plan=proposal["plan"],
        expected_plan_sha256=proposal["plan_sha256"],
        operator_authority="SYNTHETIC NOT USER APPROVAL",
    )
    final = root / ledger.REGISTRY / ledger.RESULT_POLICY_FILE
    original_write, original_rename = installer.exclusive, migration.os.rename

    def fail_write(path, data, *args, **kwargs):
        if Path(path).name.startswith(".result-policy-v6-"):
            if failure == "partial":
                Path(path).write_bytes(data[:7])
                Path(path).chmod(0o600)
                raise OSError("synthetic partial policy")
            original_write(path, data, *args, **kwargs)
            raise OSError("synthetic policy file fsync failure")
        return original_write(path, data, *args, **kwargs)

    def fail_rename(source, target):
        original_rename(source, target)
        if Path(target) == final:
            raise OSError("synthetic after policy rename")

    if failure == "after_rename":
        monkeypatch.setattr(migration.os, "rename", fail_rename)
    else:
        monkeypatch.setattr(installer, "exclusive", fail_write)
    with pytest.raises(OSError, match="synthetic"):
        migration.apply_result_limit(request, "a" * 64)
    retained = {p.name: p.read_bytes() for p in root.glob(".result-policy-v6-*")}
    assert final.exists() == (failure == "after_rename")
    if failure != "after_rename":
        assert len(retained) == 1
        # Incomplete private evidence never enters the strict reservation index.
        assert (
            ledger.effective_policy(str(root), proposal["plan"]["anchor"])["result_ceiling_bytes"]
            == ledger.CEILING_BYTES
        )
    monkeypatch.setattr(installer, "exclusive", original_write)
    monkeypatch.setattr(migration.os, "rename", original_rename)
    recovered = migration.apply_result_limit(request, "a" * 64)
    assert recovered["created"] == (failure != "after_rename")
    assert recovered["result_ceiling_bytes"] == 17179869184
    assert {p.name: p.read_bytes() for p in root.glob(".result-policy-v6-*")} == retained
    for name, data in before.items():
        assert (root / name).read_bytes() == data
    assert not migration.apply_result_limit(request, "a" * 64)["created"]


def test_cross_directory_policy_publication_syncs_destination_before_source(domain, monkeypatch):
    root, value = setup_registered(domain, monkeypatch)
    proposal = migration.result_limit_plan(value, "a" * 64)
    request = dict(
        plan=proposal["plan"],
        expected_plan_sha256=proposal["plan_sha256"],
        operator_authority="SYNTHETIC NOT USER APPROVAL",
    )
    after_rename, calls = [], []
    original_rename, original_sync = migration.os.rename, ledger.sync_directory

    def rename(source, target):
        original_rename(source, target)
        if Path(target).name == ledger.RESULT_POLICY_FILE:
            after_rename.append(True)

    def sync(path):
        if after_rename:
            calls.append(Path(path))
        return original_sync(path)

    monkeypatch.setattr(migration.os, "rename", rename)
    monkeypatch.setattr(ledger, "sync_directory", sync)
    monkeypatch.setattr(installer, "_sync_directory", sync)
    migration.apply_result_limit(request, "a" * 64)
    assert calls[:2] == [root / ledger.REGISTRY, root]
    assert calls[-1] == root / ledger.REGISTRY


@pytest.fixture
def retained_v7_domain(domain, monkeypatch):
    root, value = setup_registered(domain, monkeypatch)
    upgrade(root)
    value["limits"]["result_reserved_bytes"] = ledger.MAX_POLICY_BYTES
    anchor = ledger.read(str(root / ledger.REGISTRY / "manifest.json"))
    anchor_sha = ledger.digest(ledger.canonical(anchor))
    pointer = "7" * 64
    ledger.write_new(str(root / "active-native-provider.json"),
                     dict(schema_version=1, manifest_sha256=pointer))
    history = root / "native-provider-history"
    history.mkdir(mode=0o700)
    ledger.write_new(
        str(history / (pointer + ".json")),
        dict(schema_version=1, manifest_sha256=pointer, identity_manifest_sha256=anchor_sha,
             operator_authority="SYNTHETIC FIXTURE ONLY"),
    )
    monkeypatch.setattr(migration, "profile", lambda _profile, _limit: str(root))
    monkeypatch.setattr(migration, "retained_v7_quiet", lambda _: None)
    monkeypatch.setattr(ledger, "free_bytes", lambda _: 64 * 1024**3)
    permit = binding(
        root, resource_domain_sha256=anchor["resource_domain_sha256"],
        max_attempts=56, max_reserved_bytes=56 * ledger.LEGACY_RESERVATION,
        reserve_bytes=ledger.LEGACY_RESERVATION,
    )
    last = dict(permit, reserve_bytes=8 * 1024**2)
    counter = ledger.read(str(root / ledger.LEDGER))
    for command in [permit] * 54 + [last, last]:
        previous = job(root)
        after = dict(
            counter,
            count=counter["count"] + 1,
            result_reserved_bytes=counter["result_reserved_bytes"] + command["reserve_bytes"],
        )
        intent = dict(schema_version=1, operation_id=previous, binding=command,
                      before=counter, after=after)
        old_receipt = ledger.receipt_for(intent)
        work = root / ledger.JOBS / previous / "work"
        ledger.write_new(str(root / ledger.REGISTRY / (previous + ".json")), intent)
        ledger.write_new(str(work / "reservation-intent.json"), intent)
        ledger.write_new(str(work / "reservation-receipt.json"), old_receipt)
        ledger.write_new(str(work / "attempt-reserved"), after)
        counter = after
    (root / ledger.LEDGER).write_bytes(ledger.canonical(counter))
    assert counter == ledger.RESULT_POLICY_V7_BASELINE
    return root, value, anchor, previous, last, old_receipt


def test_v7_populated_audit_publish_recovery_admission_and_replay(retained_v7_domain, monkeypatch):
    root, value, _, previous, permit, old_receipt = retained_v7_domain
    request = dict(
        plan=None, expected_plan_sha256=None, operator_authority="SYNTHETIC V7 TEST SCOPE",
    )
    successor = root / ledger.REGISTRY / ledger.RESULT_POLICY_V7_FILE
    new_permit = dict(permit, grant_sha256="5" * 64, max_attempts=2,
                      max_reserved_bytes=256 * 1024**2, reserve_bytes=128 * 1024**2)
    first = job(root)
    second = job(root)
    before = snapshot(root)
    with pytest.raises(ValueError, match="cumulative_capacity"):
        ledger.reserve(str(root), first, new_permit)
    proposal = migration.result_limit_v7_plan(value, "a" * 64)
    assert proposal["plan"]["snapshot"]["transaction_count"] == 56
    assert snapshot(root) == before
    request.update(plan=proposal["plan"], expected_plan_sha256=proposal["plan_sha256"])

    rename = migration.os.rename

    def interrupted_after_rename(source, target):
        rename(source, target)
        if Path(target) == successor:
            raise OSError("synthetic interruption after publishing v7")

    monkeypatch.setattr(migration.os, "rename", interrupted_after_rename)
    with pytest.raises(OSError, match="synthetic interruption"):
        migration.apply_result_limit_v7(request, "a" * 64)
    monkeypatch.setattr(migration.os, "rename", rename)
    result = migration.apply_result_limit_v7(request, "a" * 64)
    assert result["created"] is False
    assert result["result_ceiling_bytes"] == ledger.RESULT_POLICY_V7_BYTES
    assert result["reservation_cost"] == 0 and result["ledger_modified"] is False
    assert result["policy_receipt_sha256"] == ledger.digest(successor.read_bytes())
    assert migration.apply_result_limit_v7(request, "a" * 64) == result
    for path, raw in before.items():
        assert (root / path).read_bytes() == raw
    assert ledger.lookup(str(root), previous, permit) == old_receipt
    assert ledger.reserve(str(root), first, new_permit)["after"]["result_reserved_bytes"] > (
        ledger.MAX_POLICY_BYTES
    )
    receipt = ledger.reserve(str(root), second, new_permit)
    assert receipt["after"]["count"] == 140
    assert receipt["after"]["result_reserved_bytes"] == 17331912704
    after = snapshot(root)
    assert ledger.reserve(str(root), second, new_permit) == receipt
    assert ledger.lookup(str(root), previous, permit) == old_receipt
    with pytest.raises(ValueError, match="baseline_drift"):
        migration.apply_result_limit_v7(request, "a" * 64)
    other = job(root)
    with pytest.raises(ValueError, match="cumulative_capacity"):
        ledger.reserve(str(root), other, dict(new_permit, grant_sha256="6" * 64))
    assert snapshot(root) == after


def test_v7_rejects_scope_drift_and_broken_predecessor(retained_v7_domain):
    root, value, anchor, _, _, _ = retained_v7_domain
    proposal = migration.result_limit_v7_plan(value, "a" * 64)
    request = dict(plan=proposal["plan"], expected_plan_sha256=proposal["plan_sha256"],
                   operator_authority="SYNTHETIC V7 TEST SCOPE")
    prior = root / ledger.REGISTRY / ledger.RESULT_POLICY_FILE
    prior_record = ledger.read(str(prior))
    prior_record["operator_authority"] = "different valid predecessor content"
    prior.write_bytes(ledger.canonical(prior_record))
    before = snapshot(root)
    with pytest.raises(ValueError, match="snapshot_drift"):
        migration.apply_result_limit_v7(request, "a" * 64)
    assert snapshot(root) == before

    updated = migration.result_limit_v7_plan(value, "a" * 64)
    request.update(plan=updated["plan"], expected_plan_sha256=updated["plan_sha256"])
    assert migration.apply_result_limit_v7(request, "a" * 64)["created"]
    prior_record["operator_authority"] = "newer conflicting predecessor content"
    prior.write_bytes(ledger.canonical(prior_record))
    with pytest.raises(ValueError, match="retained_v7_binding"):
        ledger.effective_policy(str(root), anchor)


@pytest.mark.parametrize("version", range(7, 21))
def test_successor_fixed_transport_binds_both_reports(retained_v7_domain, tmp_path, monkeypatch,
                                                      version):
    root, value, anchor, previous_operation, permit, old_receipt = retained_v7_domain
    for prior_version in range(7, version):
        previous = migration.retained_successor_plan(value, "b" * 64, prior_version)
        migration.apply_retained_successor(
            dict(plan=previous["plan"], expected_plan_sha256=previous["plan_sha256"],
                 operator_authority="SYNTHETIC PRIOR"), "b" * 64, prior_version,
        )
        next_count = ledger.RETAINED_SUCCESSORS[prior_version + 1][3]["count"]
        current_count = ledger.RETAINED_SUCCESSORS[prior_version][3]["count"]
        amounts = [128 * 1024**2] * (next_count - current_count)
        if prior_version in (10, 11):
            amounts[-1] = 4 * 1024**2  # Separate v10 retry and v11 L200 DC.
        elif prior_version in (12, 13, 15):
            amounts = [4 * 1024**2] * (next_count - current_count)  # Retained 4 MiB analyses.
        elif prior_version == 14:
            amounts = [4 * 1024**2] * 19 + [size * 1024**2 for size in (16, 12, 5)]
        grant = dict(
            permit,
            grant_sha256=ledger.digest(f"fixture-v{prior_version}".encode("ascii")),
            max_attempts=len(amounts),
            max_reserved_bytes=sum(amounts),
        )
        if prior_version >= 16:
            # v17 and v18 consumed only their short experiment before the next migration.
            seq = {16: ledger.RESULT_POLICY_V16_SEQUENCE, 17: ledger.RESULT_POLICY_V17_SEQUENCE,
                   18: ledger.RESULT_POLICY_V18_SEQUENCE,
                   19: ledger.RESULT_POLICY_V19_SEQUENCE}[prior_version][:next_count-current_count]
            for op, amount in seq:
                (root / ledger.JOBS / op / "work").mkdir(parents=True, mode=0o700)
                ledger.reserve(str(root), op, dict(grant, reserve_bytes=amount))
        else:
            for amount in amounts:
                ledger.reserve(str(root), job(root), dict(grant, reserve_bytes=amount))
        value["limits"]["result_reserved_bytes"] = ledger.RETAINED_SUCCESSORS[prior_version][2]
    plan_action = f"plan-result-limit-v{version}"
    apply_action = f"apply-result-limit-v{version}"
    flags = {f"result_limit_v{version}": True}
    _, _, helper = domain_provisioning.contents()
    profile = tmp_path / "profile.json"
    profile.write_bytes(ledger.canonical(value))
    plan_path = tmp_path / "plan.json"
    receipt_path = tmp_path / "receipt.json"
    monkeypatch.setattr(domain_provisioning.shutil, "which", lambda _: "ssh.exe")
    seen = []

    def transport(argv, payload, environment, **bounds):
        action = argv[-2]
        seen.append(action)
        assert argv[-1] == helper and "StrictHostKeyChecking=yes" in argv
        assert plan_action in argv[-4]
        assert bounds == {"timeout": 60, "limit": 262144}
        request = json.loads(payload)
        if action == plan_action:
            result = migration.retained_successor_plan(request, helper, version)
        else:
            assert action == apply_action
            result = migration.apply_retained_successor(request, helper, version)
        return 0, ledger.canonical(result), b""

    before = snapshot(root)
    monkeypatch.setattr(domain_provisioning, "run_fixed", transport)
    environment, _ = load_environment(profile)
    for action in (plan_action, apply_action):
        with pytest.raises(ValueError, match="fixed_domain_entry_not_bound"):
            domain_provisioning._transport(environment, b"", helper, action, tmp_path / "no-entry")
    assert not seen
    plan = domain_provisioning.prepare(profile, plan_path, helper, **flags)
    assert snapshot(root) == before
    result = domain_provisioning.apply_existing(
        profile, plan_path, receipt_path, plan["plan_sha256"], helper,
        "SYNTHETIC FIXTURE ONLY", **flags,
    )
    assert result["created"] is True and result["ledger_modified"] is False
    assert seen == [plan_action, apply_action]
    for name, raw in before.items():
        assert (root / name).read_bytes() == raw

    def tampered_transport(*args, **kwargs):
        result = json.loads(receipt_path.read_bytes())
        result["policy_receipt_sha256"] = "0" * 64
        return 0, ledger.canonical(result), b""

    monkeypatch.setattr(domain_provisioning, "run_fixed", tampered_transport)
    with pytest.raises(ValueError, match="result_limit_apply_receipt_binding"):
        domain_provisioning.apply_existing(
            profile, plan_path, tmp_path / "bad-receipt.json", plan["plan_sha256"], helper,
            "SYNTHETIC FIXTURE ONLY", **flags,
        )
    assert not (tmp_path / "bad-receipt.json").exists()
    if version >= 11:
        _, _, ceiling, baseline, prior_name, _ = ledger.RETAINED_SUCCESSORS[version]
        assert result["result_ceiling_bytes"] == ceiling
        assert result["reservation_cost"] == 0 and result["execution_authorized"] is False
        assert ledger.lookup(str(root), previous_operation, permit) == old_receipt
        assert ledger.read(str(root / ledger.LEDGER)) == baseline
        wire_plan = json.loads(plan_path.read_bytes())["plan"]
        request = dict(plan=wire_plan, expected_plan_sha256=plan["plan_sha256"],
                       operator_authority="SYNTHETIC FIXTURE ONLY")
        after = snapshot(root)
        replay = migration.apply_retained_successor(request, helper, version)
        assert replay == {k: v for k, v in result.items() if k != "remote_contact"} | {
            "created": False,
        }
        assert snapshot(root) == after
        if version >= 16:
            sequence = {16: ledger.RESULT_POLICY_V16_SEQUENCE,
                        17: ledger.RESULT_POLICY_V17_SEQUENCE,
                        18: ledger.RESULT_POLICY_V18_SEQUENCE,
                        19: ledger.RESULT_POLICY_V19_SEQUENCE,
                        20: ledger.RESULT_POLICY_V20_SEQUENCE}[version]
            long = sequence[-1]
            for operation, _size in sequence:
                (root / ledger.JOBS / operation / "work").mkdir(parents=True, mode=0o700)

            def scoped(amount):
                return dict(permit, grant_sha256=ledger.digest(str(amount).encode()),
                            reserve_bytes=amount, max_attempts=1, max_reserved_bytes=amount)

            with pytest.raises(ValueError, match=f"v{version}_sequence"):
                ledger.reserve(str(root), long[0], scoped(long[1]))
            if version == 18:
                previous_long, amount = ledger.RESULT_POLICY_V17_SEQUENCE[1]
                (root / ledger.JOBS / previous_long / "work").mkdir(parents=True, mode=0o700)
                with pytest.raises(ValueError, match="v18_sequence"):
                    ledger.reserve(str(root), previous_long, scoped(amount))
            for number, (operation, size) in enumerate(sequence, baseline["count"] + 1):
                scope = dict(scoped(size), grant_sha256=ledger.digest(operation.encode("ascii")))
                receipt = ledger.reserve(str(root), operation, scope)
                assert ledger.reserve(str(root), operation, scope) == receipt
                assert ledger.lookup(str(root), operation, scope) == receipt
                assert ledger.read(str(root / ledger.LEDGER))["count"] == number
            assert ledger.read(str(root / ledger.LEDGER))["result_reserved_bytes"] == ceiling
            with pytest.raises(ValueError, match=f"v{version}_sequence"):
                ledger.reserve(str(root), job(root), scoped(65536))
        prior = root / ledger.REGISTRY / prior_name
        prior.rename(tmp_path / "unavailable-predecessor.json")
        with pytest.raises(ValueError, match=f"retained_v{version}_predecessor"):
            ledger.effective_policy(str(root), anchor)


def test_v11_policy_identity_and_cli_action_choices():
    proposal = {
        "schema_version": 11,
        "kind": "EXPLICIT_RETAINED_RESULT_LIMIT_V11",
        "attempt_ceiling": 500,
        "previous_policy_sha256": ledger.RESULT_POLICY_V10_SHA,
        "baseline": ledger.RESULT_POLICY_V11_BASELINE,
        "result_ceiling_bytes": ledger.RESULT_POLICY_V11_BYTES,
    }
    assert ledger.digest(ledger.canonical(proposal)) == ledger.RESULT_POLICY_V11_SHA
    assert ledger.RESULT_POLICY_V11_BYTES - ledger.RESULT_POLICY_V10_BYTES == 13 * 1024**2
    parser = build_parser()
    for action in ("plan-result-limit-v11", "apply-result-limit-v11"):
        with pytest.raises(SystemExit) as exc:
            parser.parse_args(["domain", action, "--help"])
        assert exc.value.code == 0


def test_v12_policy_identity_and_cli_action_choices():
    proposal = {
        "schema_version": 12,
        "kind": "EXPLICIT_RETAINED_RESULT_LIMIT_V12",
        "attempt_ceiling": 500,
        "previous_policy_sha256": ledger.RESULT_POLICY_V11_SHA,
        "baseline": {"campaign_id": "AUTO-PHASE-01", "count": 148,
                     "result_reserved_bytes": 18_145_607_680},
        "result_ceiling_bytes": 18_200_133_632,
    }
    assert proposal["baseline"] == ledger.RESULT_POLICY_V12_BASELINE
    assert ledger.digest(ledger.canonical(proposal)) == ledger.RESULT_POLICY_V12_SHA
    assert ledger.RESULT_POLICY_V12_BYTES - ledger.RESULT_POLICY_V11_BYTES == 16 * 1024**2
    parser = build_parser()
    for action in ("plan-result-limit-v12", "apply-result-limit-v12"):
        with pytest.raises(SystemExit) as exc:
            parser.parse_args(["domain", action, "--help"])
        assert exc.value.code == 0


def test_v13_policy_identity_and_cli_action_choices():
    proposal = {
        "schema_version": 13,
        "kind": "EXPLICIT_RETAINED_RESULT_LIMIT_V13",
        "attempt_ceiling": 500,
        "previous_policy_sha256": ledger.RESULT_POLICY_V12_SHA,
        "baseline": {"campaign_id": "AUTO-PHASE-01", "count": 151,
                     "result_reserved_bytes": 18_158_190_592},
        "result_ceiling_bytes": 18_222_153_728,
    }
    assert proposal["baseline"] == ledger.RESULT_POLICY_V13_BASELINE
    assert ledger.digest(ledger.canonical(proposal)) == ledger.RESULT_POLICY_V13_SHA
    assert ledger.RESULT_POLICY_V13_BYTES - ledger.RESULT_POLICY_V12_BYTES == 21 * 1024**2
    parser = build_parser()
    for action in ("plan-result-limit-v13", "apply-result-limit-v13"):
        with pytest.raises(SystemExit) as exc:
            parser.parse_args(["domain", action, "--help"])
        assert exc.value.code == 0


def test_v14_policy_identity_and_cli_action_choices():
    proposal = {
        "schema_version": 14,
        "kind": "EXPLICIT_RETAINED_RESULT_LIMIT_V14",
        "attempt_ceiling": 500,
        "previous_policy_sha256": ledger.RESULT_POLICY_V13_SHA,
        "baseline": {"campaign_id": "AUTO-PHASE-01", "count": 155,
                     "result_reserved_bytes": 18_174_967_808},
        "result_ceiling_bytes": 18_289_262_592,
    }
    assert proposal["baseline"] == ledger.RESULT_POLICY_V14_BASELINE
    assert ledger.digest(ledger.canonical(proposal)) == ledger.RESULT_POLICY_V14_SHA
    assert ledger.RESULT_POLICY_V14_BYTES - ledger.RESULT_POLICY_V13_BYTES == 64 * 1024**2
    parser = build_parser()
    for action in ("plan-result-limit-v14", "apply-result-limit-v14"):
        with pytest.raises(SystemExit) as exc:
            parser.parse_args(["domain", action, "--help"])
        assert exc.value.code == 0


def test_v15_policy_identity_and_cli_action_choices():
    proposal = {
        "schema_version": 15,
        "kind": "EXPLICIT_RETAINED_RESULT_LIMIT_V15",
        "attempt_ceiling": 500,
        "previous_policy_sha256": ledger.RESULT_POLICY_V14_SHA,
        "baseline": {"campaign_id": "AUTO-PHASE-01", "count": 177,
                     "result_reserved_bytes": 18_289_262_592},
        "result_ceiling_bytes": 18_293_456_896,
    }
    assert proposal["baseline"] == ledger.RESULT_POLICY_V15_BASELINE
    assert ledger.digest(ledger.canonical(proposal)) == ledger.RESULT_POLICY_V15_SHA
    assert ledger.RESULT_POLICY_V15_BYTES - ledger.RESULT_POLICY_V14_BYTES == 4 * 1024**2
    parser = build_parser()
    for action in ("plan-result-limit-v15", "apply-result-limit-v15"):
        with pytest.raises(SystemExit) as exc:
            parser.parse_args(["domain", action, "--help"])
        assert exc.value.code == 0


@pytest.mark.parametrize("version,opening,sequence,prior,ceiling", [
    (16, ledger.RESULT_POLICY_V16_BASELINE, ledger.RESULT_POLICY_V16_SEQUENCE,
     ledger.RESULT_POLICY_V15_SHA, 18_302_894_080),
    (17, ledger.RESULT_POLICY_V17_BASELINE, ledger.RESULT_POLICY_V17_SEQUENCE,
     ledger.RESULT_POLICY_V16_SHA, 18_312_331_264),
    (18, ledger.RESULT_POLICY_V18_BASELINE, ledger.RESULT_POLICY_V18_SEQUENCE,
     ledger.RESULT_POLICY_V17_SHA, 18_316_525_568),
])
def test_policy_pins_two_ordered_one_use_reservations_and_cli(version, opening, sequence,
                                                              prior, ceiling):
    baseline = opening
    count = {16: 178, 17: 180, 18: 181}[version]
    assert baseline == dict(campaign_id="AUTO-PHASE-01", count=count,
                            result_reserved_bytes=ceiling - 9 * 1024**2)
    first, second = sequence
    assert first[1] == 4 * 1024**2 and second[1] == 5 * 1024**2
    proposal = dict(
        schema_version=version, kind=f"EXPLICIT_RETAINED_RESULT_LIMIT_V{version}",
        attempt_ceiling=500,
        previous_policy_sha256=prior, baseline=baseline,
        reservation_sequence=sequence, result_ceiling_bytes=ceiling,
    )
    assert ledger.digest(ledger.canonical(proposal)) == ledger.RETAINED_SUCCESSORS[version][1]
    ledger.check_ordered_slot(version, count, *first)
    ledger.check_ordered_slot(version, count + 1, *second)
    for args in [(count - 1, *first), (count, *second), (count + 1, *first), (count + 2, *second),
                 (count, first[0], second[1]), (count + 1, "0" * 36, second[1])]:
        with pytest.raises(ValueError, match=f"v{version}_sequence"):
            ledger.check_ordered_slot(version, *args)
    for action in (f"plan-result-limit-v{version}", f"apply-result-limit-v{version}"):
        with pytest.raises(SystemExit) as exc:
            build_parser().parse_args(["domain", action, "--help"])
        assert exc.value.code == 0


def test_v8_successor_preserves_v7_replay_and_two_new_reservations(retained_v7_domain):
    root, value, anchor, previous, permit, old_receipt = retained_v7_domain
    helper = "a" * 64
    with pytest.raises(ValueError, match="baseline_drift"):
        migration.retained_successor_plan(value, helper, 8)
    prior = migration.result_limit_v7_plan(value, helper)
    prior_request = dict(plan=prior["plan"], expected_plan_sha256=prior["plan_sha256"],
                         operator_authority="SYNTHETIC V7")
    prior_receipt = migration.apply_result_limit_v7(prior_request, helper)
    old_grant = dict(permit, grant_sha256="5" * 64, max_attempts=2,
                     max_reserved_bytes=256 * 1024**2, reserve_bytes=128 * 1024**2)
    for _ in range(2):
        ledger.reserve(str(root), job(root), old_grant)
    value["limits"]["result_reserved_bytes"] = ledger.RESULT_POLICY_V7_BYTES
    new_grant = dict(old_grant, grant_sha256="6" * 64)
    dc, ac, excess = job(root), job(root), job(root)
    before = snapshot(root)
    with pytest.raises(ValueError, match="cumulative_capacity"):
        ledger.reserve(str(root), dc, new_grant)
    proposal = migration.retained_successor_plan(value, helper, 8)
    observed = proposal["plan"]["snapshot"]
    assert observed["prior_receipt_sha256"] == prior_receipt["policy_receipt_sha256"]
    assert observed["baseline"] == ledger.RESULT_POLICY_V8_BASELINE
    request = dict(plan=proposal["plan"], expected_plan_sha256=proposal["plan_sha256"],
                   operator_authority="SYNTHETIC V8")
    with pytest.raises(ValueError, match="plan_binding"):
        migration.apply_result_limit_v7(request, helper)
    result = migration.apply_retained_successor(request, helper, 8)
    assert result["created"] and not result["ledger_modified"]
    assert result["result_ceiling_bytes"] == 17632854016
    assert not migration.apply_retained_successor(request, helper, 8)["created"]
    assert all((root / path).read_bytes() == raw for path, raw in before.items())
    assert ledger.lookup(str(root), previous, permit) == old_receipt
    for op in (dc, ac):
        receipt = ledger.reserve(str(root), op, new_grant)
        assert ledger.reserve(str(root), op, new_grant) == receipt
    assert receipt["after"] == dict(campaign_id="AUTO-PHASE-01", count=142,
                                    result_reserved_bytes=17600348160)
    after = snapshot(root)
    with pytest.raises(ValueError, match="capacity"):
        ledger.reserve(str(root), excess, new_grant)
    assert snapshot(root) == after
    # Rebinding the predecessor to other valid-looking authority invalidates v8.
    v7 = root / ledger.REGISTRY / ledger.RESULT_POLICY_V7_FILE
    changed = dict(json.loads(v7.read_bytes()), operator_authority="another authority")
    v7.write_bytes(ledger.canonical(changed))
    with pytest.raises(ValueError, match="retained_v8_binding"):
        ledger.effective_policy(str(root), anchor)
