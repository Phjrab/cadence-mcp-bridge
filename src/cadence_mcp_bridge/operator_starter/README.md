# Standard VM operator setup

Support is the professor-provided CentOS/Cadence/PDK VM, or an equivalent
reproduced installation, running in a personal VMware. Current VM observations
are Virtuoso IC6.1.5.500.15 and Spectre 12.1.0.347.isr3. OCEAN has no separately
observed version. Recheck executable paths, hashes and versions on your VM;
these observations are a reference, not hardcoded executable identities.
Other Cadence/PDK/OS/physical-PC combinations are unqualified.

This starter is included in the wheel and sdist. It contains fictional,
non-executing examples (zero resource authority). It contains no private journal,
SSH key, circuit, PDK model, results or license. Replace example settings with
observed operator data. Never copy another operator's authority or identifiers.
Current native routes require explicit configuration, a trusted installed bundle
and OS-operator confirmation. Import, doctor and server startup do not provision.
Each operator must qualify their installed environment and an actual client job;
configuration validation alone does not establish successful Cadence execution.

## Guided local setup

This development package adds `operator-setup`; the published 2.0.0 wheel does
not include that command. It wraps the existing local validators and exports.
It never contacts the VM, starts a subprocess, initializes accounting, creates
journals or runs a simulation. Local setup does not grant execution authority.

1. Run `python -m cadence_mcp_bridge operator-setup guide --mode fresh` for a
   genuinely new resource domain, or `--mode existing` to preserve a retained
   installation. The guide does not inspect whether the VM is empty; the existing
   domain tools verify that condition later. A new host or journal does not reset
   remote consumption.
2. Replace the fictional templates with observed operator data and check them:

   ```text
   python -m cadence_mcp_bridge operator-setup check --profile ENV --design-registry DESIGNS --pdk-registry PDKS
   ```

3. Select existing private host directories for resource state and journal
   parents. For an initial context without native bindings, use the verified
   `runner bundle` output's `runner_sha256` and the actual authority and ledger
   references. Export a new runtime file:

   ```text
   python -m cadence_mcp_bridge operator-setup export-runtime --profile ENV --design-registry DESIGNS --pdk-registry PDKS --resource-state-root STATE_DIRECTORY --context CONTEXT_ID --runner-sha256 RUNNER_SHA256 --authority-ref AUTHORITY_REF --ledger-ref LEDGER_REF --journal ANALYSIS_JOURNAL --sweep-journal SWEEP_JOURNAL --output NEW_RUNTIME
   ```

   Exact contract hashes are computed from the supplied files. No directory,
   journal, lock or approval is created. Keep the actual existing journals when
   retaining an installation. Native provider/grant bindings are optional here,
   but when supplied require all four explicit arguments:
   `--native-provider-binding`, `--native-provider-sha256`, `--operator-grant`
   and `--operator-grant-sha256`. Optional specification bindings require both
   `--native-specifications` and `--native-specifications-sha256`. Use reviewed
   existing files and hashes. For a native context, use the `manifest_sha256`
   from `native-runtime bundle` for `--runner-sha256`, the provider's
   `runtime_manifest_sha256` and the grant's `runner_sha256`. The provider and
   grant file digests still hash their respective files. Preserve earlier grants.
   Have the operator confirm any replacement against remaining authority.
   Local checks compare documents without authenticating a live installation.
4. Run `operator-setup check --settings NEW_RUNTIME --context CONTEXT_ID`.
   Do not mix this input form with the three individual contract arguments.
5. Follow the explicit trust, domain, registration, native activation/preflight
   and authority procedures below. After intended provider/grant binding changes,
   export another new runtime file and check that selection again.
