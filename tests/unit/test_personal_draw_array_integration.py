"""Synthetic drawing-array integration. No generated program is run."""

import unittest
from copy import deepcopy

from cadence_mcp_bridge.personal_draw import compile_plan
from cadence_mcp_bridge.personal_draw_oa import check_frames, render
from cadence_mcp_bridge.personal_registration import Data, Refused, sha


def _fixture() -> tuple[Data, Data]:
    locations = {"A1": [20, 20], "A2": [52, 52], "B1": [52, 20], "B2": [20, 52]}
    devices: dict[str, Data] = {
        name: dict(
            role="device",
            variant="Unit",
            box=[0, 0, 8, 8],
            orientations=["R0", "R180"],
            blockages=[],
            opening=None,
            contains=[],
            access=[
                dict(
                    terminal="Hi",
                    net="NA" if name.startswith("A") else "NB",
                    layer="Low",
                    box=[0, 0, 4, 4],
                ),
                dict(terminal="Lo", net="G", layer="Return", box=[4, 4, 8, 8]),
            ],
        )
        for name in locations
    }
    spec: Data = dict(
        grid=1,
        outline=[0, 0, 84, 84],
        separation=0,
        nets={name: "signal" for name in ("NA", "NB", "G")},
        layers={name: dict(width=2, space=2, area=4) for name in ("Low", "High", "Return")},
        vias={
            "Joint": dict(
                lower="Low",
                upper="High",
                cut_layer="Cut",
                cut=[-1, -1, 1, 1],
                bottom=[-2, -2, 2, 2],
                top=[-2, -2, 2, 2],
                space=2,
            )
        },
        instances=devices,
        symmetry=[],
        dummy_pairs=[],
        pins={
            "OutA": dict(net="NA", layers=["Low"], direction="output"),
            "OutB": dict(net="NB", layers=["High"], direction="output"),
            "Ground": dict(net="G", layers=["Return"], direction="input"),
        },
    )
    plan: Data = dict(
        version=1,
        devices=[dict(id=name, at=at, orientation="R0") for name, at in locations.items()],
        dummies=[],
        guards=[],
        symmetry=[],
        routes=[
            dict(net="NA", layer="Low", width=2, points=[[22, 22], [22, 38], [54, 38], [54, 54]]),
            dict(net="NB", layer="High", width=2, points=[[54, 22], [54, 30], [22, 30], [22, 54]]),
            dict(net="G", layer="Return", width=2, points=[[26, 26], [26, 58]]),
            dict(net="G", layer="Return", width=2, points=[[58, 26], [58, 58]]),
            dict(net="G", layer="Return", width=2, points=[[26, 42], [58, 42]]),
        ],
        vias=[dict(net="NB", via="Joint", at=pos) for pos in ([54, 22], [22, 54])],
        pins=[
            dict(id="OutA", net="NA", layer="Low", box=[20, 20, 24, 24]),
            dict(id="OutB", net="NB", layer="High", box=[52, 20, 56, 24]),
            dict(id="Ground", net="G", layer="Return", box=[24, 24, 28, 28]),
        ],
    )
    layers = dict(Low="Ochre", High="Slate", Return="Mint", Cut="Dot")
    master = dict(
        library="Catalog",
        cell="Unit",
        kind="primitive",
        scale=10,
        box=[0, 0, 8, 8],
        terminals=sorted(
            [p["terminal"], layers[p["layer"]], "pin", *p["box"]] for p in devices["A1"]["access"]
        ),
    )
    parameters = [dict(name="Size", kind="int", value=3)]
    site: Data = dict(
        cell="Panel",
        reports={"schematic_library": "Original"},
        source_sha256="1" * 64,
        geometry=dict(scale=10, rule_pack="2" * 64),
        drawing=spec,
        drawing_bindings=dict(
            cell="Panel",
            source_library="Original",
            source_path="/toy/Original",
            source_sha256="1" * 64,
            pack_sha256="2" * 64,
            spec_sha256=sha(spec),
            variants={
                "Unit": dict(
                    kind="primitive", geometry_sha256=sha(master), parameters_sha256=sha(parameters)
                )
            },
        ),
        targets=[dict(library=n, path="/toy/" + n) for n in ("First", "Second")],
        drawing_oa=dict(
            technology="Catalog",
            layers=layers,
            variants={
                "Unit": dict(library="Catalog", cell="Unit", purpose="pin", parameters=parameters)
            },
            libraries={"Catalog": "/toy/Catalog", "Original": "/toy/Original"},
        ),
    )
    return site, plan


