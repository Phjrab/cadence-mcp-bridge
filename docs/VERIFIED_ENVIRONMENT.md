## GREL-05 feasible-reader exact-source receipt, 2026-10-08

> Public copy. Environment identifiers and paths are examples. Recorded results and digests refer to the original observations. These substitutions grant no access or execution authority.

Tested source f5a1de2 in ready/unmerged PR147: local247 related PASS/no skips;
hosted Windows2622 PASS/four POSIX skips and Ubuntu73 PASS/no skips. Ruff/mypy71,
security18/audit/85 schemas, matching79/80-member artifacts, installed CLI and
32-state preservation PASS. Ten P2s fixed; automatic bot+1/no new findings is
not formal approval. Complete feasible AC/TRAN reader binding is local only;
native attestation/provider/extraction/Sweep/Spec/clean app remain incomplete.
Generic release BLOCKED. Continuous02–07/895MiB persists; no native side effects,
protected repair/budget reset/merge/GREL08/publication. Native trust/resource
observations remain historical, not refreshed here. Exact receipts and ordered
remaining work: docs/generic_release/GREL_05_RESULT.md and NATIVE_RESUME_BOUNDARY.md.
Later docs-only HEADs are separate from the tested code. Prior overlays are history.

## GREL-05 voltage/current identity correction, 2026-10-08

Second PR147 P2 fixed: voltage/current selector inventories must be disjoint;
known PLUS/MINUS branch spellings cannot be registered as node volts. Physical
PSF quantity/unit attestation remains absent. Corrected193-source receipts below
are historical; final quantity-corrected package/CI/review pending. Native trust/
provider/automatic extraction/Sweep/Spec/clean app remain incomplete; release
BLOCKED.02–07/895MiB persists; no native side effects/protected change/merge/
GREL08/publication. See GREL_05_RESULT.md. Earlier overlays remain history.

## GREL-05 measurement identity correction, 2026-10-08

Independent PR147 P2 fixed: generic reader requires exact existing registry v4+
analysis-specific measurement contract and canonical hash; allowlist-only/unknown/
wrong-analysis/stale binding rejects. Qualified fixed legacy definitions cannot
be rebound. Related193 PASS/no skips/12.64s, Ruff/mypy71 PASS. Final package/hosted/
review pending at corrected source;32906b3 CI/package is historical. Native trust/
provider/automatic extraction/Sweep/Spec/clean actual client remain incomplete;
release BLOCKED,02–07/895MiB persists. No native side effects/protected changes/
budget increase/merge/GREL08/publication. See GREL_05_RESULT.md.

## GREL-05 local generic result reader, 2026-10-08

Continuous02–07/895MiB persists. New stacked feature on unmerged PR146/17cb59a
implements a registered fixed OCEAN reader and bounded DC/AC/TRAN frame projection.
Signed role power reuses exact legacy math; AC uses measured complex input and
selected samples; TRAN reports saved-sample resolution and time-weighted mean.
Local189 PASS/no skips/11.08s, Ruff/mypy71/85 schemas PASS. Initial package32-state
preservation PASS predates final aggregate bound; final receipts pending. No public
MCP execution added. Native trust/authentic provider/automatic extraction/Sweep/
Spec facts/clean actual app remain incomplete. Release BLOCKED; native side effects0,
no protected repair/budget increase/merge/GREL08/publication. See GREL_05_RESULT.md.
Historical overlays below remain source-scoped history.

## GREL-03 sealed accounting source receipt, 2026-10-08

Sourceccd01ab in PR146: hosted Windows2544 PASS/four POSIX skips and Ubuntu73
PASS/no skips. Local230 PASS/five OS skips; Ruff/mypy70/security18/audit/85 schemas,
matching78/79-member artifacts and installed32-state preservation PASS. Actual
Python2.6 is grammar-only. Automatic review no new findings/bot+1, not formal
approval. Existing counter/lock with migration-bound immutable identity seals and
conservation implemented; production provider/operator confirmation/real migration/
terminal workers/native trust/new circuits/extraction/Sweep/clean app incomplete.
Main553276d and unrelated OCN preserved. Generic release BLOCKED;02–07/895MiB
continues. Native side effects0; no protected repairs/merge/GREL08/publication.
Exact source-scoped receipts: docs/generic_release/GREL_03_SHARED_RESERVATIONS_RESULT.md.
Historical overlays below remain history.

