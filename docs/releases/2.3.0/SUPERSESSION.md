# 2.3.0 candidate review and PR disposition

**Keep the original pull requests and issues open during review.** The proposal is
to review one consolidated commit against current main. This document records
which changes it would replace, which work remains independent and what evidence
is still needed. No merge, issue disposition or release is implied.

## Integration order and conflict

The source comparison starts at [1653da3](https://github.com/Phjrab/cadence-mcp-bridge/commit/1653da3780b6cad14f28a463dbbcc316cad71839)
and ends at [4070947](https://github.com/Phjrab/cadence-mcp-bridge/commit/4070947467565e2a1909024cd3619edfbc7ac4ac).
The latter is the combined source **before** the candidate's scope, version,
documentation and test updates. Review the final commit against its actual
base. The candidate deliberately excludes automatic DRC/LVS repair, wire
current-capacity verification, parasitic extraction and post-layout simulation.
Experimental drawing, DRC, LVS and reporting stay off by default.

1. Apply the workspace and library changes from #188 to the newer base, retaining
   intervening changes on main. Then integrate the setup diagnostics from #215.
2. Resolve the shared export code in `operator_setup._write_runtime` by selecting
   the requested context before checking the native provider and grant. Checking
   the first entry could reject a valid selection or miss an invalid one.
   The check must precede any output creation.
3. Review the retained changes from #211, #212 and #213 in that order. Check
   #216 last because its ground-contact checks depend on the drawing schema.
   Verify that integration preserves report review and redraw by a person or
   agent without exposing automatic correction of shorts, via errors, opens
   or spacing violations. See the [pending redraw check](QUALIFICATION.md).
   The earlier series follows a different history. In particular, #207, #208
   and #210 each branch from #206. Taking #210 alone cannot bring in the other two.

The original PRs should not be merged in sequence on top of the consolidated
commit. Compare each reviewed head below with its own base and check any later
head changes separately. The short hashes identify the reviewed PR heads.

## When to retire a PR

- **Review after merge** — Once the consolidated commit is on main, verify the
  row's remaining condition against the merged files and tests. Retire the
  original only when any remaining work has an explicit disposition.
- **Historical preview** — Retire only after the final package passes the
  [upgrade, rollback and restoration checks](QUALIFICATION.md). Preserve any
  independent prerequisite listed in the row.
- **Keep** — The candidate leaves distinct work outstanding. Preserve the PR
  until that work is independently delivered or explicitly deferred.
- **Issue** — Track independently of PR integration.

| Item | Reviewed head | Recommendation | Evidence and remaining condition |
|---|---|---|---|
| [#188](https://github.com/Phjrab/cadence-mcp-bridge/pull/188) | `bd2863efd1` | Review after merge | Operator locations and library selection are present. Check migration of older contexts, ambiguous library rejection and the shared export path with #215. |
| [#194](https://github.com/Phjrab/cadence-mcp-bridge/pull/194) | `399935ccdb` | Keep | Complete plans preserve parents and verify reopened copies. Individual add, move, resize and delete batches have a separate API. |
| [#195](https://github.com/Phjrab/cadence-mcp-bridge/pull/195) | `751443d86a` | Keep | Verification inputs and results are bound to revisions. The site adapter still owns job launch, time limits and collection. |
| [#196](https://github.com/Phjrab/cadence-mcp-bridge/pull/196) | `f9a6aa35c5` | Keep | Placement and matching checks carry over. Current-based sizing, via counts and the dedicated workflow remain separate. |
| [#197](https://github.com/Phjrab/cadence-mcp-bridge/pull/197) | `01b9f00ab8` | Keep | The adapter interface does not supply the legacy copy and verification workers or their transport tests. |
| [#198](https://github.com/Phjrab/cadence-mcp-bridge/pull/198) | `9e113b4651` | Keep | Geometry checks remain mandatory. Wire current-capacity verification is unsupported. The earlier current policy and its exception remain separate. |
| [#199](https://github.com/Phjrab/cadence-mcp-bridge/pull/199) | `3ddd49ee7d` | Keep | Automatic repair is excluded. Reviewing findings and submitting a new plan does not cover the earlier repair loop or its storage controls. |
| [#200](https://github.com/Phjrab/cadence-mcp-bridge/pull/200) | `af8daaf3a7` | Historical preview | The transition verifier retains declaration and replay comparisons. Verify the exact final packages, including recovery with original settings. |
| [#201](https://github.com/Phjrab/cadence-mcp-bridge/pull/201) | `1701403d8a` | Keep | Transition checks carry over. Verify both workers' dispatch timeout caps and frozen-clock rounding tests independently. |
| [#202](https://github.com/Phjrab/cadence-mcp-bridge/pull/202) | `5caac0251f` | Keep | Usage limits do not establish complete paged traversal, stable file identity or reconciliation with retained history. |
| [#203](https://github.com/Phjrab/cadence-mcp-bridge/pull/203) | `8a8e6f4551` | Historical preview | The transition target has advanced. Keep the underlying retained-storage work in #202 separate. |
| [#204](https://github.com/Phjrab/cadence-mcp-bridge/pull/204) | `7875ea4361` | Keep | Paired report validation leaves independent interpretation and replay of the complete sealed control set outstanding. |
| [#205](https://github.com/Phjrab/cadence-mcp-bridge/pull/205) | `1f8236af49` | Keep | Site checks cover some destination conflicts. Full runtime inventory comparison and normalized collisions across control histories remain separate. |
| [#206](https://github.com/Phjrab/cadence-mcp-bridge/pull/206) | `88972ce82d` | Historical preview | The later transition target can replace this rehearsal. Keep the control and registration procedures in #204 and #205 under review. |
| [#207](https://github.com/Phjrab/cadence-mcp-bridge/pull/207) | `e32ebdd8a5` | Keep | The single-operator profile does not establish worker isolation, mount protection or live kernel quotas. |
| [#208](https://github.com/Phjrab/cadence-mcp-bridge/pull/208) | `497e4640d5` | Keep | Preserve the complete inventory admission check and the second check immediately before child execution. Reported usage alone cannot replace them. |
| [#209](https://github.com/Phjrab/cadence-mcp-bridge/issues/209) | — | Issue | The shared-host proposal explicitly falls outside this release. There is no PR diff to integrate. |
| [#210](https://github.com/Phjrab/cadence-mcp-bridge/pull/210) | `38c08d3fb4` | Review after merge | The paired report test file matches the original. Recheck the reader entry points and rejection of inconsistent reports after the grouped and hierarchical extensions. |
| [#211](https://github.com/Phjrab/cadence-mcp-bridge/pull/211) | `dc6afa09f4` | Review after merge | Partial coverage only. Verify registration, copy-only destinations, independent readback, reporting and default isolation. Record automatic repair as excluded before retiring the original. |
| [#212](https://github.com/Phjrab/cadence-mcp-bridge/pull/212) | `b435f2c4bd` | Review after merge | Offline assembly and grouped shape tests remain. Recheck the extended report reader against grouped and hierarchical examples. |
| [#213](https://github.com/Phjrab/cadence-mcp-bridge/pull/213) | `716b5ac5f6` | Review after merge | Recheck declarative plans, child connectivity and independent observations with #216. Confirm violation type and location, then verify a revised plan on a new copy. |
| [#214](https://github.com/Phjrab/cadence-mcp-bridge/issues/214) | — | Issue | Review the [setup evidence below](#issue-214) independently. Local tests and installed-client observations have different scope. |
| [#215](https://github.com/Phjrab/cadence-mcp-bridge/pull/215) | `fff3ee1bb3` | Review after merge | Early diagnostics use the selected context. Verify the matching setup helper and a mismatch confined to the second context before export. |
| [#216](https://github.com/Phjrab/cadence-mcp-bridge/pull/216) | `cdb9e6a6c9` | Review after merge | All four changed files match the combined source. Recheck the registered ground role, physical connection and reversed-enclosure alias rejection in the final build. |

## Issue 214

The [connection report](https://github.com/Phjrab/cadence-mcp-bridge/issues/214)
concerns an earlier release. The tables distinguish candidate source and
synthetic test coverage from outstanding installation checks. See the
[setup guide](../../INSTALL.md#setup-checks-for-issue-214) and
[operator sequence](../../POST_01_OPERATOR_SETUP.md).

### Reported failures

| Report item | Candidate behavior | Evidence and limit |
|---|---|---|
| 1. Generic path errors | `environments.profile_path_reason` reports recognized root relationships in setup and environment validation. | `test_closed_profile_path_diagnostics` covers invalid roots and overlap. Unexpected errors stay generic. |
| 2. Permission repair before domain initialization | The guide establishes the shared lock before permission repair. The helper still requires an existing lock. | `test_fresh_guide_defers_repair_until_domain_lock`, `test_apply_requires_existing_domain_lock_before_mutation` and the installed guide check cover ordering. Existing domains retain their state. |
| 3a. Insufficient storage | Capacity limits remain enforced. The guide explains when to request more space. | `test_resource_description_cannot_weaken_minimum_guards` covers the minimums. Available space still requires a site check. |
| 3b. Unreadable history | The fresh setup helper distinguishes an unreadable scan from an existing managed directory. | `test_fresh_rejection_is_specific_and_closed` also covers unexpected errors. Preserve the scan and permissions. Use a matching helper and digest. |
| 4. Native identity mismatch at startup | `operator_setup._check_native_runner` checks provider and grant documents against the selected runner identity during settings validation and before export. | `test_native_runner_checked_locally_before_export_and_on_check` covers mismatches. A profile-only check lacks this binding. Confirm the combined selection case described above. |
| 5. Source and saved-state restrictions | `native_registration.prepared` checks both source locations before transport. Guidance covers compatible working copies, canonical includes, analysis selection and decimal variables. | `test_source_scope_is_checked_before_transport` and `test_baseline_mismatch_never_contacts_vm` cover early rejection. No existing design or saved state is rewritten. |

### Installation questions

| Question | Current answer | Verification boundary |
|---|---|---|
| 1. Which setup step comes first? | Establish a genuinely fresh domain before permission repair. Preserve an existing or interrupted domain. | The guide and order tests cover the sequence. Actual history and access still require inspection. |
| 2. Which runner digest applies? | At native activation the selected runner and grant must agree with the native runtime manifest. | Check the selected settings after binding. Matching local documents cannot attest a running service. |
| 3. Where may sources reside? | The starter documents the required managed root and disjoint protected roots. Both sources must be inside the workspace and outside those trees. | Path validation and source checks cover placement. Registration still checks the selected design and state. |
| 4. Why do the exported transport fields differ? | Current operator exports leave `CADENCE_MCP_REMOTE_ROOT` and `CADENCE_MCP_RUNNER_PATH` empty. The selected environment supplies transport. The starter and installation guide now agree. | **Verified with synthetic exports** for `codex`, `mcp-json` and `claude-desktop`. The exact retired pair is discarded in operator mode. Partial, altered and unrelated pairs are rejected. Legacy mode retains its own settings. |
| 5. What about older SSH installations? | The starter recommends owner review of compatibility while retaining host identity checks. | Guidance only. Negotiation on a particular installation remains unverified. |
| 6. Why is discovery stale after editing client settings? | Restart the MCP connection and relaunch the client if necessary. | Export tests verify context selection. Actual reload and same-operation recovery after restart require client testing. |

The transport regressions are in
[`test_operator_setup.py`](../../../tests/unit/test_operator_setup.py),
[`test_operator_locations.py`](../../../tests/unit/test_operator_locations.py)
and [`test_onboarding.py`](../../../tests/unit/test_onboarding.py).
They cover synthetic inputs and compatibility behavior. They do not qualify a
particular client or deployment.

A setup-required response before native binding is intentional. Tool discovery
does not establish execution readiness. Post-binding queries, additional
analyses, editing, cancellation, recovery and installation transitions remain
subject to the [candidate qualification checklist](QUALIFICATION.md).
