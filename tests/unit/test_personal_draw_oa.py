"""Host-only examples. No generated program is executed."""

import math
import re
from copy import deepcopy

import pytest
from test_personal_draw_connectivity import _pair

from cadence_mcp_bridge.personal_draw_oa import check_frames, render
from cadence_mcp_bridge.personal_registration import Data, Refused, sha


def _site(*, macros: bool = False) -> tuple[Data, Data]:
    spec, plan = _pair()
    spec["instances"]["B"]["variant"] = "Child"
    if macros:
        spec["outline"] = [-24, -12, 64, 48]
        for name, x in (("L", -6), ("R", 42)):
            spec["instances"][name] = dict(
                role="dummy",
                variant="Edge",
                box=[0, 0, 4, 8],
                access=[],
                blockages=[],
                orientations=["R0"],
                contains=[],
                opening=None,
            )
            plan["dummies"].append(dict(id=name, at=[x, 4], orientation="R0"))
        spec["dummy_pairs"] = [dict(left="L", first="A", second="B", right="R")]
        spec["instances"]["G"] = dict(
            role="guard",
            variant="Ring",
            box=[-20, -10, 60, 28],
            access=[],
            blockages=[],
            orientations=["R0"],
            contains=["A", "B", "L", "R"],
            opening=[-12, -2, 52, 20],
        )
        plan["guards"] = [dict(id="G", at=[0, 0], orientation="R0")]
    parameters: list[Data] = [
        dict(name="Width", kind="float", value="0.125"),
        dict(name="Mode", kind="string", value="Blue"),
        dict(name="Count", kind="int", value=7),
    ]
    layers = {"Low": "Ink", "High": "Chalk", "Opening": "Dot"}
    variants: Data = {}
    bindings: Data = {}
    for entry in spec["instances"].values():
        key = entry["variant"]
        kind = {"Child": "child", "Tile": "primitive"}.get(key, "macro")
        data = parameters if key == "Tile" else []
        variants[key] = dict(library="Catalog", cell=key, purpose="pin", parameters=data)
        contacts = sorted(
            [p["terminal"], layers[p["layer"]], "pin", *p["box"]] for p in entry["access"]
        )
        bindings[key] = dict(
            kind=kind,
            geometry_sha256=sha(
                dict(
                    library="Catalog",
                    cell=key,
                    kind=kind,
                    scale=10,
                    box=entry["box"],
                    terminals=contacts,
                )
            ),
            parameters_sha256=sha(sorted(data, key=lambda p: p["name"])),
        )
    variants["Child"]["layout_sha256"] = "4" * 64
    bindings["Child"].update(layout_sha256="4" * 64, mandatory=[])
    for check, verdict in (("drc", "CLEAN"), ("lvs", "MATCH")):
        bindings["Child"][check] = dict(
            verdict=verdict,
            total=0,
            layout_sha256="4" * 64,
            report_sha256="5" * 64,
            pack_sha256="2" * 64,
            deck_sha256="6" * 64,
            runset_sha256="7" * 64,
        )
    site: Data = dict(
        cell="Panel",
        reports={"schematic_library": "Original"},
        source_sha256="1" * 64,
        geometry=dict(scale=10, rule_pack="2" * 64),
        drawing=spec,
        deck_sha256={"drc": "6" * 64, "lvs": "6" * 64},
        runset_sha256={"drc": "7" * 64, "lvs": "7" * 64},
        drawing_bindings=dict(
            cell="Panel",
            source_library="Original",
            source_path="/toy/Original",
            source_sha256="1" * 64,
            pack_sha256="2" * 64,
            spec_sha256=sha(spec),
            variants=bindings,
        ),
        targets=[dict(library=n, path="/toy/" + n) for n in ("First", "Second")],
        drawing_oa=dict(
            technology="Catalog",
            layers=layers,
            variants=variants,
            libraries={"Catalog": "/toy/Catalog", "Original": "/toy/Original"},
        ),
    )
    return site, plan


def _frame(rows: list[str], phase: str = "create") -> Data:
    version = 2 if any(row.startswith("DOA_C|") for row in rows) else 1
    return dict(
        complete=True,
        errors=[],
        lines=[f"DOA_BEGIN|{version}|{phase}", *rows, f"DOA_END|{version}"],
    )


