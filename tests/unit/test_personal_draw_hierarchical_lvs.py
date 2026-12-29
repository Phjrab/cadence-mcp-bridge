"""Invented paired LVS projections for registered child masters and a drawing parent."""

from copy import deepcopy

import pytest
from test_layout_assura_reports import _CSM, _MATCH, _TRANSCRIPT
from test_personal_draw_children import _siblings
from test_personal_draw_parallel import _reviewed
from test_personal_parallel_area import _AREA
from test_personal_parallel_match import _BLOCK
from test_personal_reports import _records

from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.personal_draw import check_registration
from cadence_mcp_bridge.personal_registration import Data, sha
from cadence_mcp_bridge.personal_reports import parse

type Pair = tuple[str, str]
type Pairs = tuple[Pair, ...]
type Records = tuple[Data, Data, Data]
_FIRST = ("Child", "Catalog")
_SECOND = ("Leaf", "OtherCatalog")
_BOTH = (_FIRST, _SECOND)


def _comparison(pair: Pair) -> bytes:
    cell, library = pair
    return f"Comparing {cell} schematic DemoDiagram vs {cell} layout {library}\n".encode()


def _row(pair: Pair) -> bytes:
    cell, library = pair
    return f"{cell} schematic DemoDiagram | {cell} layout {library} | matched\n".encode()


def _log(pairs: Pairs = _BOTH) -> bytes:
    rows = b"".join(map(_comparison, pairs))
    return _TRANSCRIPT.replace(b"Top cell ", rows + b"Top cell ")


def _summary(pairs: Pairs = _BOTH) -> bytes:
    header, separator, parent = _CSM.split(b"\n", 2)
    return b"\n".join((header, separator, b"".join(map(_row, pairs)) + parent))


def _children(second: Pair | None = _SECOND) -> Data:
    site, _ = _siblings()
    if second is None:
        return site  # Two occurrences of the same physical master.
    cell, library = second
    spec = site["drawing"]
    oa, bindings = site["drawing_oa"], site["drawing_bindings"]
    device = spec["instances"]["C"]
    device["variant"] = "Sibling"
    bindings["spec_sha256"] = sha(spec)
    oa["libraries"][library] = "/toy/" + library
    master = deepcopy(oa["variants"]["Child"])
    master.update(cell=cell, library=library, layout_sha256=sha(second))
    oa["variants"]["Sibling"] = master
    bound = deepcopy(bindings["variants"]["Child"])
    bound["layout_sha256"] = master["layout_sha256"]
    for kind in ("drc", "lvs"):
        bound[kind].update(layout_sha256=master["layout_sha256"], report_sha256=sha([kind, second]))
    bound["geometry_sha256"] = sha(
        dict(
            library=library,
            cell=cell,
            kind="child",
            scale=site["geometry"]["scale"],
            box=device["box"],
            terminals=sorted(
                [p["terminal"], oa["layers"][p["layer"]], master["purpose"], *p["box"]]
                for p in device["access"]
            ),
        )
    )
    bindings["variants"]["Sibling"] = bound
    return site


def _case(
    output: bytes, summary: bytes, detail: bytes = _MATCH, *, site: Data | None = None
) -> Records:
    # Build all size, hash and projection pairs from the actual test strings, including faults.
    template, guest, oa = _records(output, summary, detail, lvs=True)
    if site is None:
        site = _children()
    reports = site["reports"]
    reports.update(template["reports"])
    for row in reports["rule_layers"]:
        row["layer"] = "Low"
    site["geometry"]["layer"] = "Low"
    site["targets"] = [dict(library="DemoCanvas01", path="/toy/DemoCanvas01")]
    bindings = site["drawing_bindings"]
    site["cell"] = bindings["cell"] = reports["cell"]
    libraries = site["drawing_oa"]["libraries"]
    del libraries[bindings["source_library"]]
    bindings["source_library"] = reports["schematic_library"]
    bindings["source_path"] = "/toy/" + bindings["source_library"]
    libraries[bindings["source_library"]] = bindings["source_path"]
    check_registration(site)
    return site, guest, oa


def _matched(records: Records) -> str:
    previous = deepcopy(records)
    result = parse(*records, "lvs", 1, drawing=True)
    assert records == previous
    assert result["complete"] is True and result["verdict"] == "MATCH"
    assert result["total"] == 0 and result["markers"] == result["unbound_pins"] == []
    return str(result["report_sha256"])


