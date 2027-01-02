# Analog layout rules

Read cadence://rules/power-ground before routing. Inspect the registered schematic,
actual terminals, device dimensions, grid, layers, vias and rule pack. Stop if
required process data is absent. Review the floorplan before creating a copy.

* Identify differential pairs by common tail, distinct gates and drains, and like
  devices. Look for a diode-connected reference sharing its gate and source with
  mirror outputs. These are candidates. Confirm polarity, multiplicity, ratios,
  matching intent, body ties and surroundings against the schematic.
* Register symmetry axes and orientation relations, balanced dummy pairs or array
  borders, and guard openings and membership. Check edge environment, well ties,
  and matched routing. Use centroid placement where the matching strategy requires it.
* Classify sensitive signals and clocks. Keep switching paths away from high
  impedance nodes. Register the required separation. Review the actual routing,
  shielding and return paths together.
* Review design_review in preview and on the saved result. Resolve unregistered
  constraints or record specific reasons in the operator's design_review.omissions
  for intentional omissions. Never report zero checked items as a passing check.
  A reason cannot waive a registered constraint or a DRC/LVS finding.
* Keep each candidate in a fresh owned revision. Compare saved and independently
  reopened geometry, verify ordinary Library Manager visibility as described in
  cadence://rules/schematic, then run authorized DRC and LVS against that same
  revision. Keep every failure and repeat required checks after changes.