def test_fixed_creation_and_read_only_witness_use_physical_geometry() -> None:
    site, plan = _site()
    before = deepcopy((site, plan))
    create, reopen, rows = render(site, plan, 2)
    assert before == (site, plan)
    assert rows == sorted(set(rows))
    assert "DOA_I|B|Catalog|Child|MY|36|4|20|4|36|12" in rows
    assert "DOA_T|B|Tap|Chalk|pin|32|4|36|8" in rows
    assert "DOA_C|B|Tap|N" in rows
    assert b'doaAttach(inst "Tap" nets["N"])' in create
    assert create.index(b'dbCreateNet(cv "N")') < create.index(b'doaAttach(inst "Tap"')
    assert b"link=dbCreateConn(net inst term)" in create
    assert b"doaAttach(" not in reopen
    assert "DOA_P|A|Width|float|125000000000" in rows
    assert "DOA_P|A|Mode|string|Blue" in rows and "DOA_P|A|Count|int|7" in rows
    assert "DOA_R|r_V0_cut|Dot|drawing|N|19|5|21|7" in rows
    assert "DOA_R|r_V0_top|Chalk|drawing|N|18|4|22|8" in rows
    assert "DOA_R|r_V0_bottom|Ink|drawing|N|18|4|22|8" in rows
    assert "DOA_PIN|p_Start|Start|N|input" in rows
    assert "DOA_L|l_Start|Ink|label|N|6|6|2" in rows
    assert create.count(b"dbCreateRect(") == 7
    assert create.count(b"dbCreateParamInst(") == create.count(b"dbCreateInst(") == 1
    assert create.count(b"dbCreatePin(") == create.count(b"dbCreateLabel(") == 2
    assert create.count(b"dbCreateNet(") == 1
    assert create.count(b"dbAddFigToNet(") == 5
    assert b'"w"' not in create and b"First" not in create + reopen
    assert create.index(b"/toy/Original") < create.index(b"dbOpenCellViewByType(")
    assert create.index(b'ddGetObj("Second" "Panel" "layout")') < create.index(
        b'dbOpenCellViewByType("Second" "Panel" "layout" "maskLayout" "a")'
    )
    assert create.index(b"doaRead(cv 10 devices pending)") < create.index(b"dbSave(cv)")
    assert create.index(b'cv~>mode=="a"') < create.index(b"dbCreateParamInst(")
    assert b'master~>libName=="Catalog"' in create
    assert b'dbOpenCellViewByType("Second" "Panel" "layout" "maskLayout" "r")' in reopen
    for forbidden in (b"dbCreate", b"dbSave", b"dbReplace", b"dbAdd", b"techBind", b'"a"'):
        assert forbidden not in reopen
    for program in (create, reopen):
        assert program.count(b"(") == program.count(b")")
        assert b"length(props)==length(params)" in program
        assert b"master~>superMaster~>cellName==master~>cellName" in program
        assert b"cv~>DBUPerUU==units" in program
        assert b'"DOA_V|%s|%s|%d" cv~>libName cv~>cellName units' in program
        assert b"abs(scaled-dbu)<" in program
        assert program.count(b"round(") == 1
        assert b"doaDbu(fig~>height units)" in program
        assert b"dbTransformBBox(fig~>bBox obj~>transform)" in program
        assert b"pending['remaining]==0" in program
        assert all(f'pending["{row}"]=t'.encode() in program for row in rows)
        assert b'"DOA_C|%s|%s|%s" obj~>name term~>name net~>name' in program
        assert b"eq(dbFindNetByName(cv net~>name) net)" in program
        assert b"eq(dbFindTermByName(master term~>name) term)" in program
    assert b"DOA_BEGIN|2|create" in create and b"DOA_BEGIN|2|reopen" in reopen
    check_frames(rows, _frame(rows), _frame(rows[::-1], "reopen"))


def _measured() -> tuple[Data, Data]:
    site, plan = _site()
    master = site["drawing_oa"]["variants"]["Tile"]
    binding = site["drawing_bindings"]["variants"]["Tile"]
    master["instance_properties"] = ["Width", "Count", "Mode"]
    master["parameters"].append(dict(name="Suffix", kind="string", value=""))
    master["nonrouting_pins"] = [dict(terminal="Tap", layer="Liner", box=[1, 1, 3, 3])]
    binding["parameters_sha256"] = sha(
        dict(
            parameters=sorted(master["parameters"], key=lambda p: p["name"]),
            instance_properties=sorted(master["instance_properties"]),
        )
    )
    binding["geometry_sha256"] = sha(
        dict(
            library="Catalog",
            cell="Tile",
            kind="primitive",
            scale=10,
            box=[0, 0, 16, 8],
            terminals=[
                ["Tap", "Ink", "pin", 0, 0, 4, 4],
                ["Tap", "Liner", "pin", 1, 1, 3, 3],
            ],
        )
    )
    return site, plan


