# 2.4.0 candidate qualification

This candidate is unreleased. The host evidence uses public synthetic inputs
and isolated installations. Use the commit identifier on the
[review](https://github.com/Phjrab/cadence-mcp-bridge/pull/218) to match
the build to its CI run. Repeat affected checks after any code change.

## Passed

* The [placement comparison](../../examples/placement/README.md) covers
  15 sheets from seven examples. All stayed within two symbol widths.
  Eight sheets include MOS, resistor or capacitor frames. The maximum
  observed ratio was 1.70. An intentionally oversized clearance returned
  an explanation. Mirroring, overlap checks, connectivity and the synthetic
  netlist comparison passed.
* [Grouped labels](../../examples/placement/labels/README.md) use the same
  height for W/L and passive values. The current mirror's three captions
  align below the devices at 1.65 symbol widths of pitch. The v4 and v5
  definition, drawing and native program digests remain pinned.
* [Routing checks](../../examples/placement/routing/README.md) cover all
  15 sheets, including benches. From v5 to v6, crossings fell from 9 to 4,
  bends from 251 to 126 and length from 4,278 to 3,766 grid ticks. The
  mirror returned to its single pre-label crossing. Its three body ties
  drop directly to local source taps. No sheet gained crossings or bends.
  The second track-and-hold bench added 23 ticks to remove one crossing
  and five bends. Group headings fit beside their members or were omitted.
* Historical definitions, drawing data, native instructions and 55 geometry
  SVGs matched the pre-placement build. The documentation integration also
  preserved all 55 v4 geometry previews and the corresponding native plans.
* [Documentation figures](../../examples/documentation/README.md) from
  [#193](https://github.com/Phjrab/cadence-mcp-bridge/pull/193) were rendered
  and inspected for four examples. All 11 devices, 38 terminal assignments
  including bodies and 18 ports were accounted for. Geometry and direction
  checks covered text bounds, wire clearance, junctions, source arrows,
  mirror gates and exact component values. No unresolved links appeared.
* Clean host installation and stdio discovery returned 93 default tools
  and three rule resources matching the packaged files. The distribution
  audit checked both the wheel and source archive.
* The [transition verifier](../../../scripts/verify-version-transition.py)
  used the published 2.3.0 wheel and matching lock. Isolated upgrade,
  rollback and restoration preserved settings, synthetic journals, replay
  identities and duplicate-claim rejection. It pins the three conditional
  tool declarations that share the readability schema.

## Failed

No outstanding failures in the completed host checks.

## Unverified

* Native connection and rule discovery with a separate candidate installation.
* Default routing, save, independent reopen, spacing, screen capture and
  netlist comparison on a new library and a fresh generic schematic.
* Agreement of the documentation figure with the saved native circuit,
  including devices, values and connections.
* Visibility in the ordinary Library Manager. A change to the user's
  `cds.lib` requires prior approval.
* A native DC run, missing-constraint warnings on an analog layout and a
  separate corrected copy with zero DRC violations and matching LVS.
* Native rail geometry, shared sections and resistance estimates where
  sheet data exists. Current capacity remains unverified.
* Return to the existing 2.3.0 environment and retrieval of prior work.
  The isolated synthetic transition cannot establish this result.
