param(
    [string]$Config = "config.json",
    [int]$Workers = 2,
    [switch]$Backup,
    [string]$ApplyPlan = ""
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$candidates = @(
    $env:FOTOATLAS_PYTHON,
    (Join-Path $PSScriptRoot ".venv\Scripts\python.exe"),
    (Join-Path $PSScriptRoot "venv\Scripts\python.exe")
)
$pyExe = $null
$pyArgs = @()
foreach ($candidate in $candidates) {
    if ($candidate -and (Test-Path $candidate)) {
        $pyExe = $candidate
        break
    }
}
if (-not $pyExe) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $pyExe = $cmd.Source }
}
if (-not $pyExe) {
    $cmd = Get-Command py -ErrorAction SilentlyContinue
    if ($cmd) { $pyExe = $cmd.Source; $pyArgs = @("-3") }
}
if (-not $pyExe) {
    throw "Photo Atlas: Python not found. Install Python and `pip install -r requirements.txt`."
}
& $pyExe @pyArgs -c "import PIL" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "Photo Atlas: Pillow is missing. Install it with: pip install -r requirements.txt"
}

if (-not (Test-Path $Config)) {
    throw "Photo Atlas: config not found: $Config. Copy config.example.json to config.json and edit it first."
}

Write-Host "Photo Atlas: updating maps (config: $Config)"
& $pyExe @pyArgs -m fotoatlas -c $Config update --workers $Workers
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

if ($Backup) {
    Write-Host "Photo Atlas: creating backup sync plan"
    & $pyExe @pyArgs -m fotoatlas -c $Config sync
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

if ($ApplyPlan) {
    Write-Host "Photo Atlas: applying backup plan: $ApplyPlan"
    & $pyExe @pyArgs -m fotoatlas -c $Config sync --apply $ApplyPlan
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Host "Photo Atlas: done"
