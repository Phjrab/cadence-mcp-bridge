"""Fictional geometry in the same units as the public placeholder pack."""

from uuid import uuid4

from layout_rule_fixtures import EXAMPLE
from test_layout_models import fixture_snapshot

from cadence_mcp_bridge.layout_models import LayoutBBox, LayoutPoint, LayoutTechnology
from cadence_mcp_bridge.layout_rules import read_rule_pack
from cadence_mcp_bridge.layout_v2_models import (
    AddPathEdit,
    AddViaEdit,
    Geometry,
    GeometryCatalog,
    LayoutApplyRequestV2,
    LayoutPlanRequestV2,
    LayoutSnapshotV2,
    ParameterValue,
    PlaceInstanceEdit,
    RouteWidth,
    SchematicCDF,
)


def baseline():
    pack, digest = read_rule_pack(EXAMPLE)
    observed = pack.observed
    binding = fixture_snapshot().binding
    device = SchematicCDF(
        schematic_name="MockInst",
        schematic_instance_id="fictional-device",
        master=observed.pcells[0],
        effective_cdf=(
            ParameterValue(name="toySpan", value_type="float", value="333.5"),
            ParameterValue(name="toyCount", value_type="int", value="33"),
        ),
        bbox_dbu=LayoutBBox(
            lower_left=LayoutPoint(x=-5, y=-10), upper_right=LayoutPoint(x=200, y=100)
        ),
    )
    catalog = GeometryCatalog(
        design_id=binding.design_id,
        workspace_id=binding.workspace_id,
        source_baseline_sha256=binding.source_baseline_sha256,
        rule_pack_sha256=digest,
        schematic_library="Design",
        schematic_cell="ExampleSource",
        schematic_tree_sha256="b" * 64,
        placements=(device,),
        vias=observed.vias,
        widths=tuple(
            RouteWidth(
                layer=p.layer,
                purpose=p.purpose,
                minimum_dbu=pack.minimum_width_dbu((p.layer, p.purpose)),
            )
            for p in observed.layers
        ),
    )
    snapshot = LayoutSnapshotV2(
        binding=binding,
        source_baseline_sha256=binding.source_baseline_sha256,
        owned=True,
        read_only=False,
        provenance="synthetic_fixture",
        technology=LayoutTechnology(
            dbu_per_um=observed.dbu_per_um,
            manufacturing_grid_dbu=observed.grid_dbu,
            allowed_layer_purposes=observed.layers,
            supported_orientations=("R0", "R90"),
            provenance="synthetic_fixture",
        ),
        geometry=Geometry(catalog_sha256=catalog.sha256, rule_pack_sha256=digest),
    )
    request = LayoutPlanRequestV2(
        binding=binding,
        operation_id=str(uuid4()),
        expected_baseline_sha256=snapshot.semantic_sha256,
        edits=(
            PlaceInstanceEdit(
                kind="place_instance",
                object_id="placed",
                master_id=device.master.master_id,
                schematic_instance_id=device.schematic_instance_id,
                parameters=device.effective_cdf,
                origin_um=("30", "-10"),
                orientation="R90",
            ),
            AddPathEdit(
                kind="add_path",
                object_id="track",
                layer=observed.layers[0].layer,
                purpose=observed.layers[0].purpose,
                width_um="124",
                points_um=(("0", "0"), ("500", "0"), ("500", "300")),
            ),
            AddViaEdit(
                kind="add_via",
                object_id="joint",
                via_id=observed.vias[0].via_id,
                origin_um=("500", "250"),
            ),
        ),
    )
    return snapshot, request, pack, catalog


def approved(plan):
    return LayoutApplyRequestV2(plan=plan, expected_plan_sha256=plan.plan_sha256)