def _measured_float(token: str) -> tuple[Data, Data]:
    site, plan = _measured()
    master = site["drawing_oa"]["variants"]["Tile"]
    master["parameters"][0]["value"] = token
    site["drawing_bindings"]["variants"]["Tile"]["parameters_sha256"] = sha(
        dict(
            parameters=sorted(master["parameters"], key=lambda p: p["name"]),
            instance_properties=sorted(master["instance_properties"]),
        )
    )
    return site, plan


@pytest.mark.parametrize("value", [42.0, -0.0, 3.125e-15, -8.675309e-9, 0.17, 3.141592653589793])
def test_measured_float_uses_a_checked_decimal_literal_and_native_readback(value: float) -> None:
    token = format(value, ".17g")
    site, plan = _measured_float(token)
    before = deepcopy((site, plan))
    create, reopen, rows = render(site, plan, 1)
    assert before == (site, plan)
    for tag in ("DOA_P", "DOA_O"):
        assert f"{tag}|A|Width|float|g{token}" in rows
    for program in (create, reopen):
        assert b'pending["g17|A|Width"]=t' in program
        assert b'sprintf(nil "g%.17g" value)' in program
        assert b"unless(equal(value caddr(expected))" in program
        literals = re.findall(rb'list\("Width" "float" (-?[0-9]+\.[0-9]+)\)', program)
        assert len(literals) == 2
        assert all(float(x).hex() == value.hex() for x in literals)
    check_frames(rows, _frame(rows), _frame(rows, "reopen"))


def test_distinct_measured_floats_cannot_share_receipts_or_parameter_pins() -> None:
    a = 0.12345678901234566
    b = math.nextafter(a, math.inf)
    assert round(a * 1e12) == round(b * 1e12)
    site, plan = _measured_float(format(a, ".17g"))
    other, _ = _measured_float(format(b, ".17g"))
    _, _, saved = render(site, plan, 1)
    _, _, changed = render(other, plan, 1)
    assert len(set(saved) - set(changed)) == 2
    with pytest.raises(Refused, match="draw_oa_observation"):
        check_frames(saved, _frame(saved), _frame(changed, "reopen"))
    other["drawing_bindings"] = site["drawing_bindings"]
    with pytest.raises(Refused, match="draw_oa_parameters"):
        render(other, plan, 1)


@pytest.mark.parametrize(
    "token",
    [
        "NaN",
        "Inf",
        "-Inf",
        "4e-999",
        "1e-99",
        "0009",
        "9999",
        "8E-22",
        "2e+999",
        "0.1234567890123456789",
        " 4",
        "1\n",
        "4.5)",
        '8" invoke()',
        "0x1.02p-6",
        "١",
    ],
)
def test_extended_measured_float_rejects_lossy_or_unsafe_tokens(token: str) -> None:
    site, plan = _measured_float(token)
    with pytest.raises(Refused):
        render(site, plan, 1)


def test_native_float_requires_an_explicitly_measured_master() -> None:
    site, plan = _site()
    master = site["drawing_oa"]["variants"]["Tile"]
    master["parameters"][0]["value"] = format(3.125e-15, ".17g")
    site["drawing_bindings"]["variants"]["Tile"]["parameters_sha256"] = sha(
        sorted(master["parameters"], key=lambda p: p["name"])
    )
    with pytest.raises(Refused):
        render(site, plan, 1)


