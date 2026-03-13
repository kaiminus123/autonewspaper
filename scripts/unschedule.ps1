param(
    [string]$TaskName = "VibeAutoNewspaper"
)

schtasks /Delete /TN $TaskName /F
Write-Host "Tâche supprimée: $TaskName"