def _reject(records: Records, *, drawing: bool = True) -> None:
    with pytest.raises(LayoutRejected, match="personal_report_invalid_or_incomplete"):
        parse(*records, "lvs", 1, drawing=drawing)


def test_flattened_children_and_both_explicit_orders_keep_distinct_originals() -> None:
    choices = ((), (_FIRST,), (_SECOND,), _BOTH, _BOTH[::-1])
    digests = {_matched(_case(_log(p), _summary(p))) for p in choices}
    assert len(digests) == len(choices)
    assert parse(*_case(_TRANSCRIPT, _CSM), "lvs", 1)["verdict"] == "MATCH"
    _reject(_case(_log(), _summary()), drawing=False)


def test_one_row_per_master_and_not_per_occurrence() -> None:
    one = (_FIRST,)
    _matched(_case(_log(one), _summary(one), site=_children(None)))
    _reject(_case(_log(one * 2), _summary(one * 2), site=_children(None)))


@pytest.mark.parametrize(
    ("logged", "summarized"),
    [
        (_BOTH, ()),
        ((), _BOTH),
        (_BOTH, (_FIRST,)),
        ((_SECOND,), _BOTH),
        ((_FIRST,), (_SECOND,)),
        (_BOTH, _BOTH[::-1]),
        (_BOTH[::-1], _BOTH),
        ((_FIRST, _FIRST), (_FIRST, _FIRST)),
    ],
)
def test_no_one_sided_missing_reordered_or_duplicate_comparisons(
    logged: Pairs, summarized: Pairs
) -> None:
    _reject(_case(_log(logged), _summary(summarized)))


@pytest.mark.parametrize(
    "pair",
    [
        ("Tile", "Catalog"),  # Registered primitive.
        ("Sibling", "OtherCatalog"),  # Variant key substituted for the physical cell.
        ("Child", "OtherCatalog"),
        ("Leaf", "Catalog"),
        ("Unknown", "Catalog"),
        ("Child", "Missing"),
        ("child", "Catalog"),
    ],
)
def test_both_streams_lie_about_the_same_master(pair: Pair) -> None:
    _reject(_case(_log((pair,)), _summary((pair,))))


def test_parent_cycle_and_ambiguous_child_source_even_if_not_all_are_printed() -> None:
    for pair in (("PlaceholderTop", "OtherCatalog"), ("Child", "OtherCatalog")):
        _reject(_case(_log((pair,)), _summary((pair,)), site=_children(pair)))
        _reject(_case(_log((_FIRST,)), _summary((_FIRST,)), site=_children(pair)))
    excess = tuple((f"Cell{i}", "Catalog") for i in range(513))
    _reject(_case(_log(excess), _summary(excess)))


@pytest.mark.parametrize("ext", [".csm", ".cls"])
def test_projected_file_must_still_have_its_original_bytes_and_manifest(ext: str) -> None:
    records = _case(_log(), _summary())
    guest = records[1]
    (capture,) = (r for r in guest["capture"]["native_files"] if r["ext"] == ext)
    (manifest,) = (r for r in guest["reports"]["native_files"] if r["ext"] == ext)
    manifest["sha256"] = sha("different file")
    _reject(records)
    capture["sha256"] = manifest["sha256"]
    _reject(records)


def test_incomplete_or_reindexed_log_cannot_prove_a_match() -> None:
    records = _case(_log(), _summary())
    guest = records[1]
    shapes = guest["capture"]["log_shapes"]
    stdout = next(s for s in shapes if s["role"] == "assura.stdout")
    stdout["tail_truncated"] = True
    _reject(records)
    stdout["tail_truncated"] = False
    signal = next(s for s in guest["signals"] if s["role"] == "assura.stdout")
    signal["lines"][3][0] += 1
    _reject(records)


