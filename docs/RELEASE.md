# Packaging and Release

## 2.3.0 release bundle

See the [2.3.0 release](https://github.com/Phjrab/cadence-mcp-bridge/releases/tag/v2.3.0)
for assets and checksums. Read the [change summary](releases/2.3.0/RELEASE_NOTES.md),
[installation and rollback](releases/2.3.0/INSTALL.md) and
[qualification record](releases/2.3.0/QUALIFICATION.md). Keep the
published 2.2.0 artifacts and their original records intact.

Verify the exact wheel, source archive, dependency lock, inventory, three
release documents and release receipt against the reviewed manifest. Record
the approved manifest digest independently. Keep candidate checks separate
from historical results and require explicit approval before publication.

## Historical 2.2.0 candidate preparation, 2026-12-15

The latest published release remains v2.1.0. The 2.2.0 candidate starts at
`63ab5b682becfb9d56a453070c2729e2ac10e5fc`. Use the
[release notes](releases/2.2.0/RELEASE_NOTES.md),
[qualification record](releases/2.2.0/QUALIFICATION.md) and
[installation and rollback guide](releases/2.2.0/INSTALL.md) for this candidate.
The dated sections below describe their original checkpoints.

1. Match project, runtime and lock versions. Run the readiness audit, full
   synthetic suite, dependency and distribution checks and isolated package
   verification. The default catalog now has 93 declarations and preserves
   all 85 from v2.1.0. Extended storage limits use a separate read-only tool.
2. Verify the published wheel and runtime lock before running
   `scripts/verify-version-transition.py`. Check 2.1.0 → 2.2.0 → 2.1.0 → 2.2.0
   with disposable state. The package reinstall check alone covers one version.
3. After public verification and PR merge, bind the exact merge commit,
   checks, installed evidence, dependency inventory and eight payload hashes
   to the candidate receipt and `SHA256SUMS-2.2.0`. Record the manifest hash
   separately. Keep the files local for approval.

The candidate covers curated Apache-2.0 source. Imported materials, whole
history and external adaptations remain `LEGAL_REVIEW_REQUIRED`. No VM,
application, native activation, tag, Release, upload or registry publication
is authorized by these checks. Keep all earlier tags and assets intact.

## Current 2.1.0 candidate preparation, 2026-10-17

The published2.0.0 tag/files remain immutable. Current source/runtime/lock metadata
select additive2.1.0: existing v2 launch commands, configuration and public tool
declarations are retained. The candidate packages reviewed POST setup/guidance/
result-report features and explicitly experimental bounded operator APIs.
General W/L and mixed-candidate execution/comparison remain separate work.

Use [current notes](releases/2.1.0/RELEASE_NOTES.md),
[qualification](releases/2.1.0/QUALIFICATION.md) and
[upgrade/rollback instructions](releases/2.1.0/INSTALL.md). The exact candidate,
CI/review, artifacts/hashes, locked dependencies and isolated published2.0.0
to2.1.0 to2.0.0 to2.1.0 checks must be bound in its final release receipt.
The package verifier below performs same-version reinstall preservation only;
`scripts/verify-version-transition.py` supplies the separate version-transition
test. Neither grants native activation, VM execution or actual-app acceptance.

This instruction authorizes preparation. GitHub tag/Release/assets publication
still requires approval of the identical finished candidate. PyPI/MCPB/marketplace
and historical release changes are excluded. All dated sections below preserve
their original checkpoint; pending statements there do not replace current notes.

## Current 2.0.0 preparation, 2026-10-13

The current release targets the professor-provided standard CentOS/Cadence/PDK
VM in personal VMware, with each operator registering private settings and their
own circuits. Development package/runtime/lock metadata are 2.0.0. The major
version records the breaking bare-launch migration: existing reference users
select explicit `serve`; new operators configure `serve-operator`.

Installed executable source `5e642986b10a11aa5f38d462bc39127fb280fd91` completed
new comparator AC and actual Codex inverter DC with automatic extraction. Actual
Codex restart, result retrieval and identical-ID retry preserve the completed job
and add zero spend. The retained ledger is 112 attempts / 13,825,474,560 bytes.
Earlier two-circuit DC/AC/TRAN and bounded Sweep evidence retains its source scope.
See [current actual-app evidence](generic_release/ACTUAL_APP_RECOVERY_20261013.md)
and the [2.0.0 installation draft](generic_release/INSTALL_DRAFT_2_0_0.md).

Final normal integration, exact candidate artifacts, versioned installation
transitions and hosted source-archive checks remain pending. The final external
`GENERIC_RELEASE_GATE-2.0.0.json` will bind that exact commit, files and evidence.
Imported planning/history and affected external adaptations retain separate
LEGAL_REVIEW_REQUIRED status; artifact exclusion is not blanket rights clearance.
No tag, Release or upload is authorized until the user approves the identical
finished candidate. PyPI/MCPB and the POST-01–07 proposals are separate decisions.

The dated readiness and workflows below preserve the 2026-10-06 checkpoint.
Use the current 2.0.0 installation draft and eventual exact-candidate receipt for
the new operator release; the old tool counts and version are historical.

## Historical public readiness, 2026-10-06

The repository is public and v1.0.0 was published on 2026-08-31. Its tag peels
to `8a0d44fab90e2095cc39322baef60fc09d741cd6`. The GitHub release body and
versioned v1 notes retain stale candidate wording; the historical notes and
published release are preserved. Post-v1 main has 69 tools and the local
onboarding workflow, whereas the published tag has 22. Package/runtime/lock
metadata remain 1.0.0. See [current readiness](RELEASE_READINESS_V2.md) and
[proposed next release notes](RELEASE_NOTES_NEXT.md).

The owner selected Apache-2.0 for original bridge source in RELEASE-LICENSE-01.
See [licensing audit](LICENSING_AUDIT_V1.md), [LICENSE](../LICENSE),
[NOTICE](../NOTICE) and [third-party boundaries](../THIRD_PARTY_NOTICES.md).
Cadence/PDK/client/dependency terms remain separate. Imported planning rights
are LEGAL_REVIEW_REQUIRED and that material is excluded from package artifacts;
a blanket whole-repository Apache distribution is not approved. Exact candidate
and separately scoped publication remain outstanding. This preparation changes
no version, historical tag/body or GitHub release.

## Local contract/readiness audit

```powershell
uv run python scripts/verify-release-readiness.py
```

A technical PASS never grants publication or upgrades app/legal qualification.
Current main is not ready for a new significant GitHub release: real client gates
and imported whole-tree rights remain, alongside an exact candidate/version and
explicit publication scope. The original-code package is conditionally ready.
No broad execution or release authority follows from a clean installation.

## Reproducible package verification

Run from Windows PowerShell:

```powershell
.\scripts\verify-package.ps1
```

The verifier builds the project into a unique system-temporary directory, creates an isolated
Python 3.12 environment, installs the wheel, checks metadata/runtime/CLI versions,
then runs isolated installed-package onboarding and actual stdio for both client
formats. It verifies all 69 tools, preservation of 22 legacy names and configured
v7 fictional catalogs. Unqualified analysis/measurement admission is denied;
registered sweep planning stays NOT_RUN without admission and a missing target
evaluates as NOT_EVALUATED. Codex, common JSON and Claude configurations launch
the same installed package. The separate local readiness audit checks all 69 full
schemas, 22 legacy declarations, unchanged shared models and seven registry schemas.
No Cadence transport or simulation occurs. The verifier uninstalls the package, proves
the module is no longer importable, and removes only its validated temporary directory.

## Operator install

1. Install Python 3.12 and `uv` on Windows.
2. Clone the public repository and select a reviewed commit/tag. The v1.0.0 tag
   has only the historical v1 capabilities; current onboarding requires a reviewed
   post-v1 commit until a new release exists.
3. Run `uv sync --frozen --all-groups`.
4. Run `scripts/verify-security.ps1` and `scripts/verify-package.ps1`. Actual
   Cadence execution needs qualified registered operations, private delegation
   and resource reservation; installation is not simulation authority.
5. Follow [operator onboarding](ONBOARDING_CLI_V1.md) for private registration,
   joined verification and explicit client settings. The legacy installer remains
   the fixed-reference installation path.
6. Restart the selected MCP client and verify its exact reviewed tool allowlist.
   Follow the client matrix; SDK verification is distinct from actual app qualification.

## Upgrade

1. Preserve existing client configuration and remote audit/job data.
2. Fetch the public repository and review the actual target commit/tag and notes.
3. Run `uv sync --frozen --all-groups` and all verification gates before deployment.
4. Use only the applicable reviewed deployment contract if changed remote bytes
   require it. A profile or new package never grants deployment authority.
5. Verify effective settings and integrity, reuse preserved results where appropriate,
   review/update explicit client settings, then restart the selected MCP client.

## Uninstall

1. Close the selected MCP client.
2. Restore its reviewed configuration backup or remove only the bridge entry,
   preserving unrelated entries. The legacy Codex installer has its own backups.
3. Remove only the `cadence-mcp-bridge` Python environment or checkout selected by the operator.
4. Do not delete remote jobs, audit records, design libraries, PDK data, or Cadence installation
   files as part of uninstall.
5. Any future remote application-root removal requires a separate retention decision and explicit
   operator approval.

## Historical v1.0.0 release-candidate checklist

- [x] WP-00 through WP-10 are integrated and their acceptance evidence passes.
- [x] The controlled-write target and sole mutation were explicitly approved.
- [x] V4 dry-run/apply equivalence and backup rollback passed on the approved copy.
- [x] Source, PDK, shared libraries, ADE state, and preserved V1/V2/V3 evidence remained unchanged.
- [x] Ruff, strict mypy, default tests, the security gate, all real integrations, and the package
      verifier pass on the release-preparation branch.
- [x] `pyproject.toml`, package `__version__`, `uv.lock`, and installed CLI report `1.0.0`.
- [x] Final release notes contain no proprietary data, raw design content, credentials, or secrets.
- [x] The `wp/WP-11-v1-release` branch was reviewed and integrated through explicitly approved
      PR #13 as merge commit `8a0d44fab90e2095cc39322baef60fc09d741cd6`.
- [x] Annotated tag `v1.0.0` was created from that exact reviewed main commit and pushed to the
      private repository under separate authorization.
- [x] The stable GitHub release was published from that exact tag in the private repository under
      separate authorization.

Version `v1.0.0` is published. The annotated tag peels to
`8a0d44fab90e2095cc39322baef60fc09d741cd6`, and the private-repository release is available at
`https://github.com/Phjrab/cadence-mcp-bridge/releases/tag/v1.0.0`.
