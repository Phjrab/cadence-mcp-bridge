# 2.2.0 release notes — candidate preparation

This additive update helps operators plan a bounded change, verify the saved
revision and compare retained results without sending the same job twice.
It builds on [v2.1.0](https://github.com/Phjrab/cadence-mcp-bridge/releases/tag/v2.1.0).
The candidate awaits approval. See [installation and rollback](INSTALL.md)
and the [qualification record](QUALIFICATION.md) before changing clients.

## Changes since v2.1.0

| Area | What changed | Merged PRs |
| --- | --- | --- |
| Explicit candidate batches | Plan a finite list, retain each child's identity and reconcile interrupted work. Compare eligible results against the same declared conditions. | #163 |
| Revision-bound edits | Inspect, fork, select, plan, apply and compare owned revisions. Added orientation checks, a registered delay result and staged regression coverage. | #167, #168, #179 |
| Saved changes and comparison | Verify registered parameter changes after reopen. Connect saved revisions to retained analyses and CLI comparisons with durable provenance. | #169, #170, #171 |
| Operator research tools | Added bounded generation, dedicated editing and read-only profiles, retained measurement readers and checks on the independently reopened change. Fixed guest interpreter compatibility and receipt handling. | #172, #173, #174, #175 |
| Declarative workflows | Use a case and operator catalog for schematic generation, validation and analysis. Resume a candidate from a manifest and journal. Re-evaluate eligible transient captures without another acquisition. Added compact results, timing records and drawing checks. | #176 |
| Operator and contributor guidance | Updated setup guidance, client and design-rule handoffs, archived regression evidence and consolidated the branch history record. | #177, #178, #179, #180, #181 |

Start with the [candidate guide](../../EXPLICIT_CANDIDATES_01.md),
[schematic workflow](../../generic-schematic-workflow.md),
[transient workflow](../../paper-transient-workflow.md),
[prelayout workflow](../../prelayout-workflow.md) or
[revision guide](../../LAYOUT_MCP_CLI.md). Experimental operations require
their documented operator bindings, evidence and authority.

## Compatibility and migration

- The default catalog grows from 85 to 93 tools. The installed transition
  check compares every field of all 85 previous declarations. The original
  22 legacy declarations remain covered by the compatibility audit.
- Eight additions are `cadence_layout_inspect`, `cadence_layout_fork`,
  `cadence_layout_select`, `cadence_layout_plan`, `cadence_layout_apply`,
  `cadence_layout_diff`, `cadence_cmos_delay_result` and
  `cadence_storage_summary_v2`. A fully enabled synthetic operator catalog
  exposes 113 tools, retaining the previous 96 declarations. Actual visibility
  depends on configuration.
- **Storage compatibility fix for this candidate.** The original
  `cadence_storage_summary` keeps its published output range. Choose
  `cadence_storage_summary_v2` if advertised. It returns the same fields and
  can represent larger registered limits. For a limit outside the original
  range, the old tool returns a non-retryable `invalid_configuration` error
  identifying the new tool. No value is clipped and no limit is raised.
- Existing CLI commands, `serve`, `serve-operator` and the unconfigured
  default launch remain available. Existing settings work without a rewrite.
  New bindings are optional. Keep rollback-compatible files separate from
  settings expanded for 2.2.0. A new host package grants no remote access.
- The Windows runtime lock advances `opentelemetry-api` from 1.44.0 to
  1.45.2 (#170). Use each version's own lock during upgrades and rollback.
  The separate development-only `filelock` refresh to 4.3.3 leaves the
  candidate's exported runtime dependencies unchanged.

## Supported scope and limits

The supported deployment remains the Windows host and the documented
operator-managed environment. A successful CLI validation establishes only
the checks it ran. Generation, native activation, execution and client
acceptance each require their own evidence. A new drawing needs independent
verification. Retained results belong to the registered acquisition and
conditions. Missing, failed or unknown work keeps its recorded state.

This release preparation does not qualify arbitrary designs, unattended
optimization, physical signoff, unrestricted file access or new client
deployments. Installing or rolling back the host never resets consumption,
renews a grant or authorizes a retry.

## Distribution

The proposed GitHub attachment set is the wheel, curated source archive,
hash-locked runtime requirements, three guides, dependency license inventory,
release gate and SHA-256 manifest. Publication requires separate approval of
the exact commit and hashes. No PyPI, MCPB or marketplace distribution is
planned.

Apache-2.0 covers the project's original code within its rights. Dependencies,
clients and vendor software retain their own terms. The curated archives
exclude imported planning material and operator data. Redistribution of the
whole repository, history or external adaptations remains
`LEGAL_REVIEW_REQUIRED`.
