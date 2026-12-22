# Texte sans accents : Windows PowerShell 5.1 lit mal l'UTF-8 sans BOM.
[CmdletBinding(SupportsShouldProcess)]
param(
    [ValidatePattern('^\d{1,2}:\d{2}$')]
    [string]$Time = "07:00",
    [string]$TaskName = "Autonewspaper"
)
$ErrorActionPreference = "Stop"

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $Python)) {
    throw "Environnement absent : lance d'abord journal.bat une fois."
}

$Action = New-ScheduledTaskAction -Execute $Python -Argument "-m journal" -WorkingDirectory $ProjectRoot
$Trigger = New-ScheduledTaskTrigger -Daily -At $Time
# StartWhenAvailable : si le PC etait eteint a l'heure prevue, l'edition se fait au demarrage suivant.
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -RunOnlyIfNetworkAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 10)

if ($PSCmdlet.ShouldProcess("$TaskName, tous les jours a $Time", "Creer la tache planifiee")) {
    Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Force | Out-Null
    Write-Host "Tache creee : $TaskName, tous les jours a $Time"
}
