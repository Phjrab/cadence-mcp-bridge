# 2.2.0 candidate qualification

**Scope as of 2026-12-15.** The checks below ran on a Windows host with
CPython 3.12.10 and uv 0.12.6. They use the published 2.1.0 assets and
isolated candidate builds from the reviewed source. This record describes
the preparation checks. The final commit, artifacts, hosted runs and
release decision belong in `GENERIC_RELEASE_GATE-2.2.0.json`. Compare its
digest with the approved manifest before relying on it.

## Verified on the host

| Check | Result and evidence |
| --- | --- |
| Published baseline | Verified the eight v2.1.0 payloads against its SHA-256 manifest and the published asset digests. Used that wheel and its hash-locked runtime for the transition. |
| Readiness | `uv run python scripts/verify-release-readiness.py` passed. The project, runtime and lock all select 2.2.0. The audit covers the 22 legacy declarations, two shared models and the registry schema history. |
| MCP compatibility | Across the installed default catalogs all 85 existing declarations matched in full, with eight reviewed additions. With a synthetic provider enabled, all 96 existing declarations matched within 113. The conditional comparison inspected the declarations without dispatch. |
| CLI and settings | Inspected the installed parsers. The 27 prior top-level commands and all 127 existing command paths retain their argument definitions. New arguments on old paths are optional. The base configuration schema matches. Eight optional context fields were added. Both installed versions resolved the same two 2.1.0 synthetic contexts through upgrade, rollback and restore without changing the settings. Registry input limits expanded without adding required fields. |
| Storage | In-memory MCP calls on 15 synthetic policy variants reproduced the full values through the new tool. The original declaration and in-range output match 2.1.0. All 14 out-of-range variants return an explicit error with the new tool name on the original route. |
| Packaging and rights | The distribution audit matched 271 wheel members and 272 source-archive members against the curated allowlist, including source bytes, the Apache license and notices. No unexpected members or imported planning files were present. |
| Installation | The isolated wheel passed version, dependency, local diagnostic and starter checks. `scripts/verify-package.ps1` exercised installed stdio with three client configuration formats, two synthetic contexts, setup, planning, recovery, candidate and schematic fixtures. Reinstall and uninstall preserved the test state. |
| Version transition | `scripts/verify-version-transition.py` passed 2.1.0 → 2.2.0 → 2.1.0 → 2.2.0 in one disposable environment. Each stage used its own lock. The installed package files matched their wheel. Twelve state files survived, existing IDs replayed and duplicate claims were refused. The unconfigured server remained empty and required setup. |
| Source and dependencies | Ruff and mypy passed. The secret preflight, 18 security tests and strict dependency audit passed with the refreshed all-groups lock. The separate runtime inventory matched 39 applicable Windows packages and checked the hashes of 60 license and notice files. One requirement was inapplicable on this platform. |

The declaration comparison covers names, descriptions, annotations and
input and output schemas. The CLI comparison checks parser definitions.
Neither proves every possible execution path. The optional native tools
still depend on a separately verified operator configuration.

## Unverified or outside this candidate

| Area | Limit |
| --- | --- |
| VM and native execution | No new connection, activation, design edit, simulation, extraction, cleanup or rollback was performed on a real VM. Registration, a healthy local installation and successful handshakes convey no execution authority. |
| Applications | Actual Codex and Claude desktop connections, loaded identity, restart, graceful shutdown and end-to-end job handling remain unverified for 2.2.0. The protocol checks used SDK processes and synthetic configurations. |
| Research and physical operations | Host tests cover supported requests and retained evidence. They do not establish arbitrary device support, physical correctness, signoff, performance or general optimization quality. No private result is a release fixture. |
| Environment coverage | Other interpreter versions, hosts, vendor environments and in-place native upgrades remain unverified. Hosted POSIX checks exercise selected synthetic paths. |
| Rights and publication | Apache-2.0 applies to original project code within its rights. Dependency metadata is an observation. Vendor software and clients keep their own terms. Imported planning, whole-history distribution and external adaptations remain `LEGAL_REVIEW_REQUIRED`. |

## Final candidate gates

Require the full host suite and both jobs of `public-verification.yml` on
the reviewed PR. Check the resulting main commit and repeat the artifact,
install and transition checks on its exact inputs. Record skips, run links,
dependency scope and SHA-256 digests in the local evidence set.
Do not carry over a previous tag's app or VM evidence to this candidate.

The next decision is approval of the exact GitHub release candidate. No tag,
Release, upload, installer publication, PyPI, MCPB or marketplace action
follows automatically.
