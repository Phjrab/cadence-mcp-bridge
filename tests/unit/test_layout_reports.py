"""Handwritten report fixtures only. No native tools, licenses, decks or actual data."""

import hashlib
import json
from pathlib import Path

import jsonschema
import pytest
from pydantic import ValidationError

from cadence_mcp_bridge.__main__ import main
from cadence_mcp_bridge.layout_cli import OFFLINE_MODELS
from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.layout_reports import REPORT_LIMIT, parse_layout_report, read_layout_report
from cadence_mcp_bridge.layout_verification import (
    DrcMarker,
    DrcResult,
    LayoutCheckRequest,
    LayoutReportContext,
    LayoutVerificationExecutor,
    LvsResult,
)

DOCS = Path(__file__).resolve().parents[2] / "docs"
REPORTS = DOCS / "examples" / "layout" / "reports"
ENGINES = ("assura", "pvs", "calibre")
EXAMPLES = tuple(engine + "-" + kind for engine in ENGINES for kind in ("drc", "lvs"))
SCHEMAS = ("verification-request", "report-context", "drc-result", "lvs-result", "parsed-report")


def paths(key):
    raw = REPORTS / ("synthetic-" + key + ".txt")
    return raw.with_suffix(".json"), raw


def example(key):
    info, path = paths(key)
    return LayoutReportContext.model_validate_json(info.read_bytes()), path.read_bytes()


def repin(ctx, raw):
    return ctx.model_copy(update={"report_sha256": hashlib.sha256(raw).hexdigest()})


def checked(context, raw):
    return parse_layout_report(repin(context, raw), raw)


@pytest.mark.parametrize("key", SCHEMAS)
def test_schemas_identical_and_closed(key, capsys):
    expected = json.loads((DOCS / "schemas" / f"layout-{key}-v1.schema.json").read_bytes())
    jsonschema.Draft202012Validator.check_schema(expected)
    assert expected == OFFLINE_MODELS[key].model_json_schema()
    assert expected["additionalProperties"] is False
    assert main(["layout", "schema", "--action", key]) == 0
    assert json.loads(capsys.readouterr().out) == expected


@pytest.mark.parametrize("key", EXAMPLES)
def test_hash_bound_offline_examples(key, monkeypatch, capsys):
    ctx, raw = example(key)
    settings, path = paths(key)

    def unexpected(*args, **kwargs):
        raise AssertionError("runtime setup during offline parsing")

    monkeypatch.setattr("cadence_mcp_bridge.layout_cli.BridgeConfig", unexpected)
    parsed = read_layout_report(settings, path)
    assert parsed.evidence == "OFFLINE_PARSE" and parsed.execution_verified is False
    assert parsed.result.context == ctx
    assert (
        ctx.profile.rule_pack_sha256
        == hashlib.sha256((REPORTS.parent / "synthetic-rule-pack-v1.json").read_bytes()).hexdigest()
    )
    assert ctx.request.expected_profile_sha256 == ctx.profile.sha256
    assert ctx.report_sha256 == hashlib.sha256(raw).hexdigest()
    assert (
        main(["layout", "parse-report", "--context-file", str(settings), "--file", str(path)]) == 0
    )
    wire = json.loads(capsys.readouterr().out)
    assert wire == parsed.model_dump(mode="json")
    for name, value in (
        ("parsed-report", wire),
        (ctx.request.kind + "-result", wire["result"]),
        ("verification-request", ctx.request.model_dump(mode="json")),
        ("report-context", ctx.model_dump(mode="json")),
    ):
        jsonschema.validate(value, OFFLINE_MODELS[name].model_json_schema())
    # CRLF is interpreted only after checking exact file bytes.
    crlf = raw.replace(b"\n", b"\r\n")
    with pytest.raises(LayoutRejected, match="hash_mismatch"):
        parse_layout_report(ctx, crlf)
    assert checked(ctx, crlf).result.model_dump(exclude={"context"}) == parsed.result.model_dump(
        exclude={"context"}
    )


