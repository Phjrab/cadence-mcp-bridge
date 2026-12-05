# Branch cleanup · 2026-12-05

Of the 55 branches in the starting inventory at `main@cc81cd3`, **51 were archived and deleted and four were retained**. Each deleted branch has a verified `archive/<branch>` tag at its final tip.

| Original branches | Count | Outcome |
|---|---:|---|
| Already merged at the starting main | 27 | Tagged and deleted |
| Every patch equivalent at the starting main | 7 | Tagged and deleted |
| Complete tree matched an earlier integrated squash | 10 | Tagged and deleted |
| WP-13 historical implementation | 1 | Tagged and deleted after checking the independently reconstructed capability in PR #21 |
| Closed installer documentation proposal | 1 | Tagged and deleted |
| Integrated through PRs #176 and #178 | 2 | Tagged and deleted after merge |
| Changes selected from C3 and the portfolio branch | 2 | Tagged and deleted after PR #179 merged |
| README refresh integrated through PR #177 | 1 | Tagged and deleted after merge |
| Retained | 4 | Default branch, experimental observer, Windows installer and historical WP-14 branch |

## Integrations and verification

- **Research integration, PR #176.** Head `c156cb2` merged at `a3d843f` after both supported CI jobs passed on Windows and Ubuntu. An additional macOS run of selected research-generation tests had 255 passes and 3 failures on CLI or stdio generation paths. The owner accepted the supported CI matrix as the merge criterion.
- **Handoff documentation, PR #178.** Head `459cb21` merged at `8784e2c` after the Windows and Ubuntu checks passed.
- **Selected changes, PR #179.** Two layout tests now check separate hashes for staged analysis and layout, and CLI argument handling without starting a job. The release notes identify the published v1.0.0 release and preserve the original candidate status. An earlier Windows check caught missing wording about that historical status. The corrected head passed 36 local tests and both final CI jobs, then merged from `da5877b` at `47d390e`.
- **README refresh, PR #177.** The Ubuntu and Windows jobs passed on the final head `6cfcc95`. It merged at `a9cde6d`, and the `archive/docs/readme-refresh` tag points to the final head. [PR #177](https://github.com/Phjrab/cadence-mcp-bridge/pull/177) · [CI results](https://github.com/Phjrab/cadence-mcp-bridge/actions/runs/47534866112)

## Original branches

Classification is relative to the starting main. MERGED marks a reachable tip. EQUIV means `git cherry` returned at least one patch and every patch was equivalent. OPEN includes branches that were integrated or archived later. BASE identifies the default branch. The action and verified tag columns record the final outcome.