# Verified Environment Baseline

Date: 2026-08-28

## Host

- Windows 11
- Codex Desktop
- VMware Workstation Pro
- VMware NAT VMnet8
- Windows VMnet8 address: `192.0.2.10`
- SSH alias: `example-vm.invalid`
- Passwordless key authentication: verified

## Guest

- Hostname: `guest.example.invalid`
- User: `<VM_USER>`
- Address: `192.0.2.11`
- OS: CentOS release 6.5 (Final)
- Architecture: i686
- Shell: `/bin/bash`
- Python: 2.6.6
- Work root: `<VM_WORK_ROOT>`

## Cadence

- Virtuoso executable: `<VIRTUOSO_PATH>`
- Virtuoso version: `IC6.1.5.500.15`
- Spectre executable: `<SPECTRE_PATH>`
- Spectre version: `12.1.0.347.isr3`
- OCEAN executable: `<OCEAN_PATH>`
- lmutil executable: `<LICENSE_TOOL_PATH>`
- `CDS_LIC_FILE`: set; value intentionally not recorded

## Network and SSH evidence

- TCP port 22 reachable from Windows through VMnet8.
- Non-interactive SSH preserves Cadence PATH and license environment.
- Strict host alias is configured locally as `example-vm.invalid`.

## Spectre smoke evidence

A fixed RC transient simulation completed successfully:

- process exit code: 0
- Spectre summary: 0 errors, 0 warnings, 1 notice
- output artifacts: `smoke.log`, `smoke.raw/`
- license checkout occurred successfully

The trapezoidal ringing notice is accepted only for the infrastructure smoke fixture.

## Native MCP stdio observation, 2026-09-30

NATIVE-MCP-01 verified the bridge as an actual subprocess stdio server with 35
tools. Fixed native DC/AC/trap TRAN execution and bounded result reads passed;
details and immutable evidence digests are in `NATIVE_MCP_01_RESULT_V1.md`.
The MCP SDK's default Windows environment omits PROGRAMDATA, which this Windows
OpenSSH requires. The bridge restores that missing standard folder via the OS
known-folder API and isolates SSH stdin from the protocol pipe. Existing values,
strict host-key checks and BatchMode are preserved. This observation does not
change the historical OS/Cadence baseline or upgrade the guest.

## Protected PDK support observation, 2026-10-04

ADE-PVT-PREP-01 observed nine bound EXAMPLE_PDK v4.6 model files and ten real model
sections, including NN/FF/SS/FS/SF and their highPerf variants. Mismatch statistics
declarations are present in the selected include graphs; process statistics were
not found there. Spectre Monte Carlo informational help and nine fixed OCEAN API
callable checks succeeded. No new circuit run was performed. Actual non-NN,
effective variation and corner/statistical license qualification remain unverified;
see `ADE_PVT_PREP_01_RESULT_V1.md`. No model section is added to the active runtime
profile, and the original/PDK/history and cumulative budgets remain preserved.

## Public copies of historical JSON records

Historical digest fields identify the original records and have been preserved.
The public examples use substitute site identifiers. They cannot authenticate
the original byte streams or authorize a deployment. For the records referenced
by digest in this document set, the table distinguishes the two versions.
LF uses UTF-8 with LF line endings including the final line break. Canonical
uses sorted JSON keys, ASCII escapes, compact separators and no final line break.

