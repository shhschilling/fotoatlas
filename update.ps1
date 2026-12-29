param(
    [string]$Config,
    [int]$Workers = 2,
    [switch]$Backup,
    [string]$ApplyPlan,
    [string]$Photos,
    [string]$Output,
    [string]$BackupDir,
    [string]$Title,
    [switch]$Geocode,
    [switch]$NoGeocode,
    [switch]$Save,
    [switch]$Help
)

if ($Help) {
    Write-Output @'
First run: .\update.ps1 -Photos "Photos" -Output "My Atlas" -Save
Refresh:   .\update.ps1
Open index.html in the output folder when the build finishes.

-Photos DIR       Folder containing your photos
-Output DIR       Folder for index.html and previews
-Title NAME       Name displayed in the atlas
-Geocode          Look up folder names offline for photos without GPS
-NoGeocode        Disable that lookup
-BackupDir DIR    Set the backup destination
-Save             Remember folder, title and geocoding settings
-Config FILE      Use a different settings file
-Workers N        Set preview workers for this run
-Backup           Create a backup plan (dry run)
-ApplyPlan FILE   Apply a reviewed plan to its recorded destination
'@
    return
}

$ErrorActionPreference = "Stop"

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

$options = @("--workers", "$Workers")
if ($Config)    { $options += @("--config", $Config) }
if ($Photos)    { $options += @("--photos", $Photos) }
if ($Output)    { $options += @("--output", $Output) }
if ($BackupDir) { $options += @("--backup-dir", $BackupDir) }
if ($Title)     { $options += @("--title", $Title) }
if ($Geocode)   { $options += "--geocode" }
if ($NoGeocode) { $options += "--no-geocode" }
if ($Save)      { $options += "--save" }
if ($Backup)    { $options += "--backup" }
if ($ApplyPlan) { $options += @("--apply-plan", $ApplyPlan) }

& $pyExe @pyArgs -u (Join-Path $PSScriptRoot "update.py") @options
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