6. Derive the client fragment from the final selected context:

   ```text
   python -m cadence_mcp_bridge operator-setup export-client --settings RUNTIME --context CONTEXT_ID --format codex --output NEW_CLIENT_FRAGMENT
   ```

   `mcp-json` and `claude-desktop` export formats are also available. A format
   does not qualify that actual app. Review/install the fragment, restart the MCP
   connection and relaunch the client if the tool list stays stale. Leave
   `CADENCE_MCP_REMOTE_ROOT` as exported. In this version it pins a legacy
   compatibility default. Operator transport uses the selected environment's
   `managed_root`. Then run one approved job and query its result with the existing
   tools. Reuse its UUID and plan after response loss/restart and confirm no extra
   execution or reservation.

`ENV`, `DESIGNS`, `PDKS`, `RUNTIME` and output names above represent your own
private files. Exports validate first and never overwrite. If interrupted, retain
the existing partial output and choose a new filename after resolving the cause.
For stale hashes, verify intended edits and export new settings. For missing
parents or path collisions, select the correct private directories and distinct
paths without deleting state. For contract mismatch, use that stage's schema
and validation command. Never make fictional/unqualified settings executable by
inserting another operator's identity, hash, approval or budget.

## Install and local configuration

Use Python 3.12 on the Windows host in a dedicated virtual environment. Python
3.13 is accepted by the package but has no actual environment qualification here.
Do not change the guest system Python. Install the verified wheel and its locked
runtime dependencies from the release archive. Verify the archive SHA-256 list
before installing. Do not install this bridge or run EDA as root.

Use `python -m cadence_mcp_bridge operator-starter --output NEW_EMPTY_DIRECTORY`
to export this guide and three fictional templates. The command is local-only,
exclusive and never overwrites an installation. Run `doctor` for host prerequisites.
Host CLI commands provide `--help`; schema commands print complete closed JSON
schemas. Exported guest helpers use the fixed protocols stated below. Model inputs
cannot supply shell, SKILL or OCEAN text.

Register your own SSH alias, known host key, ordinary guest account and private
workspace. Keep host-key checking on and credentials in your SSH agent/config.
If an older SSH server cannot negotiate a compatible signature, ask the VM owner
to review supported keys and algorithms for that alias. Preserve host identity
verification and avoid global downgrades.
In environment.json set `managed_root` to exactly `<workspace_root>/.cadence_mcp`.
Neither it nor any `protected_roots` entry may contain or equal the other.
Set both `job_root` and `result_root` to `<managed_root>/native-mcp-v1-jobs`.
This fixed derived directory is shared by the coordinator, confirmation and storage
inventory; other job/result locations are rejected during new-domain setup.
The fictional starter uses example `jobs` paths; replace them with this required
derived location before native setup. Its zero limits and unqualified/read-only
design descriptions remain non-executable until deliberately registered under
your observed contracts and actual approved scope.
Protected roots cover executable installations and PDK/model dependencies. Set
observed executable digests and versions. The validation VM's 16GiB ceiling is
not a default for new operators. Zero example limits must be replaced by the
VM operator's explicitly authorized scope. Disk floors remain required.

`environment schema`, `design schema --schema-version 4`, `pdk schema` and
`runtime schema` describe the contracts. Use schema8 when registering native
Sweep and specification contracts. Set source library/cell/view and saved ADE L
state in the design registry. Choose `owned_copy_only` for execution. Record
all variables, units, bounds, step/fixed policies and explicit range review;
register allowed analyses and measurement contracts. PDK registration describes
the existing licensed adapter/corners; it does not install or modify the PDK.
Qualified reference adapters cannot be rebound to another circuit. Unqualified
metadata alone is not evidence of native compatibility or permission to execute.

