param([switch]$Interactive)
$ErrorActionPreference = 'Stop'
$pythonPath = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw 'Environnement absent. Consulter README.md pour l installation.'
}
$probeArgs = @((Join-Path $PSScriptRoot 'garmin_probe.py'))
if ($Interactive) { $probeArgs += '--interactive' }
& $pythonPath @probeArgs
exit $LASTEXITCODE
