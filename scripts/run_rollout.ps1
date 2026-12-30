param(
    [string]$State = "",
    [switch]$ListStates
)

$ErrorActionPreference = "Stop"

if (Get-Command conda -ErrorAction SilentlyContinue) {
    conda activate obh
}

$ScriptPath = Join-Path $PSScriptRoot "run_bhd_6_7_rollout.py"
if (-not (Test-Path $ScriptPath)) {
    throw "Could not find $ScriptPath"
}

if ($ListStates) {
    python $ScriptPath --list-states
    exit $LASTEXITCODE
}

if ([string]::IsNullOrWhiteSpace($State)) {
    Write-Host "Running all remaining 32 states/UTs for BHD-6.7..." -ForegroundColor Cyan
    python $ScriptPath
} else {
    Write-Host "Running BHD-6.7 for state: $State" -ForegroundColor Cyan
    python $ScriptPath --state "$State"
}

exit $LASTEXITCODE