Profiles and contracts are bound by SHA-256. File bindings use exact file bytes;
profile/variable/analysis/measurement bindings use canonical JSON (sorted keys,
compact separators, UTF-8, the model's validated JSON representation). Editing a
contract requires updating its dependent binding hashes; never substitute zero
hashes as approval. `design validate`, `pdk validate` and
`verify --profile ENV --design-registry DESIGNS --pdk-registry PDKS` catch local
binding mismatch. `verify --remote-preflight` adds a read-only VM qualification.

Create runtime settings from `runtime schema`, with absolute host paths to your
three registries and their exact hashes, a distinct context ID, your explicit
authority reference, logical `shared-ledger`, and private analysis/sweep journals.
Bind the installed runner hash. `runtime verify --settings RUNTIME --context ID`
checks selection. Remote identity is the same managed resource domain regardless
of the host journal; changing a local journal cannot reset remote accounting.

## Trust, installation and resource domain

Start with read-only `runner trust` and review available space on the workspace
filesystem. Both configured floors apply, at least 2 GiB and 10% free. Ask the
VM owner to provision capacity if needed. Preserve all previous results.

* **Fresh installation only.** Select an existing workspace under the ordinary
  account's home. Leave `managed_root` absent. Use `domain export-setup-helper-bundle`,
  `domain stage-setup-helper` and `domain plan-fresh` with the matching helper hash.
  Planning checks for prior history under the home directory. If a mount includes
  an unreadable directory such as `lost+found`, stop and ask the VM owner to
  review the mount layout. Keep recovery directory ownership and modes intact.
  Never exclude an unreadable directory to bypass this check. Only after a clean
  plan and explicit approval, run `domain apply-fresh`. Keep the identity-manifest
  hash and the resulting `<managed_root>/run.lock`.
* **Existing or interrupted installation.** Preserve the actual lock, ledger,
  identity, policy versions, reservations and journals. Review prior receipts.
  For an existing installation, review `domain plan-existing` and the applicable
  `domain register-existing` or `domain apply-existing` procedure.
  Never delete an existing root or initialize a new budget to recover.

The repair helper opens the existing domain lock before changing permissions.
If it is absent, stop and review domain setup. Never create a substitute lock.
Treat any earlier `system_error` as potentially partial and preserve its evidence.

`runner repair-plan --profile ENV --output NEW_PLAN` enumerates exact code
paths, symlinks, metadata, contents and proposed shared-write-bit removals.
`runner export-repair-helper --output NEW_HELPER` exports the fixed helper.
Your VM owner must approve that exact bounded plan and preserve rollback information.
Create a private JSON application request with exactly three fields: `plan` is the
full `plan` object from the repair receipt, `expected_plan_sha256` is that receipt's
`plan_sha256`, and `operator_authority` is a 1–512 character reference to the actual
VM owner's approval. Generated plan/request text does not create that authority.
Transfer the exported helper and private request through your trusted operator
workflow, checking the helper against its exported SHA-256. This guest example
names the exported helper `repair.py` and the request `apply-request.private.json`:

```sh
/usr/bin/python -E -s -B repair.py apply < apply-request.private.json
```

Use ordinary ownership privileges if sufficient, otherwise existing legitimate
administrator authentication for this fixed helper. Preserve private JSONL output,
stderr and its durable receipt. Repeat the same request after an interruption only
when its recorded partial state is understood. Authorized rollback uses the same
request and authenticated receipt:

```sh
/usr/bin/python -E -s -B repair.py rollback < apply-request.private.json
```

Keep the isolated Python flags. Recheck with ordinary-user read-only `runner trust`
and `runner repair-plan`, then the applicable environment/native preflight.
No recursive broad chmod/chown, license changes or security disabling is needed.
Do not blindly trust unexplained content changes. Recheck under the normal user.
Writable caches, logs and results must remain separate from executable code.

`runner bundle`, `runner export-installer`, fixed `runner preflight`,
`runner install` and `runner verify` prepare/install the coexisting operator
runner. Each accepts only package-bound assets and expected hashes. Old runtime
versions, legacy launcher and pointers are retained. Stage/update is never an
import side effect. Follow command output and help for exact plan/installer paths.

## Enroll your circuit and automatic reader

Save an ADE L state for each intended analysis. Export its baseline Spectre input
from an operator-owned working copy and keep the file privately on the host.
Do not modify the original OA/ADE or PDK to create a baseline. The current parser
supports saved DC operating point, typed AC start/stop/points-per-decade and typed
TRAN stop/max-step. Hidden extra analyses, expressions in explicit parameters,
unregistered includes and unsupported static statements fail closed. A baseline
netlist is input evidence; it is not a successful simulation.

Keep `source_cell` and `source_state` inside `workspace_root`, outside
`managed_root` and every protected root. Use canonical absolute model include
paths without `..` components and match the registered sections. For DC operating
point registration, save a separate state with sweeps disabled. Express registered
variables as decimal numbers in the declared units without SI suffixes. Re-export
the baseline from that working copy and check it against the intended analysis.

`native-registration schema` defines the observation request: an explicit
OperationRequest with all registered values/units and result reservation, source
cell/state, named library paths, selected model paths/sections, analysis inputs
and the absolute local baseline_netlist path. The baseline's proprietary contents
stay local. The fixed read-only SSH collector observes source/state/library tree
hashes and the complete trusted model closure; it does not netlist, reserve or run.
Source lock/recovery files cause rejection and must never be removed to pass it.

Run once per design/analysis:

```
python -m cadence_mcp_bridge native-registration observe --settings RUNTIME --context ID --request REQUEST --output NEW_PRIVATE_RECORD
```

Prepare reader definitions using `native-registration reader-schema`: logical
node selectors, positive-terminal source current `/SOURCE/PLUS`, supply/bias/
stimulus roles, explicit power scope, AC transfer input/output references and
frequencies, and maximum bounded samples. Select actual intended circuit signals;
the bridge cannot infer scientific output meanings. Native standard-VM rendering
maps these logical selectors to the verified PSF naming, without circuit helpers.

Assemble one or more routes, repeating the three aligned arguments per route:

```
python -m cadence_mcp_bridge native-registration assemble --settings RUNTIME --context ID --request REQUEST --record RECORD --reader-definition READER --identity-manifest-sha256 DOMAIN_SHA --output NEW_REGISTRATION
```

The assembler checks baseline, profile, model, source and measurement bindings,
automatically fills canonical ADE/reader hashes, and validates the common native
projection. It neither manufactures approval nor contacts the VM. Outputs are
exclusive private records. No circuit-specific Python helper or developer journal
is required. Re-observe and use a new output filename after source/baseline drift;
do not overwrite historical evidence.

## Confirm, activate, run and recover

`native-runtime bundle --settings RUNTIME --context ID --registration REGISTRATION
--output NEW_BUNDLE` prepares an immutable local bundle and reports its manifest
hash. Use this native `manifest_sha256` for the new context's `--runner-sha256`
and for the grant's `runner_sha256` before confirmation. Retain the previous
settings and check the new context with `operator-setup check`.
`native-runtime stage --bundle BUNDLE --expected-manifest-sha256 SHA
--operator-authority EXPLICIT_OWNER_RECORD` installs the fixed assets as the
ordinary user. `operator-authority export-helper`, `stage`, `confirm` bind your
explicit grant to the same domain/runner/registry/policy. Plan files are not user
approval; that authority must come from the VM operator's actual decision.

For new narrowly scoped grants use the versioned design/analysis pair schema;
retained v1 grants have their historic all-design/all-analysis product meaning.
The remote confirmation/native gate accepts the same exact v2 pairs and rejects
unselected combinations. Its parser/gate is tested on the standard VM Python2.6;
a new deployment must still qualify its actual jobs. Unsupported versions reject.
Do not silently broaden a retained grant.
Check its expiry, per-grant scope and current global ledger before each new job.
Use `native-runtime activate`, then `native-runtime preflight`/`inspect` to prove
active installation, normal UID, executable trust, current policy/disk and counters.
A stage/plan/activation success is not Cadence simulation acceptance.

Set native provider and grant paths/hashes in the explicit runtime context.
`operation plan` produces the immutable plan hash; `operation submit` requires
that hash and a unique chosen operation UUID. `operation reconcile`, `result` and
`journal-status` query the original identity. Reuse the SAME UUID and plan after
response loss/restart; do not generate a fresh UUID to bypass an uncertain job.
Prior reservation/extraction failures stay charged. Cancellation is pending-only;
no generic kill, sudo or arbitrary shell is available in MCP.

`native-sweep schema` and plan/submit/advance/status/result coordinate a bounded
registered 1D series. Each point is an ordinary job under the same accounting;
repeat/restart preserves parent/child identities. Specification targets must be
explicit registered contracts. No target yields NOT_EVALUATED; wrong conditions
cannot be promoted to PASS. No automatic optimization or unlimited search exists.

Export the client fragment with `client-config --runtime-settings RUNTIME
--context ID --profile ENV --design-registry DESIGNS --pdk-registry PDKS
--journal ANALYSIS_JOURNAL --sweep-journal SWEEP_JOURNAL --format codex
--output NEW_FRAGMENT`. Review and add that fragment to your own client config,
then restart that MCP connection. The launch command is `serve-operator`; legacy
`serve` does not select operator routing. Validate one NEW actual job in the client,
query result, repeat the same ID and restart the connection to check no extra spend.
SDK tool negotiation alone is not actual-client acceptance.

## Update, troubleshooting and preservation

Version2.0 changes the documented v1 bare launch. Existing clients that intentionally
use the legacy reference path must preserve their configuration and add explicit
`serve`, for example `args = ["-m", "cadence_mcp_bridge", "serve"]`. New operators
use the explicitly configured `serve-operator` command. Missing setup returns
SETUP_REQUIRED; do not restore an implicit developer connection to avoid migration.

Preserve exact old wheels, client settings, grants, bundles and journals before
upgrading. The v1 package does not support `serve-operator`; during a host rollback
keep its new settings/state for recovery and use only the retained explicit legacy
configuration if that legacy route is intended. Restore the qualified new package
to read newer operator records. A host wheel downgrade does not attest a native
bundle rollback or authorize new execution. Expired or consumed grants stay in
history; replacement authority is separately bounded against actual consumption.
After changing runtime/provider/grant bindings, review and restart the MCP
connection once; a running server deliberately does not silently adopt new policy.

Keep the exact old wheel/runtime/registration/settings and journals. Install the
new host wheel in its isolated environment; import/startup cannot update the VM.
Stage the new immutable bundle; use explicit `native-runtime update` with both
previous and replacement manifest hashes. Bind any replacement grant to remaining
scope, not the original unspent limit. Pending/update/history records preserve
partial publication; retry the same command. `native-runtime revoke` is append-only
and never deletes jobs or refunds reservations. Read its scope before invoking it.
Rollback uses preserved exact predecessors and metadata, not a broad reset.

If SSH times out after restarting the VM, check that your registered VM is
running and obtain its current guest address from VMware or the guest console.
A DHCP address change does not establish a new trusted host. Verify the existing
registered host key at the new address before changing only your own SSH alias.
Keep the original configuration and a rollback record; preserve other aliases
and known_hosts. Do not disable StrictHostKeyChecking or accept a replacement key
just to regain connectivity. Re-run the ordinary-user read-only environment and
runner preflight before admitting work. Do not reset grants, journals or budgets
because the address changed.

For executable_permissions, obtain a bounded repair plan and preserve content
hashes/metadata before an owner-approved repair; never run the whole server as root.
For lock/recovery rejection, preserve the files and identify the live owner's work.
For stale digests, confirm the actual files and propagate only intended changes.
For expired authority, ask the VM operator for the remaining explicit scope, keeping
ledger consumption. For quota/disk denial, inspect current consumption and physical
space; do not delete/refund/reset or disable floors. For extraction failure retain
raw job evidence, diagnose the common reader and qualify a correction on a new job.
For unsupported syntax stop at a concrete parser/compatibility limitation; do not
hash an unverified input as trusted. Keep private paths and raw reports out of Git.

The public package may contain bridge code, these fictional templates, the fixed
helpers and this guide. It must exclude VM images, Cadence/PDK binaries/models,
OA/ADE, proprietary netlists/raw results, journals, keys and licenses. Use your
existing Cadence/PDK entitlement; this bridge never changes license restrictions.
Publication still needs approval of the exact tested candidate commit and artifacts.