def test_measured_pcell_reconciles_instance_and_complete_master() -> None:
    site, plan = _measured()
    before = deepcopy((site, plan))
    create, reopen, rows = render(site, plan, 1)
    assert (site, plan) == before
    assert "DOA_P|A|Suffix|string|" in rows
    assert "DOA_T|A|Tap|Liner|pin|5|5|7|7" in rows
    assert [r for r in rows if r.startswith("DOA_O|")] == [
        "DOA_O|A|Count|int|7",
        "DOA_O|A|Mode|string|Blue",
        "DOA_O|A|Width|float|125000000000",
    ]
    for program in (create, reopen):
        assert b'doaParameters(obj cadr(entry) obj~>prop "DOA_O" pending)' in program
        assert b"car(found)~>valueType" in program
        assert b'list("Suffix" "string" "")' in program
        assert b'dbCreateRect(cv list("Liner"' not in program
    assert b"dbCreate" not in reopen and b"dbSave" not in reopen
    check_frames(rows, _frame(rows), _frame(rows, "reopen"))


@pytest.mark.parametrize("phase", [0, 1])
@pytest.mark.parametrize(
    "record",
    [
        "DOA_P|A|Suffix|string|",
        "DOA_T|A|Tap|Liner|pin|5|5|7|7",
        "DOA_O|A|Count|int|7",
        "DOA_C|B|Tap|N",
    ],
)
def test_partial_or_altered_native_evidence_rejected(phase: int, record: str) -> None:
    site, plan = _measured()
    _, _, rows = render(site, plan, 1)
    for replacement in ([], [record + "X"], [record, record]):
        frames = [_frame(rows), _frame(rows, "reopen")]
        frame = frames[phase]["lines"]
        i = frame.index(record)
        frame[i : i + 1] = replacement
        with pytest.raises(Refused):
            check_frames(rows, *frames)


@pytest.mark.parametrize(
    "change",
    [
        "absent",
        "duplicate",
        "unknown",
        "missing",
        "shadow",
        "untyped",
        "altered",
        "plain",
        "terminal",
        "extent",
        "boolean",
        "layer",
        "alias",
        "cut",
        "same",
        "metadata",
        "plan",
        "code",
        "unbound",
    ],
)
def test_measured_fields_are_operator_only_and_bound(change: str) -> None:
    site, plan = _measured()
    tile = site["drawing_oa"]["variants"]["Tile"]
    face = tile["nonrouting_pins"][0]
    props = tile["instance_properties"]
    if change == "absent":
        del tile["instance_properties"]
    elif change == "duplicate":
        props.append("Mode")
    elif change == "unknown":
        props[0] = "Extra"
    elif change == "missing":
        props.pop()
    elif change == "shadow":
        props[0] = "Suffix"
    elif change == "untyped":
        tile["parameters"][-1]["kind"] = "float"
    elif change == "altered":
        tile["parameters"][1]["value"] = "Gray"
    elif change == "plain":
        site["drawing_oa"]["variants"]["Child"]["instance_properties"] = []
    elif change == "terminal":
        face["terminal"] = "Absent"
    elif change == "extent":
        face["box"][2] = 200
    elif change == "boolean":
        face["box"][0] = True
    elif change in ("layer", "alias", "cut"):
        face["layer"] = {"layer": "Ink", "alias": "ink", "cut": "Dot"}[change]
    elif change == "same":
        tile["nonrouting_pins"].append(face)
    elif change == "metadata":
        face["purpose"] = "other"
    elif change == "plan":
        plan["devices"][0]["instance_properties"] = props
    elif change == "code":
        tile["parameters"][-1]["value"] = '") injected()'
    else:
        del tile["nonrouting_pins"]
    with pytest.raises(Refused):
        render(site, plan, 1)


def test_creation_transcript_and_previous_copy_cannot_replace_a_fresh_reopen() -> None:
    site, plan = _site()
    _, _, previous = render(site, plan, 1)
    _, _, current = render(site, plan, 2)
    assert "DOA_V|Second|Panel|10" in current
    with pytest.raises(Refused, match="draw_oa_observation"):
        check_frames(current, _frame(current), _frame(current))
    with pytest.raises(Refused, match="draw_oa_observation"):
        check_frames(current, _frame(current), _frame(previous, "reopen"))


def test_dummies_and_guard_are_placed_only_as_registered_plain_masters() -> None:
    site, plan = _site(macros=True)
    create, _, rows = render(site, plan, 1)
    assert create.count(b"dbCreateInst(") == 4
    assert "DOA_I|G|Catalog|Ring|R0|0|0|-20|-10|60|28" in rows
    assert "DOA_I|L|Catalog|Edge|R0|-6|4|-6|4|-2|12" in rows
    site["drawing_bindings"]["variants"]["Edge"]["kind"] = "primitive"
    with pytest.raises(Refused):
        render(site, plan, 1)