| Record | Encoding | Historical SHA-256 | Public copy SHA-256 |
|---|---|---|---|
| WP14_BOUNDED_READ_ONLY_DISCOVERY_DEPLOYMENT_EXECUTION_APPROVAL_PACKAGE_V1.json | LF | `7d93fefb96c65dd9a204a4de3fb0dba087ca112edf894bb3ff97e7ee0d3c6f87` | `460b12b59bc11ffa6ce57f021240cce8da333254723faff2ddf9ec4e143ce703` |
| WP14_BOUNDED_READ_ONLY_DISCOVERY_DEPLOYMENT_EXECUTION_APPROVAL_PACKAGE_V2.json | LF | `96d8f001776eb61da5ef09ba3945d988bf587c716fea95a35ad890aa95ba2431` | `4f90c0c826577bfb3c0b83a2d9c59f86f05aece77dedc92e2b9a8a5e52f5ab77` |
| WP14_REMOTE_IDENTITY_PREIMAGE_EVIDENCE_COLLECTION_APPROVAL_PACKAGE_V1.json | LF | `1906357b1ef5ba98a3d28241896fc59d0a4ff8053b64eac9f5d45f9a9bde0fcb` | `6ce28a6ab33298b30e089045dc9185bd624ae85092a882c82e24581c880815ec` |
| WP14_REMOTE_IDENTITY_PREIMAGE_EVIDENCE_COLLECTION_APPROVAL_PACKAGE_V2.json | LF | `7b8d4d623a95e67a6d39e0391bcf5b9869c58dedbf02b0dd638c070853048223` | `51db77f120f61f8f4119b3603f731e559c014141e49dc005cd786435d7b83685` |
| WP14_REMOTE_IDENTITY_PREIMAGE_EVIDENCE_COLLECTION_SINGLE_USE_APPROVAL_PACKAGE_V1.json | LF | `648409527484c75b67df50c27eccc4a8e28ce22921750592ab6517b135676b9f` | `168cb785ea85b654773da5b8e48bbe3ccb49b36f61dd2afc831b91d0aabe3711` |
| WP14_REMOTE_IDENTITY_PREIMAGE_EVIDENCE_COLLECTION_SINGLE_USE_APPROVAL_PACKAGE_V2.json | LF | `9b1ed3e2fc4a9ba5c05e5475bca51949a6eba0cbdcbbd47d3c54f549d576bd0f` | `32ab77d7bc985b249a59e9f41b9a661a3a6d8cc04eeac8e089c6c157aa24332b` |
| WP14_REMOTE_IDENTITY_PREIMAGE_EVIDENCE_V1.json | LF | `0a469a94880383ffeada740c3b19e261ba5b50382ddf360a91243c7054782ba7` | `beb6e8d194e06160ecb62bf2d809efb7453eb22c6f667d79d652493e05f0f9cc` |
| PHASE_B_OA_FACTS_V7.json | canonical | `0b2f34a85f614bcb847d980fb90257bc1cf4643ee7479eecb2228083c3cb7d74` | `a83963220ab3ebde87e28ce73aabbd9d0b0d9be1f232c08e2b8adbe6537b3f3c` |
| PHASE_B_ROLE_V1.json | canonical | `1af76b66d64427e24206174f0335a2e5ea978406e49a7b8ab057b5f1ce05a771` | `b6790db677faaa5e1129b25a4f144d4c492e07103274719ff1a43f1a38c6248e` |
| PHASE_B_ROLE_V2.json | canonical | `076994d3ffdc2c02c00bb243fdf32f8c5c2e24d1b7c55102b7f0317f70e7a6ad` | `4024922a98c73e742b600013668a79777baea03b7f098dbd240c4908cc49f79f` |
| PHASE_B_ROLE_V3.json | canonical | `dbc4ec32784966aef3e62a8698c5ebd73ace27556f12973a89015d28e214709d` | `2640974d5d47f5f3f4946b2c50df90f8602366e1bcbfa937e91eeaf027cf42aa` |
| PHASE_B_ROLE_V4.json | canonical | `88226087cc47b176fe47b31dc1f8435ea0e7ebeb05cbc1d2dc095be15664e9e4` | `fd529b0f7da0f28d0d7c405259448e844b5b4e1e71218a69bb943188b296df02` |
| PHASE_B_ROLE_V5.json | canonical | `97e0d6ea2a6e19a6cb6905668cf0b5a1eccffaebfbab6ccd9476e3276f8b6f8b` | `bfabe1d007cce1cf0ea7d07c3ffa7fe928282caa3a6a3db760706d3595e61db3` |
| PHASE_B_ROLE_V6.json | canonical | `8ce8005a53fb4a25f294671e3c3aa7f0e0dafe7ddb952a95a73c1a1f06e427c6` | `339cc31a88b0f90567dcb4e1c122e4ad9b6b75fa963142847ed4f1c91893ec36` |
| PHASE_CAMPAIGN_V1.json | canonical | `1f363673a2e9d7dcc1b0630e7478c46e0cd43e107f8c54b18932c3a7b8d8f7a8` | `24c7452d7d06b2108e07ed09abfe4d86eb2b84d13c71e320c481c5de409ab489` |
| PHASE_C_COPY_V1.json | canonical | `cd6ce5e553fe2c30ff6cfa9e2f32c781d873139b991a45ede2882175528fdfe1` | `afdf819637d5a3a9b8713b23a38fb5f6fd755074812aa92e79da875855d95284` |
| PHASE_D_NETLIST_V1.json | canonical | `2a30bda217d363a27b49b7a799b3df1fba371d80757ba333e2f57bba5d334c41` | `c352f2ecb6733d6df4a86372b41ecfa7db58bb700853e245fde4f9b7419db5a3` |
| PHASE_E_COPIED_DC_V1.json | canonical | `b337ab3d91b9f90c45f09989deef902e9681b88cea42b3904529bb093a28c953` | `2375869e5576b0a0fc94ffecc478a20a42d1459b2f69f1d55195b659c77692d9` |
| PHASE_E_COPIED_DC_V2.json | canonical | `010a5b8439fd75fc779b49d12b4c87a4db96e68db09a72133f922602e4a09abe` | `fc8a36a971a0e44f1763760c8adec15e1cb83ad3e725f3e680fa0f585f06a4cf` |
| PHASE_G_CANDIDATE_AC_V1.json | canonical | `c096f9fe6392886f114480c1da11e06a21d21ef3521c52388075b331fa782779` | `cc4667d1202af3510e14dc6d96e89c8728b27348afa3af68f8ad062901db1b23` |
| PHASE_H_AC_SCALARS_V1.json | canonical | `e521105da86124be05e26ffdb7372e6cf3ada9e2b18065b9b03edfca96d4c5ff` | `6a69d3c25089327362b8c5954808edd64af39aebe0c6babb67729320f55557d3` |
| PHASE_K_DC_MIDPOINT_V1.json | canonical | `754a0e625fb89aebb14f2048f0b699e41c7ef229edecfe9cb1a0316102f92589` | `6d1f7900ef92379c7580fda9ce58988ae18d75dd5f085da653c1a4e2c55b2e7d` |
| PHASE_L_DC_MIDPOINT_SCALAR_V1.json | canonical | `3611730a8e20ea679f9ddcf3e5c3a814245b37e5beac8160146ad5a697abc15e` | `9ff9ec2627e99689eeadaa37b46eae4e9fac257a86cb68bd03dc2b6cc1fb6e59` |
| PHASE_M_AC_TWO_POINT_V1.json | canonical | `1b5ba47186f11f42d42217de0a69ba201e62b883d303588bbca989ec9f99e375` | `97f44209cfee3c51ed6183b1df88c816153d8b436f392ad1de45adef66095805` |
| PHASE_N_AC_TWO_POINT_SCALARS_V1.json | canonical | `95881250a68414cfeef9f27cd00df874f2fe9d765456c9b8b027dc520a42319d` | `72a1225790d61382273d0f4a21fd295ce11092f0e7e0bfb3e31002a8aa877871` |
| PHASE_O_CANDIDATE_WIDEBAND_AC_V1.json | canonical | `1c49ae5721fab85933151e161d6e8bd18f3f6a5c917359363faba7c88e9eb63a` | `f6ae6478577daf50a478e4241d8bd34bbe47e9dffee6675b5ecee275c86bf443` |
| PHASE_P_CANDIDATE_WIDEBAND_SCALARS_V1.json | canonical | `33fe4ca5e3127ce59b4ebdcabea6a6023d984a4c36b9217ff41681a2d0a20009` | `aea6af670c18da3d91c0ac735d344400df58f3b2ce64759c14221b7ddd0fb79d` |
| PHASE_Q_DIFFERENTIAL_DC_V1.json | canonical | `1773043f2351e78872fbc4f903a966084395ee48267fcad3127c63554dde16c3` | `5e966f63cddc15d4b95ab4455e9ef3d3b80644593489be013213be0055839119` |
| PHASE_R_DIFFERENTIAL_DC_SCALARS_V1.json | canonical | `3b6dfa5fad1a8ce2aa76ddd2acfda0e2868373760fd3cb80e65d61377fb399fc` | `bdb2977d942ae6ec53fe1fb2a69dd31130cfccd2298c694c2799d264882297f4` |
