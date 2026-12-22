param(
    [string]$TaskName = "AutoNewspaper"
)
$ErrorActionPreference = "Stop"

Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
Write-Host "Tache supprimee : $TaskName"
