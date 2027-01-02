# Install and roll back the 2.4.0 review build

This candidate is under review. For the published package, follow the
[2.3.0 instructions](../2.3.0/INSTALL.md).

## Test a local build

Use a reviewed checkout, Python 3.12, PowerShell and uv. Keep the installed
bridge and client configuration intact. The following commands create an
isolated local wheel and runtime lock from that checkout. Stop on any error.

```powershell
$ErrorActionPreference = 'Stop'
$folder = Join-Path $env:TEMP ("bridge-review-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $folder | Out-Null
$lock = Join-Path $folder 'locked-runtime-2.4.0.txt'
$wheel = Join-Path $folder 'cadence_mcp_bridge-2.4.0-py3-none-any.whl'
uv build --out-dir $folder .
if ($LASTEXITCODE) { throw 'Build failed' }
uv export --locked --no-dev --no-emit-project --no-header --format requirements.txt --output-file $lock
if ($LASTEXITCODE) { throw 'Lock export failed' }
uv venv --python 3.12 (Join-Path $folder 'env')
if ($LASTEXITCODE) { throw 'Environment creation failed' }
$python = Join-Path $folder 'env\Scripts\python.exe'
uv pip install --python $python --require-hashes -r $lock
if ($LASTEXITCODE) { throw 'Dependency installation failed' }
uv pip install --python $python --no-deps $wheel
if ($LASTEXITCODE) { throw 'Wheel installation failed' }
uv pip check --python $python
if ($LASTEXITCODE) { throw 'Dependency check failed' }
& $python -I -m cadence_mcp_bridge --version
```

Expect `2.4.0`. In an isolated MCP client with no operator settings, start
this interpreter with `-I -m cadence_mcp_bridge serve-operator`. Read
`cadence://rules/schematic`, `cadence://rules/layout` and
`cadence://rules/power-ground` before planning. Keep
`experimental_personal_vm = false` for local checks. Leave the user's
cds.lib, activation, journal and existing profiles unchanged.

## Rollback

Close the review client and use the previous environment with its original
settings. If it needs rebuilding, use the [published 2.3.0 wheel and matching
lock](../2.3.0/INSTALL.md). Preserve all journals and reservations. Look up
earlier work by its original operation ID. Keep any new campaign and its
checker together. See [planning and replay](../../DESIGN_DEFAULTS.md).
