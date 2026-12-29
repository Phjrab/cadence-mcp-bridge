[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
if ("@VM_WORK_ROOT@".StartsWith("@")) { throw "Use operator-setup render-reference first." }

$sshAlias = "cadence-vm"
$runner = "@VM_WORK_ROOT@/.cadence_mcp/bin/cadence-runner"
$sshOptions = @(
    "-o", "BatchMode=yes",
    "-o", "StrictHostKeyChecking=yes",
    "-o", "ConnectTimeout=10"
)

if (-not (Get-Command ssh -ErrorAction SilentlyContinue)) {
    throw "Required command 'ssh' was not found."
}

# WP-07 intentionally exposes planning only. No switch can enable deletion.
& ssh @sshOptions $sshAlias $runner cleanup-dry-run
if ($LASTEXITCODE -ne 0) {
    throw "Remote retention dry-run failed."
}
