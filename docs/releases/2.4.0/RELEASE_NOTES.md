# 2.4.0 release notes for review

This version is unreleased. See [planning examples](../../DESIGN_DEFAULTS.md)
and [verification limits](QUALIFICATION.md).

* New schematic plans derive missing readability profiles from measured
  symbols. Missing geometry or a routing failure stops planning with a reason.
  The research writer requires an explicit `label_only` choice for named
  stubs. The generic schematic planner supports `routed` sheets.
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
