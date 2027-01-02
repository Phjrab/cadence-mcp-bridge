# Schematic and library rules

Plan a fresh owned revision. Preserve every original definition, digest, operation ID,
approval and saved view. Keep the DUT, children and bench together for review.
Use the same circuit connections, device values, port directions and stimuli throughout.

## Route the sheet

* Measure each R0 master and the centered basic iopin used for ports. Record the
  master, outward grid bounds, exact native bounds, terminal centers, escape sides
  and evidence digest. Check orientations, terminal names and the routing grid.
* Keep a supplied readability profile. Where one is missing, supply measured_symbols
  and let the planner assign slots and port sides. Use input-to-output flow, align
  complementary devices and keep the supply above and return below where applicable.
  Review the overview and device details for crossings, names and visible values.
* Use actual connected wires by default. On failure, identify the missing measurement
  or routing obstruction and revise the plan. Only an explicit wiring_mode of
  label_only requests named stubs on the research writer. The generic writer
  requires routed geometry. Report the mode of every sheet.
* On new v6 sheets, keep the device name and W/L or passive value together.
  Use one value height and consistent name positions for like devices in a row.
  Keep wires and other devices clear of the caption and its attachment.
  Provide measured_text_widths when available. Inspect
  each cell's column_spacing in placement, including reasons for any pitch
  above two symbol widths. Review the overview and block SVGs on dense sheets.
  Route body ties directly toward the matching source or supply. Allow
  room for labels before diverting a wire. Compare crossings, bends and
  length_ticks in routing. Omit a group name if it cannot sit beside a member.
  Keep older profiles intact.
* Check the planned definition digest and review the new plan. Only after authorization
  create the fresh views. Reopen independently, compare contacts, wires and names,
  then compare the effective netlist. An offline preview cannot establish an OA save.

## Confirm Library Manager visibility

Use the user's ordinary Virtuoso session. Resolve the library with ddGetObj and
compare its read path with the intended persistent OA directory. Check each
ddGetObj(library cell view) for the DUT, children, testbench, symbols and any layout.
Report the library/cell/view names and any missing views. A job-local cds.lib and
a successful save alone leave visibility unverified.

If the mapping is absent, request approval before using Library Path Editor to add
`DEFINE <library> <persistent OA directory>` to the active cds.lib. Preserve existing
definitions and includes. Reuse a correct mapping. On a name conflict keep the old
revision accessible and select a distinct name. Refresh Library Manager and repeat
the checks. Never edit the user's cds.lib without approval.
