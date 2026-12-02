---
name: readable-analog-schematics
description: Lay out analog DUTs and testbenches as readable Virtuoso schematics with measured symbol geometry, connected signal wires and independently checked saved views.
---

Use the circuit definition's original links, stimulus, device masters and effective sizing. Preserve the working library's existing cells.

Assign stages to columns in signal-flow order. Stack series devices, align the two differential and mirror branches, and place their input ports near the corresponding gates. Use the schematic-specific reference for input entry sides. Route the positive rail above and return below, with each end connected to an actual device. Preserve the common bias, first-stage output and final output as identifiable conductor trees. Keep intentional islands explicit in `label_nets`. Split four-arm branches into separate T junctions, counting the short escape from each device terminal. Check both the DUT and bench.

Capture the actual R0 master bounds and terminal contact centers in drawing units. Use the measured symbol snap step when contacts align with it. Keep exact off-grid bounds for native validation, then round bounds outward for routing. Record the geometry evidence digest. Reuse it only for the same master revision and confirm the live shape and terminal centers in the writer and reader.

Run `python -m cadence_mcp_bridge.schematic_readability` with the definition, style profile, target cell, output definition, drawing JSON and optional preview directory. The synthetic inverter profile in `docs/examples/research/` illustrates the schema. For this OTA the measured-geometry compiler and functional grouping are alongside that example. Inspect the overview, stage details, wire islands, junctions, nonconnecting crosses and reserved label bounds. Adjust the presentation profile when these conflict.

Send a reviewed fresh-revision operation through the existing registered generation path. Compare terminal connectivity, effective netlist and device properties with the reference after save and independent reopen. Keep the resulting OA revision and native receipts. Record headless wire checks, host preview and actual visible-session review separately. The viewport scale applies to the presentation. MOS dimensions remain electrical inputs.

Measure the active drawing canvas and fit the verified terminal spans to its actual dimensions. Align matched branches and confirm symbols and labels in an independently opened native view.

Verify each symbol orientation using its native transformed contacts and asymmetric bounding box. Match each gate and bulk terminal to the original connection.

For a new circuit declare the complete DUT and bench in the same generic case JSON. Keep one versioned profile per sheet. Use `generic_schematic_display.profile_from_slots` and `prepare_sheet` with named functional groups, pin sides and measured master frames. The three cases in `docs/examples/generic-schematic/` cover matched branches, a sample/hold and a resistively loaded MOS. A sense-only bench net needs a real terminal or a declared physical load consistent with the experiment. Preserve its high-impedance electrical purpose.

Group sampling switches and phase controls together and place the feedback branch where its two endpoints are easy to trace. Display passive values in a dedicated text lane. Order delay stages in signal-flow order.

Size each child symbol for its role on the parent sheet. For a five-terminal amplifier, draw a compact triangle with two signal inputs at the left, output at the right and short supply stubs on top and bottom. Establish the signs from a transfer measurement or another verified polarity witness before assigning the two glyphs. Keep the existing formal names and net mapping. Compare physical symbol width and height on a common fixed-scale parent screenshot, then inspect the complete feedback and load paths at fit. See `docs/examples/generic-schematic/display/sc-integrator-compact.json` for the child and parent declarations, including the polarity witness digest.

Align facing device terminals before routing a series signal path. On a common-source stage, try a direct load-to-drain segment and the nearest reachable same-net source/body junction. Use `prefer_direct_wires` on an appropriate presentation profile and inspect the saved wires for unnecessary jogs. Preserve four distinct MOS terminals, all declared net attachments, clearance around the device and the original netlist. Count segments, bends and junctions along the named path and inspect the actual VM screenshot at the same scale.

Capture the full editor overview and selected group detail after independently reopening the saved revision. Bind library/cell/view, revision, electrical fingerprint and actual PNG digest to each capture. Save the real canvas rectangle excluding editor controls and the observed `hiGetViewBBox` after zoom settles. `native_annotation_regions` maps full annotation lanes into those screen coordinates for image inspection. Check overview signal and feedback paths, ports and key names; check actual glyphs, W/L/m, C/R and junctions in detail. Aim for 60–85 percent use of the limiting canvas dimension and roughly 12 px main text. Record measured or still unreadable examples, one actual screen resolution suffices. Keep actual native plot exports, interactive editor captures and planned view geometry separately identified. Attach the independently generated OA netlist comparison to the corresponding revision.
