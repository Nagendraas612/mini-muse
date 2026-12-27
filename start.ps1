# Creates .env on first run (with random secrets), validates it, then builds and starts Mini-Muse.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function New-Secret {
    $bytes = New-Object byte[] 24
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $rng.GetBytes($bytes)
    } finally {
        $rng.Dispose()
    }
    -join ($bytes | ForEach-Object { $_.ToString("x2") })
}

function Get-EnvSettings {
    $settings = @{}
    foreach ($line in Get-Content (Join-Path $PSScriptRoot ".env")) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith("#")) { continue }
        $parts = $trimmed -split "=", 2
        if ($parts.Count -ne 2) { continue }
        $value = $parts[1].Trim()
        if (($value.StartsWith('"') -and $value.EndsWith('"')) -or
            ($value.StartsWith("'") -and $value.EndsWith("'"))) {
            $value = $value.Substring(1, $value.Length - 2)
        }
        $settings[$parts[0].Trim()] = $value
    }
    return $settings
}

function Test-IntegerRange {
    param(
        [hashtable]$Settings,
        [string]$Name,
        [int]$Minimum,
        [int]$Maximum,
        [System.Collections.Generic.List[string]]$Problems
    )
    if (-not $Settings.ContainsKey($Name) -or -not $Settings[$Name]) { return }
    $number = 0
    if (-not [int]::TryParse($Settings[$Name], [ref]$number) -or
        $number -lt $Minimum -or $number -gt $Maximum) {
        $Problems.Add("$Name must be a whole number from $Minimum to $Maximum.")
    }
}

function Get-ConfigProblems {
    $settings = Get-EnvSettings
    $problems = New-Object System.Collections.Generic.List[string]

    $provider = ""
    if ($settings.ContainsKey("LLM_PROVIDER")) {
        $provider = $settings["LLM_PROVIDER"].ToLowerInvariant()
    }
    if ($provider -notin @("gemini", "anthropic", "openai")) {
        $problems.Add("LLM_PROVIDER must be gemini, anthropic or openai.")
    } else {
        $keyName = $provider.ToUpperInvariant() + "_API_KEY"
        $modelName = $provider.ToUpperInvariant() + "_MODEL"
        if (-not $settings.ContainsKey($keyName) -or -not $settings[$keyName]) {
            $problems.Add("$keyName is empty. Add the API key for the selected provider.")
        }
        if (-not $settings.ContainsKey($modelName) -or -not $settings[$modelName]) {
            $problems.Add("$modelName is empty. Set a model available on your provider account.")
        }
    }

    foreach ($tokenName in @("SENTINEL_UI_TOKEN", "SANDBOX_TOKEN")) {
        if (-not $settings.ContainsKey($tokenName) -or $settings[$tokenName].Length -lt 16) {
            $problems.Add("$tokenName must be at least 16 characters.")
        }
    }
    if ($settings.ContainsKey("SENTINEL_UI_TOKEN") -and
        $settings.ContainsKey("SANDBOX_TOKEN") -and
        $settings["SENTINEL_UI_TOKEN"] -eq $settings["SANDBOX_TOKEN"]) {
        $problems.Add("SENTINEL_UI_TOKEN and SANDBOX_TOKEN must be different.")
    }

    Test-IntegerRange $settings "HEARTBEAT_INTERVAL_MINUTES" 0 10080 $problems
    Test-IntegerRange $settings "APPROVAL_TIMEOUT_SECONDS" 1 3600 $problems
    Test-IntegerRange $settings "MAX_AGENT_STEPS" 1 50 $problems
    Test-IntegerRange $settings "HISTORY_TURNS" 1 100 $problems
    Test-IntegerRange $settings "UI_PORT" 1 65535 $problems

    return $problems
}

$memoryPath = Join-Path $PSScriptRoot "brain\MEMORY.md"
$memoryExamplePath = Join-Path $PSScriptRoot "brain\MEMORY.example.md"
if (-not (Test-Path $memoryPath) -and (Test-Path $memoryExamplePath)) {
    Copy-Item $memoryExamplePath $memoryPath
    Write-Host "Created brain\MEMORY.md from the starter template."
}

if (-not (Test-Path (Join-Path $PSScriptRoot ".env"))) {
    $text = Get-Content (Join-Path $PSScriptRoot ".env.example") -Raw
    $text = $text -replace "(?m)^SENTINEL_UI_TOKEN=", "SENTINEL_UI_TOKEN=$(New-Secret)"
    $text = $text -replace "(?m)^SANDBOX_TOKEN=", "SANDBOX_TOKEN=$(New-Secret)"
    [IO.File]::WriteAllText((Join-Path $PSScriptRoot ".env"), $text)
    Write-Host "Created .env with random local tokens."
}

for ($attempt = 1; $attempt -le 3; $attempt++) {
    $problems = Get-ConfigProblems
    if ($problems.Count -eq 0) { break }
    Write-Host ""
    Write-Host "Mini-Muse .env needs attention:"
    $problems | ForEach-Object { Write-Host " - $_" }
    if ($attempt -eq 3) {
        throw "Fix .env, then run start.ps1 again."
    }
    Write-Host "Opening .env in Notepad. Add the missing value, save, close Notepad."
    Start-Process notepad (Join-Path $PSScriptRoot ".env")
    Read-Host "Press Enter after you have saved .env" | Out-Null
}

# Docker writes progress to stderr, which must not abort the script.
$ErrorActionPreference = "Continue"
docker info *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Docker Desktop is not running. Start Docker Desktop, wait until it is ready, then run start.ps1 again."
}
docker compose version *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Docker Compose is not available. Update Docker Desktop, then run start.ps1 again."
}

docker compose up --build -d
if ($LASTEXITCODE -ne 0) {
    Write-Host ""
    docker compose ps
    docker compose logs --tail=200
    throw "docker compose failed. The container status and last logs are above."
}

$settings = Get-EnvSettings
$port = "8080"
if ($settings.ContainsKey("UI_PORT") -and $settings["UI_PORT"]) {
    $port = $settings["UI_PORT"]
}
$url = "http://127.0.0.1:$port"
$ready = $false
for ($second = 0; $second -lt 120; $second++) {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 2
        if ($response.StatusCode -eq 200) {
            $ready = $true
            break
        }
    } catch {
        Start-Sleep -Seconds 1
    }
}

if (-not $ready) {
    Write-Host ""
    docker compose ps
    docker compose logs --tail=200
    throw "Mini-Muse did not become ready at $url within 120 seconds. The last logs are above."
}

Write-Host ""
Write-Host "Mini-Muse is ready: $url"
Write-Host "Sign in with this SENTINEL_UI_TOKEN:"
Write-Host $settings["SENTINEL_UI_TOKEN"]
Start-Process $url
