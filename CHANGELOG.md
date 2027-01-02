# Changelog

## 2.4.0 (unreleased)

- Route new schematic sheets from measured symbols by default. Research
  generation requires an explicit label-only choice for stubs.
- Pack new [schematic plans](docs/examples/placement/README.md) around measured
  bodies, visible notes and routed tracks. Report excessive pitch and supply
  block views on dense sheets. Keep each name and value together, align
  like devices in a row and match W/L text height to passive values.
- Compare [routed candidates](docs/examples/placement/routing/README.md)
  by crossings, bends and length. Keep bulk ties local and hide group names
  that cannot fit next to their devices. Preserve v1–v5 geometry on replay.
- Add opt-in [documentation SVGs](docs/examples/documentation/README.md)
  from [#193](https://github.com/Phjrab/cadence-mcp-bridge/pull/193).
  Geometry remains the default. Keep exact values and unresolved links with
  the figure, separate from saved views and netlists.
- Review analog matching candidates, missing constraints, intentional
  omissions and supply and ground geometry in personal drawing previews
  and results. Report ordinary Virtuoso library visibility separately.
- Install [three design rule documents](docs/DESIGN_DEFAULTS.md) with the
  bridge and expose them through read-only MCP resources.

## [2.3.0](https://github.com/Phjrab/cadence-mcp-bridge/releases/tag/v2.3.0)

- Operator setup checks workspace and library selection before client export.
- Experimental drawing, DRC, LVS and reporting are off by default. With an
  approved site adapter, a person or agent can review violation types and
  locations, revise the plan, draw a fresh copy and verify it again.
- Automatic DRC/LVS repair, wire current-capacity verification, parasitic
  extraction (PEX) and post-layout simulation are unsupported. This includes
  automatic correction of shorts, via errors, opens and spacing violations.

See the [release notes](docs/releases/2.3.0/RELEASE_NOTES.md) and
[qualification record](docs/releases/2.3.0/QUALIFICATION.md).
