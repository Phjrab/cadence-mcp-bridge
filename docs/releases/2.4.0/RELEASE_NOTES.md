# 2.4.0 release notes for review

This version is unreleased. See [planning examples](../../DESIGN_DEFAULTS.md)
and [verification limits](QUALIFICATION.md).

* New schematic plans derive missing readability profiles from measured
  symbols. Missing geometry or a routing failure stops planning with a reason.
  The research writer requires an explicit `label_only` choice for named
  stubs. The generic schematic planner supports `routed` sheets.
* New automatic profiles use measured symbol and text widths, compact routing
  and local retries. Review reasons for pitch above two symbol widths and
  [same-size comparisons](../../examples/placement/README.md).
* [Routing comparisons](../../examples/placement/routing/README.md) show
  crossings, bends and wire length. New plans fit labels around straight
  supply drops and compare wider gaps before diverting wires. Group names
  appear only next to a member with enough room.
* [Device names and values](../../examples/placement/labels/README.md)
  stay together. W/L matches passive value height. Like devices on one
  row share a consistent name position. Earlier profiles keep their geometry.
* [#193](https://github.com/Phjrab/cadence-mcp-bridge/pull/193) adds
  [documentation figures](../../examples/documentation/README.md).
  Select `--preview-style documentation` for a static SVG, a drawing report
  and a value table. Geometry remains the default. This display option
  preserves the original definition, native routes and netlist.
* Drawing previews and results flag potential differential pairs and mirrors,
  missing analog constraints and unevaluated checks. Document intentional
  omissions. Rail reports include length, minimum width, vias, optional
  sheet-resistance estimates and shared segments on traceable trees.
* Check ordinary library visibility independently of a successful save.
  Missing evidence leaves the status unverified. Registration requires
  user approval for changes to the ordinary library map.
* Installed MCP resources provide schematic, layout and power rules.
  Existing cases keep their identifiers. Use a fresh campaign for new
  drawings and retain old receipts for lookup and identical-ID replay.