@pytest.mark.parametrize(
    ("engine", "kind"), [("assura", "box"), ("pvs", "point"), ("calibre", "polygon")]
)
def test_drc_normalizes_exact_signed_dbu_and_rules(engine, kind):
    result = read_layout_report(*paths(engine + "-drc")).result
    assert isinstance(result, DrcResult)
    assert result.total_violations == 2
    assert [(r.rule_id, r.violation_count) for r in result.rules] == [("MOCK.A", 2), ("MOCK.B", 0)]
    a, b = result.rules[0].violations
    assert a.kind == kind and a.layer == "PlaceholderLower"
    assert a.coordinates_dbu[0].model_dump() == {"x": -800, "y": 900}
    assert b.coordinates_dbu[0].model_dump() == {"x": 4800, "y": 5500}
    if engine == "calibre":
        assert b.kind == "edges" and len(b.coordinates_dbu) == 4
    with pytest.raises(ValidationError):
        DrcResult.model_validate({**result.model_dump(), "total_violations": 0})


@pytest.mark.parametrize("engine", ENGINES)
def test_lvs_keeps_mismatch_names_only(engine):
    result = read_layout_report(*paths(engine + "-lvs")).result
    assert isinstance(result, LvsResult)
    assert result.matches is False
    assert result.mismatched_nets == ("PlaceholderNet",)
    assert result.mismatched_devices == ("PlaceholderPart",)
    for changes in ({"matches": True}, {"mismatched_devices": ("PART", "PART")}):
        with pytest.raises(ValidationError):
            LvsResult.model_validate({**result.model_dump(), **changes})


CLEAN = {
    "assura-drc": b"Assura DRC Error Report\nCell: PlaceholderTop\nDBU/um: 10\n"
    b"Rule: MOCK.A\nErrors: 0\nTotal Errors: 0\nEnd of Assura DRC Report\n",
    "pvs-drc": b"PVS DRC Summary\nLAYOUT TOP = PlaceholderTop\nCHECK MOCK.A RESULTS = 0\n"
    b"TOTAL RESULTS = 0\nEND PVS DRC\n",
    "calibre-drc": b"PlaceholderTop 10\nMOCK.A\n0 0 1\nLayer: PlaceholderLower\n"
    b"TOTAL RESULTS GENERATED = 0\nEND CALIBRE DRC\n",
    "assura-lvs": b"Assura LVS Comparison Report\nLayout Cell: PlaceholderTop\n"
    b"Schematic Cell: PlaceholderReference\nComparison: MATCH\nUnmatched Nets: 0\n"
    b"Unmatched Devices: 0\nEnd of Assura LVS Report\n",
    "pvs-lvs": b"PVS LVS Summary\nLAYOUT TOP = PlaceholderTop\nSOURCE TOP = PlaceholderReference\n"
    b"NET MISMATCHES = 0\nDEVICE MISMATCHES = 0\nLVS RESULT = PASS\nEND PVS LVS\n",
    "calibre-lvs": b"CALIBRE LVS REPORT\nLAYOUT NAME: PlaceholderTop\n"
    b"SOURCE NAME: PlaceholderReference\nOVERALL COMPARISON RESULTS\nCORRECT\n"
    b"INCORRECT NETS (0)\nINCORRECT INSTANCES (0)\nEND CALIBRE LVS\n",
}


@pytest.mark.parametrize("key", EXAMPLES)
def test_explicit_clean_result_requires_all_sections(key):
    ctx, bad = example(key)
    clean = CLEAN[key]
    parsed = checked(ctx, clean)
    assert not parsed.execution_verified
    result = parsed.result
    if isinstance(result, DrcResult):
        assert result.total_violations == 0 and result.rules[0].violations == ()
    else:
        assert result.matches and not result.mismatched_nets and not result.mismatched_devices
    for raw in (bad, clean):
        # No prefix at a line boundary, including a naked clean heading, is a report.
        for i, b in enumerate(raw[:-1]):
            if b == 10:
                with pytest.raises(LayoutRejected):
                    checked(ctx, raw[: i + 1])
        for broken in (
            raw[:-1],
            raw + raw,
            raw + b"\x00\n",
            raw + b"ignored\n",
            raw.replace(b"PlaceholderTop", b"WrongTop"),
            raw.replace(b"\n", b"\r"),
        ):
            with pytest.raises(LayoutRejected):
                checked(ctx, broken)


