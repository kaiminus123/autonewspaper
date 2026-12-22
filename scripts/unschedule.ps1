param(
    [string]$TaskName = "Autonewspaper"
)
$ErrorActionPreference = "Stop"

Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
Write-Host "Tache supprimee : $TaskName"
