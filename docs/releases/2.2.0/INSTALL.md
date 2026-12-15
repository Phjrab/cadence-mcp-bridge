# 2.2.0 candidate installation, upgrade and rollback

Use a separate Windows Python 3.12 environment for each version. Keep client
settings, contexts, catalogs and journals outside both environments. The
candidate is pending approval. The existing
[v2.1.0 release](https://github.com/Phjrab/cadence-mcp-bridge/releases/tag/v2.1.0)
remains available.

## Verify the files first

Use a clean directory containing the complete set for **one** version.
Compare the SHA-256 of the manifest with its independently approved digest.
Stop if that digest is unavailable, any item is missing or any check fails.
The v2.1.0 manifest is named `SHA256SUMS`. For 2.2.0 use
`SHA256SUMS-2.2.0`. Run this PowerShell check from the appropriate directory.

```powershell
$ErrorActionPreference = 'Stop'
function Test-BridgeBundle {
    param(
        [Parameter(Mandatory)][ValidateSet('2.1.0','2.2.0')][string]$Version,
        [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{64}$')][string]$ApprovedDigest
    )
    $manifest = if ($Version -eq '2.1.0') { 'SHA256SUMS' } else { "SHA256SUMS-$Version" }
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $manifest).Hash -ne $ApprovedDigest) {
        throw 'Manifest digest mismatch'
    }
    $expected = @(
        "cadence_mcp_bridge-$Version-py3-none-any.whl", "cadence_mcp_bridge-$Version.tar.gz",
        "DEPENDENCY_LICENSE_INVENTORY-$Version.json", "GENERIC_RELEASE_GATE-$Version.json",
        "INSTALL-$Version.md", "locked-runtime-$Version.txt",
        "QUALIFICATION-$Version.md", "RELEASE_NOTES-$Version.md"
    )
    foreach ($line in Get-Content -LiteralPath $manifest) {
        if ($line -cnotmatch '^([a-fA-F0-9]{64})  ([A-Za-z0-9_.-]+)$') {
            throw 'Malformed manifest entry'
        }
        $digest = $Matches[1]
        $name = $Matches[2]
        if ($name -cnotin $expected) { throw 'Unexpected or duplicate file' }
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $name).Hash -ne $digest) {
            throw "Digest mismatch for $name"
        }
        $expected = @($expected | Where-Object { $_ -cne $name })
    }
    if ($expected.Count) { throw 'Incomplete manifest' }
}
Test-BridgeBundle -Version '2.2.0' -ApprovedDigest (Read-Host 'Approved manifest SHA-256')
```

## New installation

After verification, run the following in PowerShell. Use the matching wheel
and runtime requirements together. The requirements contain dependency
hashes. Do not install into an existing operator environment.

```powershell
$ErrorActionPreference = 'Stop'
$version = '2.2.0'
$venv = ".venv-$version"
if (Test-Path -LiteralPath $venv) { throw 'Choose an unused directory' }
py -3.12 -m venv $venv
if ($LASTEXITCODE) { throw 'Environment creation failed' }
$python = Join-Path $venv 'Scripts\python.exe'
& $python -m pip install --require-hashes -r "locked-runtime-$version.txt"
if ($LASTEXITCODE) { throw 'Locked dependency installation failed' }
& $python -m pip install --no-deps "cadence_mcp_bridge-$version-py3-none-any.whl"
if ($LASTEXITCODE) { throw 'Bridge installation failed' }
& $python -m pip check
if ($LASTEXITCODE) { throw 'Dependency check failed' }
$actual = & $python -I -m cadence_mcp_bridge --version
if ($LASTEXITCODE -or $actual -ne $version) { throw 'Unexpected bridge version' }
& $python -I -m cadence_mcp_bridge doctor
if ($LASTEXITCODE) { throw 'Check the diagnostic output before connecting' }
```

For a fresh setup, export the starter to a new directory and follow the
[operator guide](../../POST_01_OPERATOR_SETUP.md). Substitute your own
reviewed registration locally. The examples carry no execution authority.

```powershell
& $python -I -m cadence_mcp_bridge operator-starter --output .\new-operator-setup
& $python -I -m cadence_mcp_bridge operator-setup guide --mode fresh
```

## Upgrade from 2.1.0 to 2.2.0

1. Pause submissions. Reconcile in-flight work by original ID and plan.
   Stop journal writers before taking a consistent backup, including any
   database sidecars. Preserve the 2.1.0 environment, signed-off files,
   operator settings, grants, retained results, account claims and native
   bundle history. Never restore a stale journal over newer consumed work.
2. Verify and install 2.2.0 alongside 2.1.0 as above. Validate a **copy** of
   existing settings with `operator-setup check`. See
   `operator-setup check --help` for the required inputs. Keep the originals for rollback.
3. Change only the selected client's interpreter. Preserve its launch mode,
   existing arguments and unrelated entries. A bare launch still supports
   unconfigured discovery. A configured operator uses `serve-operator`, and
   the explicit legacy entry point is `serve`.
4. Reconnect that client. Check its server version and catalog. Confirm a
   retained result remains readable by its original identity before any new
   work. For extended limits, discover `cadence_storage_summary_v2` and read
   a fresh snapshot. Neither summary tool extends an allowance.
5. Host installation leaves native activation separate. Any new provider,
   grant or activation needs its own approval and verification. Preserve
   prior manifests, receipts and unfinished update intents.

## Roll back to 2.1.0 and return to 2.2.0

Pause submissions again and preserve all new records. Point the same client
back to the retained 2.1.0 interpreter and its compatible configuration. If the
environment must be rebuilt, verify the original files with
`Test-BridgeBundle -Version '2.1.0'` and its independently checked digest,
then repeat the install block with `$version = '2.1.0'`. Reconnect and verify
the version and retained state. A client using a new tool or a wider catalog
must first return to a supported configuration.

If a newer record or binding cannot be read, retain it and use its matching
reader. Do not delete a claim, reset a budget, or submit a replacement.
Rolling back the host leaves the native runtime in place. Restore the 2.2.0
interpreter and settings to resume. Repeat the read-only identity checks.

## Repeatable release verification

From the candidate source root with Python 3.12 and `uv` on the host, place the
verified files in separate version directories. The transition workspace must
be new. The verifier installs each wheel with its own hash-locked requirements.

```powershell
uv sync --locked --all-groups --python 3.12.10
uv run python scripts/verify-release-readiness.py
.\scripts\verify-package.ps1
.\.venv\Scripts\python.exe -I -X utf8 scripts/verify-version-transition.py `
    --published-wheel .\2.1.0\cadence_mcp_bridge-2.1.0-py3-none-any.whl `
    --published-lock .\2.1.0\locked-runtime-2.1.0.txt `
    --candidate-wheel .\2.2.0\cadence_mcp_bridge-2.2.0-py3-none-any.whl `
    --candidate-lock .\2.2.0\locked-runtime-2.2.0.txt `
    --workspace .\new-transition-evidence
```

The package script checks same-version installation, reinstall and uninstall.
The transition script exercises 2.1.0 → 2.2.0 → 2.1.0 → 2.2.0 with synthetic
host state. See [qualification](QUALIFICATION.md) for the evidence boundary.
