# 2.3.0rc4 · layout repair preview

New [copy registration checks](LAYOUT_COPY_REGISTRATION.md) compare the active runtime inventory and protect distinct destinations across control histories. [Paired control review](LAYOUT_ASSURA_CONTROLS.md) supports a reference archive before a candidate reader is available. Replay cannot produce a native result or activate an adapter. An independent reference route and protected acquisition remain necessary.

The [read-only storage check](LAYOUT_OCCUPANCY.md) requires two matching observations of both job trees, independent library measurements and the active reservation ledger before native repair. A survey cannot authorize work or replace a refusal by the installed worker.

This build retains the previous timeout fix. The guest copy and verification transports now cap the remaining timeout at the original limit even when two clock readings fall on the same tick. The transport still rejects expired work.

**Unpublished review candidate. Native qualification is pending.** The version is applied in an isolated build tree. The checkout retains its published version declarations until the release decision. Do not tag or publish this candidate.

## What is available

- A [dedicated MCP profile](LAYOUT_REPAIR.md) for owned copies, immutable revisions and separately submitted checks, status and results. Ordinary discovery and existing launch modes keep their own contracts.
- [Geometry edits](LAYOUT_OWNED_EDITS.md) for rectangles, paths, vias, devices and pin text. The correction loop locks device identity and sizing. An independent reopen must match the complete prediction.
- [Fixed Assura jobs](LAYOUT_ASSURA.md) and [legacy worker adapters](LAYOUT_ASSURA_GUEST.md) behind operator admission. Results bind the exact revision and profiles. The package requires site custody checks, a verified installation-specific result exporter and registered protected destinations.
- A [physical design review](LAYOUT_ANALOG.md) and [two complementary skills](../.agents/skills/layout-repair/SKILL.md). Geometric and matching failures block completion independently of DRC and LVS.
- A standalone synthetic exercise covering spacing, width, open and short faults. Its topology-specific proposal tool is absent from native discovery. The native agent uses the structured evidence and typed edit planner.

The dedicated inverter exercise checks geometric minimums only when explicitly scoped that way. **Wire and via current capacity is unverified.** Unknown current is never represented as zero. No electromigration, post-layout simulation or manufacturing qualification is claimed.

## Upgrade and return to 2.2.0

Keep the 2.2.0 wheel, hash-locked runtime, client command and private settings intact. Rehearse in a separate environment using [verify-version-transition.py](../scripts/verify-version-transition.py) with `--published-wheel`, `--published-lock`, `--candidate-wheel`, `--candidate-lock` and a new private `--workspace`. The rehearsal installs 2.2.0, replaces it with the candidate, returns to 2.2.0 and reinstalls the candidate. Check the complete tool declarations, previous CLI grammar, settings schema, context digest, retained state and absence of stale installed modules after each transition. Keep repair history outside the environment and stop the dedicated profile before switching. Never replay an unresolved job as a new one.

A legacy configuration may be readable without a rule pack. Existing development builds require a registered pack for layout write operations and selection. Do not weaken that guard. Confirm the actual site's authorized old operations before declaring full compatibility. No live migration or installed operator profile change is part of this candidate.

## Release gates

| Gate | Required evidence | Candidate disposition |
| --- | --- | --- |
| Native inverter | Detect the isolated intentional violation, self-correct on a fresh copy, recover an open, and obtain fresh zero DRC and matching LVS with mandatory analog checks | Pending controlled qualification |
| Native transmission gate | Build from an empty owned cell, obtain the same final checks | Pending separate authorization |
| Native failure | Stop at the exact limit, retain failed copies, demonstrate unchanged source, prior evidence and resource history | Pending real demonstration |
| Package transition | Exact staged wheel, locked upgrade, rollback and restored MCP exercise | Require the private transition receipt for the exact candidate |
| Release | Review the integrated revision, complete checks, candidate hashes and user approval | No tag or publication |

[PR 188](https://github.com/Phjrab/cadence-mcp-bridge/pull/188) changes operator path resolution. [PR 193](https://github.com/Phjrab/cadence-mcp-bridge/pull/193) changes schematic documentation previews. Review the environment change first, then the preview and the layout series in dependency order. Neither external branch is bundled by this review candidate. Repeat the transition and integration checks if either changes the final tree.