@pytest.mark.parametrize(
    ("key", "original", "bad"),
    [
        ("assura-drc", b"Total Errors: 2", b"Total Errors: 0"),
        ("assura-drc", b"DBU/um: 10", b"DBU/um: 11"),
        ("assura-drc", b"MOCK.B", b"MOCK.A"),
        ("assura-drc", b"(-800,", b"(601,"),
        ("assura-drc", b"Errors: 2", b"Errors: 9999"),
        ("pvs-drc", b"80.0", b"80.01"),
        ("pvs-drc", b"90.0", b"NaN"),
        ("pvs-drc", b"480.0", b"2147483648"),
        ("calibre-drc", b"2 2 1", b"1 2 1"),
        ("calibre-drc", b"e 2 2", b"e 3 2"),
        ("calibre-drc", b"p 1 4", b"p 1 65"),
        ("calibre-drc", b"p 1 4", b"t 1 4"),
        ("calibre-drc", b"0 0 1", b"0 0 2"),
        ("assura-lvs", b"MISMATCH", b"MATCH"),
        ("assura-lvs", b"PlaceholderReference", b"OtherReference"),
        ("calibre-lvs", b"\nINCORRECT\n", b"\nCORRECT\n"),
        ("pvs-lvs", b"FAIL", b"PASS"),
        ("pvs-lvs", b"PlaceholderNet", b"not/an/identifier"),
        ("pvs-lvs", b"DEVICE MISMATCHES = 1", b"DEVICE MISMATCHES = 0"),
    ],
)
def test_invalid_or_conflicting_summary(key, original, bad):
    ctx, raw = example(key)
    assert original in raw
    with pytest.raises(LayoutRejected, match="invalid_or_incomplete"):
        checked(ctx, raw.replace(original, bad))


@pytest.mark.parametrize("field", ["deck_path", "options", "engine", "script", "owned", "profile"])
def test_request_never_selects_backend_or_authority(field):
    ctx, _ = example("pvs-lvs")
    with pytest.raises(ValidationError):
        LayoutCheckRequest.model_validate({**ctx.request.model_dump(), field: "untrusted"})
    with pytest.raises(TypeError):
        LayoutVerificationExecutor()


def test_sidecar_mismatch_protection_and_source_forbidden():
    ctx, raw = example("calibre-drc")
    for name, value in (
        ("tool_version", "changed"),
        ("deck_sha256", "e" * 64),
        ("options_id", "changed"),
        ("kind", "lvs"),
        ("engine", "assura"),
    ):
        doc = ctx.model_dump()
        doc["profile"][name] = value
        with pytest.raises(ValidationError):
            LayoutReportContext.model_validate(doc)
    doc = ctx.model_dump()
    doc["request"]["binding"].update(parent_revision_id=None, parent_revision_sha256=None)
    with pytest.raises(ValidationError):
        LayoutReportContext.model_validate(doc)
    with pytest.raises(LayoutRejected):
        checked(example("pvs-drc")[0], raw)
    with pytest.raises(LayoutRejected, match="size"):
        checked(ctx, b"a" * (REPORT_LIMIT + 1))


def test_cli_does_not_echo_paths_or_broken_lines(tmp_path, capsys):
    settings, _ = paths("assura-drc")
    raw = b"FictionalUntrustedContent\n"
    ctx = repin(example("assura-drc")[0], raw)
    private = tmp_path / "untrusted-name"
    private.write_bytes(raw)
    local = tmp_path / "manifest"
    local.write_text(ctx.model_dump_json(), encoding="utf8")
    for path in (settings, local):
        assert (
            main(["layout", "parse-report", "--context-file", str(path), "--file", str(private)])
            == 1
        )
        error = capsys.readouterr().out
        assert "layout_report_" in error
        assert str(private) not in error and "untrusted-name" not in error
        assert "FictionalUntrustedContent" not in error
    local.write_text('{"request":{},' + ctx.model_dump_json()[1:], encoding="utf8")
    with pytest.raises(LayoutRejected, match="invalid_input"):
        read_layout_report(local, private)
    with pytest.raises(LayoutRejected, match="invalid_input"):
        read_layout_report(settings, tmp_path)


@pytest.mark.parametrize("kind", ["point", "box", "polygon", "edges"])
def test_marker_requires_complete_coordinates(kind):
    with pytest.raises(ValidationError):
        DrcMarker.model_validate_json(
            json.dumps(
                {
                    "kind": kind,
                    "layer": "PlaceholderLower",
                    "coordinates_dbu": [{"x": 9, "y": 9}, {"x": 9, "y": 9}],
                }
            )
        )