def _array_fixture() -> tuple[Data, Data]:
    site, plan = _fixture()
    site["drawing"]["arrays"] = {
        "Bank": dict(
            rows=2,
            columns=2,
            pitch=[32, 32],
            terminals=["Hi", "Lo"],
            orientation="same",
            unit_value=3,
            border=None,
            groups={
                "A": dict(members=["A1", "A2"], nets=["NA", "G"], total=6),
                "B": dict(members=["B1", "B2"], nets=["NB", "G"], total=6),
            },
        )
    }
    _repin(site)
    return site, plan


def _repin(site: Data) -> None:
    site["drawing_bindings"]["spec_sha256"] = sha(site["drawing"])


def _frame(rows: list[str], phase: str) -> Data:
    return dict(complete=True, errors=[], lines=["DOA_BEGIN|1|" + phase, *rows, "DOA_END|1"])


def _tamper_cases(test: unittest.TestCase, site: Data, plan: Data) -> None:
    _, _, rows = render(site, plan, 1)
    saved, reopened = _frame(rows, "create"), _frame(rows[::-1], "reopen")
    check_frames(rows, saved, reopened)
    for phase in ("create", "reopen"):
        with test.subTest(phase=phase):
            changed = deepcopy(saved if phase == "create" else reopened)
            lines = changed["lines"]
            i = next(i for i, line in enumerate(lines) if line.startswith("DOA_I|A1|"))
            lines[i] = lines[i].replace("|R0|", "|R180|")
            test.assertNotEqual(changed, saved if phase == "create" else reopened)
            with test.assertRaises(Refused):
                check_frames(
                    rows,
                    changed if phase == "create" else saved,
                    changed if phase == "reopen" else reopened,
                )
    with test.assertRaises(Refused):
        check_frames(rows, saved, saved)


class LegacyDrawingTests(unittest.TestCase):
    def test_wired_fixture_without_array_registration(self) -> None:
        site, plan = _fixture()
        result = compile_plan(site, plan)
        self.assertEqual(len(plan), 8)
        self.assertEqual(result["wiring"]["vias"], 2)
        self.assertEqual(result["wiring"]["pins"], 3)
        self.assertEqual(result["wiring"]["terminals"], 8)

    def test_saved_and_independent_reopened_inventory(self) -> None:
        _tamper_cases(self, *_fixture())


class RegisteredArrayTests(unittest.TestCase):
    def test_array_report_uses_registered_box_centers(self) -> None:
        site, plan = _array_fixture()
        result = compile_plan(site, plan)
        report = result["placement"]["arrays"]["Bank"]
        self.assertEqual(report["active_units"], 4)
        self.assertEqual(report["border_units"], 0)
        self.assertEqual(report["opposite_pairs"], 2)
        self.assertEqual(report["center2_dbu"], [80, 80])
        self.assertEqual(set(report["groups"]), {"A", "B"})
        self.assertEqual(report["max_centroid_error_dbu"], 0)
        self.assertEqual(result["wiring"]["vias"], 2)
        self.assertEqual(result["wiring"]["pins"], 3)

    def test_registered_array_constraints(self) -> None:
        for change in ("terminal_roles", "total", "pitch", "orientation", "border"):
            with self.subTest(change=change):
                site, plan = _array_fixture()
                array = site["drawing"]["arrays"]["Bank"]
                if change == "terminal_roles":
                    array["terminals"].reverse()
                elif change == "total":
                    array["groups"]["A"]["total"] = 7
                elif change == "pitch":
                    array["pitch"] = [31, 32]
                elif change == "orientation":
                    array["orientation"] = "opposite"
                else:
                    array["border"] = {"members": [], "nets": ["G", "G"]}
                _repin(site)
                with self.assertRaises(Refused):
                    compile_plan(site, plan)

    def test_client_cannot_break_or_omit_a_registered_array(self) -> None:
        for change in ("moved", "omitted", "rotated", "injected_policy", "omitted_policy"):
            with self.subTest(change=change):
                site, plan = _array_fixture()
                if change == "moved":
                    plan["devices"][0]["at"][0] -= 1
                elif change == "omitted":
                    plan["devices"].pop()
                elif change == "rotated":
                    plan["devices"][0].update(at=[28, 28], orientation="R180")
                elif change == "injected_policy":
                    plan["arrays"] = {}
                else:
                    # Removing operator policy while reusing its approved binding is rejected.
                    del site["drawing"]["arrays"]
                with self.assertRaises(Refused):
                    compile_plan(site, plan)

    def test_registered_array_saved_and_reopened_inventory(self) -> None:
        _tamper_cases(self, *_array_fixture())
