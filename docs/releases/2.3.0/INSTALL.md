# Install, upgrade or roll back the 2.3.0 candidate

**Unpublished candidate.** Use this only with a reviewed 2.3.0 bundle.
For normal installation, use the [published 2.2.0 release](https://github.com/Phjrab/cadence-mcp-bridge/releases/tag/v2.2.0)
and its own instructions. Do not mix files from different builds.

In a downloaded bundle, the guides are `INSTALL-2.3.0.md`,
`RELEASE_NOTES-2.3.0.md` and `QUALIFICATION-2.3.0.md`. Relative links
use the repository layout. For the operator and experimental setup
guides, open `docs/POST_01_OPERATOR_SETUP.md`, `docs/INSTALL.md` and
`docs/PERSONAL_VM.md` at the commit you verified. The older 2.2.0
installation guide records its pre-publication review. Use the
published 2.2.0 assets and their own checksums for rollback.

## Check the candidate files

Use Windows PowerShell with Python 3.12 and the Windows OpenSSH Client.
Start in a private directory containing one candidate bundle. Get the
approved SHA-256 of the manifest independently. If that digest or any
required file is missing, stop. A locally computed digest alone cannot
authenticate a download.

```powershell
$ErrorActionPreference = 'Stop'
$manifest = 'SHA256SUMS-2.3.0'
$approved = Read-Host 'Independently approved manifest SHA-256'
if ($approved -notmatch '^[A-Fa-f0-9]{64}$' -or
    (Get-FileHash -LiteralPath $manifest -Algorithm SHA256).Hash -ne $approved) {
    throw 'Unverified manifest'
}
$required = @(
    'cadence_mcp_bridge-2.3.0-py3-none-any.whl', 'cadence_mcp_bridge-2.3.0.tar.gz',
    'DEPENDENCY_LICENSE_INVENTORY-2.3.0.json', 'GENERIC_RELEASE_GATE-2.3.0.json',
    'INSTALL-2.3.0.md', 'locked-runtime-2.3.0.txt',
    'QUALIFICATION-2.3.0.md', 'RELEASE_NOTES-2.3.0.md'
)
foreach ($line in Get-Content -LiteralPath $manifest) {
    if ($line -cnotmatch '^([a-fA-F0-9]{64})  ([A-Za-z0-9_.-]+)$') { throw 'Malformed entry' }
    $digest = $Matches[1]
    $file = $Matches[2]
    if ($file -cnotin $required) { throw 'Unexpected or repeated entry' }
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $digest) {
        throw "Digest mismatch for $file"
    }
    $required = @($required | Where-Object { $_ -cne $file })
}
if ($required.Count) { throw 'Incomplete bundle' }
```

## Install in a separate environment

Keep the prior environment intact. Install only the verified wheel and its
matching hash-locked dependencies. Stop on any failure.

```powershell
$venv = '.venv-2.3.0'
if (Test-Path -LiteralPath $venv) { throw 'Choose an unused directory' }
py -3.12 -m venv $venv
if ($LASTEXITCODE) { throw 'Environment creation failed' }
$python = Join-Path $venv 'Scripts\python.exe'
& $python -m pip install --require-hashes -r .\locked-runtime-2.3.0.txt
if ($LASTEXITCODE) { throw 'Dependency installation failed' }
& $python -m pip install --no-deps .\cadence_mcp_bridge-2.3.0-py3-none-any.whl
if ($LASTEXITCODE) { throw 'Wheel installation failed' }
& $python -m pip check
if ($LASTEXITCODE) { throw 'Dependency check failed' }
$version = & $python -I -m cadence_mcp_bridge --version
if ($LASTEXITCODE -or $version -ne '2.3.0') { throw 'Unexpected version' }
& $python -I -m cadence_mcp_bridge doctor
if ($LASTEXITCODE) { throw 'Resolve the reported prerequisite before connecting' }
```

## First setup

Export synthetic examples to an unused private directory with
`& $python -I -m cadence_mcp_bridge operator-starter --output .\new-operator-setup`.
Follow the exported README and the [operator setup guide](../../POST_01_OPERATOR_SETUP.md).
Use `operator-setup guide --mode fresh` only for a genuinely empty domain.
The local guide does not initialize it. An approved fresh initialization
creates the lock needed for subsequent approved permission repair.

## Upgrade from 2.2.0

1. Pause submissions. Reconcile pending operations by their original IDs.
   Keep both environments, the verified 2.2.0 wheel and lock, original client
   settings, registration, receipts, ledgers, journals and results.
2. Use `operator-setup guide --mode existing`. Check your original context
   with the new interpreter. For workspace or library changes, follow
   [location setup and issue #214 guidance](../../INSTALL.md). Export any
   changed settings and client fragment to fresh files. Keep the same
   resource domain. Never initialize a second budget.
3. Check the provider and grant against the runtime manifest before
   connecting. Point the client at the candidate interpreter and its
   reviewed `serve-operator` fragment. Reconnect, inspect the available
   tools and query a retained result before considering a new job.

Experimental personal VM layout tools are **off by default**. Leave
`experimental_personal_vm = false` for ordinary use. Enabling them requires
a separate installation, private site adapter, registration, finite grant
and explicit opt-in. See [personal VM setup](../../PERSONAL_VM.md).
Opt-in covers drawing, DRC, LVS and reporting. A person or agent chooses
any change and submits a revised plan for a fresh copy. Automatic repair,
wire current-capacity verification, parasitic extraction and post-layout
simulation are unsupported.
This installation does not activate a native runtime or authorize VM work.

## Rollback

Stop submissions at a job boundary. Reconcile any outstanding ID with its
originating version. Keep failed and uncertain attempts, active locks and
all accounting. Disable the experimental profile and disconnect its client.
Restore the original 2.2.0 interpreter and its matching client fragment and
settings. If necessary, rebuild that environment from the verified 2.2.0
wheel and lock in a new directory. Do not pass candidate-only settings to
the older server. Check `--version`, `doctor`, tool declarations and retained
lookups after reconnecting. Host rollback leaves remote state intact.
To return to 2.3.0, repeat the existing-domain checks above.