| Original branch | Initial classification | Final action | Verified backup tag | Related PR | Basis |
|---|---|---|---|---:|---|
| `chore/agent-plan-export-boundary-01` | OPEN | Deleted | `archive/chore/agent-plan-export-boundary-01` | #124 | Complete tree matches the integrated squash commit. |
| `codex/hackathon-portfolio-docs-20260924` | OPEN | Salvaged, deleted | `archive/codex/hackathon-portfolio-docs-20260924` | #179 | The v1.0.0 release publication correction was integrated. |
| `docs/handoff-claude-and-layout` | OPEN | Merged, deleted | `archive/docs/handoff-claude-and-layout` | #178 | Final head `459cb21` merged at `8784e2c`. |
| `docs/m2-physical-readiness-01` | MERGED | Deleted | `archive/docs/m2-physical-readiness-01` | #161 | Tip reachable from main. |
| `docs/readme-refresh` | OPEN | Merged, deleted | `archive/docs/readme-refresh` | #177 | Final head `6cfcc95` merged at `a9cde6d`. |
| `docs/windows-install-readme` | OPEN | Archived, deleted | `archive/docs/windows-install-readme` | #165 | The closed installer documentation proposal predates the #166 installer decision. |
| `feat/amp-auto120-integration` | MERGED | Deleted | `archive/feat/amp-auto120-integration` | #172 | Tip reachable from main. |
| `feat/analog-meas-01` | OPEN | Deleted | `archive/feat/analog-meas-01` | #118 | Complete tree matches the integrated squash commit. |
| `feat/analog-offset-01` | EQUIV | Deleted | `archive/feat/analog-offset-01` | — | One equivalent patch. |
| `feat/analog-power-extraction` | OPEN | Deleted | `archive/feat/analog-power-extraction` | #125 | Complete tree matches the integrated squash commit. |
| `feat/candidate-binding-observer` | OPEN | Retained | — | #164 | Experimental observer and initialization draft; qualification remains open. |
| `feat/client-lifecycle-qual-01` | MERGED | Deleted | `archive/feat/client-lifecycle-qual-01` | #141 | Tip reachable from main. |
| `feat/client-real-qual-01` | OPEN | Deleted | `archive/feat/client-real-qual-01` | #121 | Complete tree matches the integrated squash commit. |
| `feat/client-real-qual-codex-reads` | OPEN | Deleted | `archive/feat/client-real-qual-codex-reads` | #122 | Complete tree matches the integrated squash commit. |
| `feat/explicit-candidate-batches` | MERGED | Deleted | `archive/feat/explicit-candidate-batches` | #163 | Tip reachable from main. |
| `feat/generic-sweep-integration-01` | OPEN | Deleted | `archive/feat/generic-sweep-integration-01` | #115 | Complete tree matches the integrated squash commit. |
| `feat/grel-02-operator-runner-coexistence` | MERGED | Deleted | `archive/feat/grel-02-operator-runner-coexistence` | #149 | Tip reachable from main. |
| `feat/grel-02-standard-vm-trust-repair` | MERGED | Deleted | `archive/feat/grel-02-standard-vm-trust-repair` | #148 | Tip reachable from main. |
| `feat/grel-03-fresh-domain-policy` | MERGED | Deleted | `archive/feat/grel-03-fresh-domain-policy` | #151 | Tip reachable from main. |
| `feat/grel-03-operator-domain-provisioning` | MERGED | Deleted | `archive/feat/grel-03-operator-domain-provisioning` | #150 | Tip reachable from main. |
| `feat/layout-l02-integration` | MERGED | Deleted | `archive/feat/layout-l02-integration` | #168 | Tip reachable from main. |
| `feat/layout-mvp-c0-integration` | MERGED | Deleted | `archive/feat/layout-mvp-c0-integration` | #167 | Tip reachable from main. |
| `feat/layout-mvp-c1-native` | EQUIV | Deleted | `archive/feat/layout-mvp-c1-native` | — | All 25 patches equivalent. |
| `feat/layout-mvp-c2-engine` | EQUIV | Deleted | `archive/feat/layout-mvp-c2-engine` | — | All 12 patches equivalent. |
| `feat/layout-mvp-c3-adapters` | OPEN | Salvaged, deleted | `archive/feat/layout-mvp-c3-adapters` | #179 | Two missing layout regression tests were integrated. |
| `feat/layout-mvp-c4-qa` | EQUIV | Deleted | `archive/feat/layout-mvp-c4-qa` | — | All 9 patches equivalent. |
| `feat/m2-foundation-01` | MERGED | Deleted | `archive/feat/m2-foundation-01` | #159 | Tip reachable from main. |
| `feat/m2-owned-inverter-01` | MERGED | Deleted | `archive/feat/m2-owned-inverter-01` | #160 | Tip reachable from main. |
| `feat/post-02-feature-guidance` | MERGED | Deleted | `archive/feat/post-02-feature-guidance` | #154 | Tip reachable from main. |
| `feat/post-03-result-reports` | MERGED | Deleted | `archive/feat/post-03-result-reports` | #155 | Tip reachable from main. |
| `feat/post-04-extraction-recovery` | MERGED | Deleted | `archive/feat/post-04-extraction-recovery` | #157 | Tip reachable from main. |
| `feat/post-05-selection-safety` | MERGED | Deleted | `archive/feat/post-05-selection-safety` | #156 | Tip reachable from main. |
| `feat/post-07-generic-analog` | MERGED | Deleted | `archive/feat/post-07-generic-analog` | #158 | Tip reachable from main. |
| `feat/prelayout-parameter-c0-integration` | MERGED | Deleted | `archive/feat/prelayout-parameter-c0-integration` | #169 | Tip reachable from main. |
| `feat/release-readiness-02` | OPEN | Deleted | `archive/feat/release-readiness-02` | #120 | Complete tree matches the integrated squash commit. |
| `feat/research-ready-1124-c0` | OPEN | Merged, deleted | `archive/feat/research-ready-1124-c0` | #176 | Research head `c156cb2` merged at `a3d843f`. |
| `feat/runtime-contract-status` | OPEN | Deleted | `archive/feat/runtime-contract-status` | #123 | Complete tree matches the integrated squash commit. |
| `feat/spec-contract-01` | OPEN | Deleted | `archive/feat/spec-contract-01` | #119 | Complete tree matches the integrated squash commit. |
| `feat/storage-management-plan-01` | EQUIV | Deleted | `archive/feat/storage-management-plan-01` | — | One equivalent patch. |
| `feat/storage-mgmt-01` | OPEN | Deleted | `archive/feat/storage-mgmt-01` | #117 | Complete tree matches the integrated squash commit. |
| `feat/user-mcp-fixed-pm0-integration` | MERGED | Deleted | `archive/feat/user-mcp-fixed-pm0-integration` | #175 | Tip reachable from main. |
| `feat/user-mcp-research-qualification` | MERGED | Deleted | `archive/feat/user-mcp-research-qualification` | #173 | Tip reachable from main. |
| `feat/v21-release-candidate` | MERGED | Deleted | `archive/feat/v21-release-candidate` | #162 | Tip reachable from main. |
| `feat/windows-easy-setup` | OPEN | Retained | — | #166 | Owner retained the installer PR for separate Windows validation at its existing package version. |
| `fix/amp-guest-python26` | MERGED | Deleted | `archive/fix/amp-guest-python26` | #174 | Tip reachable from main. |
| `fix/grel-02-revocation-durability` | MERGED | Deleted | `archive/fix/grel-02-revocation-durability` | — | Tip reachable from main. |
| `fix/grel-03-domain-parent-integration` | MERGED | Deleted | `archive/fix/grel-03-domain-parent-integration` | — | Tip reachable from main. |
| `main` | BASE | Retained | — | — | Default branch. |
| `phase/remove-elapsed-ceiling` | MERGED | Deleted | `archive/phase/remove-elapsed-ceiling` | #82 | Tip reachable from main. |
| `phase/wp14-capability` | MERGED | Deleted | `archive/phase/wp14-capability` | #59 | Tip reachable from main. |
| `phase/wp14-role-recovery` | MERGED | Deleted | `archive/phase/wp14-role-recovery` | #60 | Tip reachable from main. |
| `wp/WP-13-ade-readonly-introspection` | OPEN | Deleted | `archive/wp/WP-13-ade-readonly-introspection` | #21 | PR #21 independently reconstructed and tested the read-only capability. |
| `wp/WP-14-bias-headroom-prep` | OPEN | Retained | — | — | Owner retained the original branch under its existing publication boundary. |
| `wp/WP-14-native-ac-tran` | EQUIV | Deleted | `archive/wp/WP-14-native-ac-tran` | — | One equivalent patch. |
| `wp/WP-14-native-candidate` | EQUIV | Deleted | `archive/wp/WP-14-native-candidate` | — | One equivalent patch. |

## Branches created during cleanup

PRs #179 and #180 used temporary branches created after the 55-branch inventory. Both branches were deleted after their archive tags were verified at their final PR heads.

| Temporary branch | Final head | Verified backup tag | Merged PR |
|---|---|---|---|
| `chore/evidence-salvage-20261205` | `da5877b` | `archive/chore/evidence-salvage-20261205` | [#179](https://github.com/Phjrab/cadence-mcp-bridge/pull/179) |
| `chore/branch-consolidation-20261205` | `46dd083` | `archive/chore/branch-consolidation-20261205` | [#180](https://github.com/Phjrab/cadence-mcp-bridge/pull/180) |

After the source branch for PR #177 was deleted, the four remaining remote branches were `main`, `feat/candidate-binding-observer`, `feat/windows-easy-setup` and `wp/WP-14-bias-headroom-prep`.
