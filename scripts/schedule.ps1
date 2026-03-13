param(
    [string]$Time = "07:00",
    [string]$TaskName = "VibeAutoNewspaper"
)

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot ".."))
$Python = (Get-Command python -ErrorAction Stop).Source
$ScriptPath = Join-Path $ProjectRoot "scripts\generate.py"

$TaskCmd = "cmd /c `"$Python `"$ScriptPath`"`""

schtasks /Create /SC DAILY /TN $TaskName /TR $TaskCmd /ST $Time /F
Write-Host "Tâche créée: $TaskName à $Time"