@pytest.mark.parametrize("stage", [0, 1])
@pytest.mark.parametrize(
    "change",
    [
        "DOA_I",
        "DOA_T",
        "DOA_R",
        "DOA_P",
        "DOA_N",
        "DOA_L",
        "DOA_PIN",
        "duplicate",
        "missing",
        "extra",
        "incomplete",
        "error",
        "end",
    ],
)
def test_both_inventory_frames_must_match_completely(stage: int, change: str) -> None:
    site, plan = _site()
    _, _, rows = render(site, plan, 1)
    frames = [_frame(rows), _frame(rows, "reopen")]
    current = frames[stage]
    lines = current["lines"]
    if change == "duplicate":
        lines[1] = lines[2]
    elif change == "missing":
        del lines[1]
    elif change == "extra":
        lines.insert(1, "Unknown")
    elif change == "incomplete":
        current["complete"] = False
    elif change == "error":
        current["errors"].append("synthetic")
    elif change == "end":
        lines.pop()
    else:
        idx = next(i for i, row in enumerate(lines) if row.startswith(change + "|"))
        lines[idx] += "0"
    with pytest.raises(Refused, match="draw_oa_observation"):
        check_frames(rows, *frames)


@pytest.mark.parametrize("rev", [True, False, 0, -1, 3, 1.0])
def test_only_current_registered_copy_numbers_are_supported(rev: int) -> None:
    site, plan = _site()
    with pytest.raises(Refused):
        render(site, plan, rev)


@pytest.mark.parametrize(
    "change",
    [
        "alias",
        "nested",
        "source",
        "library",
        "path",
        "layer",
        "collision",
        "cell",
        "master",
        "float",
        "parameter",
        "duplicate",
        "mixed",
        "bool",
        "override",
        "child",
        "unqualified",
        "geometry",
        "parameters",
        "missing",
        "extra",
        "offcenter",
        "client",
        "unwired",
        "scale",
    ],
)
def test_altered_registration_or_plan_cannot_select_an_action(change: str) -> None:
    site, plan = _site()
    oa = site["drawing_oa"]
    variants = oa["variants"]
    params = variants["Tile"]["parameters"]
    bound = site["drawing_bindings"]["variants"]
    bad = 'Thing")\\n("'
    if change == "alias":
        site["targets"][0] = dict(library="Catalog", path="/toy/Catalog")
    elif change == "nested":
        site["targets"][1]["path"] = "/toy/Original/Second"
    elif change == "source":
        oa["libraries"]["Original"] = "/other/Original"
    elif change == "library":
        oa["libraries"]["More"] = "/toy/More"
    elif change == "path":
        site["targets"][0]["path"] = "/toy/" + bad + "/First"
    elif change == "layer":
        oa["layers"]["Opening"] = bad
    elif change == "collision":
        oa["layers"]["Opening"] = "Ink"
    elif change == "cell":
        site["cell"] = site["drawing_bindings"]["cell"] = bad
    elif change == "master":
        variants["Tile"]["cell"] = "Different"
    elif change == "float":
        params[0]["value"] = "0.0000000000001"
    elif change == "parameter":
        params[1]["value"] = bad
    elif change == "duplicate":
        params.append(params[0])
    elif change == "mixed":
        params[2]["kind"] = "string"
    elif change == "bool":
        params[2]["value"] = True
    elif change == "override":
        variants["Child"]["parameters"] = params
    elif change == "child":
        variants["Child"]["layout_sha256"] = "a" * 64
    elif change == "unqualified":
        bound["Child"]["lvs"]["total"] = 1
    elif change == "geometry":
        bound["Tile"]["geometry_sha256"] = "b" * 64
    elif change == "parameters":
        bound["Tile"]["parameters_sha256"] = "c" * 64
    elif change == "missing":
        params.pop()
    elif change == "extra":
        oa["callback"] = bad
    elif change == "offcenter":
        plan["pins"][0]["box"][2] -= 1
    elif change == "client":
        plan["devices"][0]["parameters"] = params
    elif change == "unwired":
        plan["vias"] = []
    else:
        site["geometry"]["scale"] = True
    with pytest.raises(Refused) as exc:
        render(site, plan, 1)
    assert bad not in str(exc.value)
