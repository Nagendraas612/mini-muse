# Stops Mini-Muse without deleting the brain, chat history or workspace volumes.
$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot

docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Docker Desktop is not running, so there is nothing for stop.ps1 to stop."
    exit 0
}

docker compose down
if ($LASTEXITCODE -ne 0) {
    throw "docker compose down failed. See the messages above."
}

Write-Host "Mini-Muse stopped. Your brain, history and workspace data were kept."
