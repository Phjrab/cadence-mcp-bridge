# Branch cleanup · 2026-12-05

The starting inventory contained 55 branches, including `main` at `cc81cd3c`. Of those, 45 branches were deleted after their backup tags were verified at their original tips. Ten original branches remain. The new `chore/evidence-salvage-20261205` branch for [PR #179](https://github.com/Phjrab/cadence-mcp-bridge/pull/179) brought the remote count to **11** before creating the reporting branch for this document.

## Decisions still open

- PR #176 at `c156cb2` passed both configured GitHub Actions jobs on Windows and Ubuntu. An additional macOS run of the selected research-generation tests finished with 255 passing and 3 failing. Those three cases exercise CLI or stdio generation paths on a host outside the configured CI matrix. The PR remains a draft. PRs #177 and #178 depend on the integration decision.
- PR #164 retains the candidate observer and initialization work. PR #166 retains the Windows installer. Each needs a scope or release-target decision before conflict resolution and validation.
- PR #179 carries the v1.0.0 publication correction and two missing layout tests. The tests check that staged analysis and layout hashes stay distinct and that documented CLI arguments can be parsed without starting a job. Both passed against the initial main and the #176 candidate. The two source branches remain until integration.
- The historical bias/headroom branch remains in place while the backup location is settled under the existing publication boundary.

## Original branches

MERGED means the tip was an ancestor of the starting main. EQUIV means `git cherry` returned one or more patches and marked every patch equivalent. OPEN includes cases where individual patches differed but the complete branch tree matched an earlier squash commit. A dash in the backup column means this cleanup created no backup tag for that branch.

| Original branch | Classification | Action | Verified backup tag | Related PR | Basis |
|---|---|---|---|---:|---|
| `chore/agent-plan-export-boundary-01` | OPEN | Deleted | `archive/chore/agent-plan-export-boundary-01` | #124 | Complete tree matches the integrated squash commit. |
| `codex/hackathon-portfolio-docs-20260924` | OPEN | Salvage pending | — | #179 | The release-note publication correction is in #179. Keep the source until integration. |
| `docs/handoff-claude-and-layout` | OPEN | Hold | — | #178 | Reconcile the handoff after the research branch decision. |
| `docs/m2-physical-readiness-01` | MERGED | Deleted | `archive/docs/m2-physical-readiness-01` | #161 | Tip reachable from main. |
| `docs/readme-refresh` | OPEN | Hold | — | #177 | Update the README against the final integrated main. |
| `docs/windows-install-readme` | OPEN | Hold | — | #165 | Closed #165. Keep the documentation handoff while the installer and README are reconciled. |
| `feat/amp-auto120-integration` | MERGED | Deleted | `archive/feat/amp-auto120-integration` | #172 | Tip reachable from main. |
| `feat/analog-meas-01` | OPEN | Deleted | `archive/feat/analog-meas-01` | #118 | Complete tree matches the integrated squash commit. |
| `feat/analog-offset-01` | EQUIV | Deleted | `archive/feat/analog-offset-01` | — | One equivalent patch. |
| `feat/analog-power-extraction` | OPEN | Deleted | `archive/feat/analog-power-extraction` | #125 | Complete tree matches the integrated squash commit. |
| `feat/candidate-binding-observer` | OPEN | Hold | — | #164 | Draft observer and initialization implementation. Resolve intended operator scope and merge conflicts in its existing PR. |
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
| `feat/layout-mvp-c3-adapters` | OPEN | Salvage pending | — | #179 | Two layout regression tests are in #179. Keep the source until integration. |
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
| `feat/research-ready-1124-c0` | OPEN | Hold | — | #176 | Draft research integration. See validation below. |
| `feat/runtime-contract-status` | OPEN | Deleted | `archive/feat/runtime-contract-status` | #123 | Complete tree matches the integrated squash commit. |
| `feat/spec-contract-01` | OPEN | Deleted | `archive/feat/spec-contract-01` | #119 | Complete tree matches the integrated squash commit. |
| `feat/storage-management-plan-01` | EQUIV | Deleted | `archive/feat/storage-management-plan-01` | — | One equivalent patch. |
| `feat/storage-mgmt-01` | OPEN | Deleted | `archive/feat/storage-mgmt-01` | #117 | Complete tree matches the integrated squash commit. |
| `feat/user-mcp-fixed-pm0-integration` | MERGED | Deleted | `archive/feat/user-mcp-fixed-pm0-integration` | #175 | Tip reachable from main. |
| `feat/user-mcp-research-qualification` | MERGED | Deleted | `archive/feat/user-mcp-research-qualification` | #173 | Tip reachable from main. |
| `feat/v21-release-candidate` | MERGED | Deleted | `archive/feat/v21-release-candidate` | #162 | Tip reachable from main. |
| `feat/windows-easy-setup` | OPEN | Hold | — | #166 | Keep the installer implementation in its existing PR pending a choice of release target and Windows validation. |
| `fix/amp-guest-python26` | MERGED | Deleted | `archive/fix/amp-guest-python26` | #174 | Tip reachable from main. |
| `fix/grel-02-revocation-durability` | MERGED | Deleted | `archive/fix/grel-02-revocation-durability` | — | Tip reachable from main. |
| `fix/grel-03-domain-parent-integration` | MERGED | Deleted | `archive/fix/grel-03-domain-parent-integration` | — | Tip reachable from main. |
| `main` | BASE | Keep | — | — | Default branch. |
| `phase/remove-elapsed-ceiling` | MERGED | Deleted | `archive/phase/remove-elapsed-ceiling` | #82 | Tip reachable from main. |
| `phase/wp14-capability` | MERGED | Deleted | `archive/phase/wp14-capability` | #59 | Tip reachable from main. |
| `phase/wp14-role-recovery` | MERGED | Deleted | `archive/phase/wp14-role-recovery` | #60 | Tip reachable from main. |
| `wp/WP-13-ade-readonly-introspection` | OPEN | Deleted | `archive/wp/WP-13-ade-readonly-introspection` | #21 | PR #21 independently reconstructed and tested the read-only capability. |
| `wp/WP-14-bias-headroom-prep` | OPEN | Hold | — | — | Historical material falls outside the current public report. Backup disposition remains open. |
| `wp/WP-14-native-ac-tran` | EQUIV | Deleted | `archive/wp/WP-14-native-ac-tran` | — | One equivalent patch. |
| `wp/WP-14-native-candidate` | EQUIV | Deleted | `archive/wp/WP-14-native-candidate` | — | One equivalent patch. |

The first deletion batch covered 27 MERGED and 7 EQUIV branches. The second covered 10 historical branches with exact squash-tree matches and the independently reconstructed WP-13 branch.