@pytest.mark.parametrize(
    "fault",
    [
        "layer",
        "parent",
        "source",
        "target",
        "spec",
        "master",
        "signature",
        "parameters",
        "geometry",
        "mandatory",
        "drc",
        "lvs",
        "deck",
        "runset",
        "pack",
        "revision",
        "missing",
    ],
)
def test_child_record_changes_after_review_must_stop_the_reader(fault: str) -> None:
    records = _case(_log(), _summary())
    site = records[0]
    oa = site["drawing_oa"]
    bound = site["drawing_bindings"]
    child = bound["variants"]["Child"]
    other = sha("changed")
    if fault == "layer":
        oa["layers"]["Opening"] = oa["layers"]["High"]
    elif fault == "parent":
        site["cell"] = "Other"
    elif fault == "source":
        site["reports"]["schematic_library"] = "Other"
    elif fault == "target":
        site["targets"][0]["library"] = "Other"
    elif fault == "spec":
        bound["spec_sha256"] = other
    elif fault == "master":
        oa["variants"]["Child"]["layout_sha256"] = other
    elif fault == "signature":
        child["lvs"]["report_sha256"] = "0" * 64
    elif fault == "parameters":
        child["parameters_sha256"] = other
    elif fault == "geometry":
        child["geometry_sha256"] = other
    elif fault == "mandatory":
        child["mandatory"] = ["unresolved"]
    elif fault == "drc":
        child["drc"]["total"] = 1
    elif fault == "lvs":
        child["lvs"]["verdict"] = "MISMATCH"
    elif fault in ("deck", "runset", "pack"):
        child["lvs"][fault + "_sha256"] = other
    elif fault == "revision":
        child["drc"]["layout_sha256"] = other
    else:
        del oa["variants"]["Sibling"]
    _reject(records)


def test_bad_grammar_boundaries_and_diagnostics() -> None:
    first = _comparison(_FIRST)
    log, summary = _log(), _summary()
    for bad in (
        log.replace(first, first + b"unexpected line\n"),
        log.replace(b"Top cell ", b"unrelated\nTop cell "),
        first + _log((_SECOND,)),
        _log((_SECOND,)).replace(_MATCH, _MATCH + first),
        log.replace(b"Comparing ", b"comparing ", 1),
        log.replace(b"Comparing ", b"Comparing 1 ", 1),
        log.replace(b" vs ", b" versus ", 1),
        log.replace(b"Top cell PlaceholderReference", b"Top cell Other"),
        log.replace(_MATCH, _MATCH * 2),
        log.replace(_MATCH, b"** Error: truncated\n" + _MATCH),
        b"Fatal diagnostic\n" + log,
        log.replace(b"Total errors: 0 0", b"Total errors: 1 1"),
        log.replace(b"Assura LVS terminated normally.", b"Assura LVS aborted."),
    ):
        _reject(_case(bad, summary))
    # A malformed or orphaned comparison cannot silently become a flat match.
    _reject(_case(_log((_FIRST,)).replace(b"Comparing ", b"COMPARING "), _CSM))
    for bad in (
        summary.replace(b"Schematic    |", b"Wrong    |"),
        summary.replace(b"------------", b"not a separator"),
        summary.replace(_row(_FIRST), _row(_FIRST) + b"other\n"),
        summary.replace(b"matched", b"matched, pin errs *", 1),
        summary.replace(b"matched", b"errors *", 1),
        summary.replace(b"Child schematic DemoDiagram", b"Child schematic Other"),
        summary.replace(b"PlaceholderReference", b"Other"),
        summary.replace(b"PlaceholderTop layout DemoCanvas", b"Other layout DemoCanvas"),
        summary.replace(_MATCH, b""),
        summary + _MATCH,
    ):
        _reject(_case(log, bad))
    for detail in (b"", _MATCH * 2, _MATCH + b"extra diagnostic\n"):
        _reject(_case(log, summary, detail))


def test_only_top_cell_reductions_and_existing_parallel_bounds_apply() -> None:
    child = (_FIRST,)
    log, summary = _log(child), _summary(child)
    accepted = log.replace(_MATCH, _BLOCK + _AREA * 6 + _MATCH)
    _matched(_case(accepted, summary, site=_reviewed()))
    for bad in (
        accepted.replace(_MATCH, _AREA + _MATCH),
        accepted.replace(_MATCH, _BLOCK * 8 + _MATCH),
        accepted.replace(b"4.000", b"4.001", 1),
        _AREA + accepted,
        accepted.replace(b"Top cell ", _AREA + b"Top cell "),
    ):
        _reject(_case(bad, summary, site=_reviewed()))
