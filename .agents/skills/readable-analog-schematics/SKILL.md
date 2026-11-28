---
name: readable-analog-schematics
description: Lay out analog DUTs and testbenches as readable Virtuoso schematics with measured symbol geometry, connected signal wires and independently checked saved views.
---

Use the circuit definition's original links, stimulus, device masters and effective sizing. Preserve the working library's existing cells.

Assign stages to columns in signal-flow order. Place stacked devices on one column, differential branches on adjacent columns at matching heights, and mirror legs at corresponding row levels. Put positive power above the block, return below, input pins to the left and outputs to the right. Stage-local nets use continuous Manhattan wire trees. Assign labels to rails, common bias or intentionally distant nets through `label_nets`. Check both the DUT and bench.

Capture the actual R0 master bounds and terminal contact centers in drawing units. Use the measured symbol snap step when contacts align with it. Keep exact off-grid bounds for native validation, then round bounds outward for routing. Record the geometry evidence digest. Reuse it only for the same master revision and confirm the live shape and terminal centers in the writer and reader.

Run `python -m cadence_mcp_bridge.schematic_readability` with the definition, style profile, target cell, output definition, drawing JSON and optional preview directory. The synthetic inverter profile in `docs/examples/research/` illustrates the schema. For this OTA the measured-geometry compiler and functional grouping are alongside that example. Inspect the overview, stage details, wire islands, junctions, nonconnecting crosses and reserved label bounds. Adjust the presentation profile when these conflict.

Send a reviewed fresh-revision operation through the existing registered generation path. Compare terminal connectivity, effective netlist and device properties with the reference after save and independent reopen. Keep the resulting OA revision and native receipts. Record headless wire checks, host preview and actual visible-session review separately. The viewport scale applies to the presentation. MOS dimensions remain electrical inputs.
