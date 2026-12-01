param(
    [ValidateRange(1024, 65535)]
    [int]$Port = 8001
)

$ErrorActionPreference = 'Stop'
$workspaceRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $workspaceRoot
$envFile = Join-Path $workspaceRoot '.env'
$python = Join-Path $workspaceRoot '.venv-web\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) { throw 'Copy .env.example to .env and fill the required server settings.' }
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Create .venv-web and install requirements-web.txt first.' }

$names = @(
    'CAMPAIGN_PERSISTENCE_BACKEND', 'SUPABASE_URL', 'SUPABASE_PUBLISHABLE_KEY',
    'SUPABASE_SERVICE_ROLE_KEY', 'CAMPAIGN_AUTH_ISSUER', 'CAMPAIGN_AUTH_ALGORITHM',
    'CAMPAIGN_AUTH_JWKS_JSON', 'CAMPAIGN_AUTH_HS256_SECRET',
    'CAMPAIGN_LIVE_ENABLED', 'CAMPAIGN_LIVE_GATES_ACCEPTED'
)
foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name, $null, 'Process') }
foreach ($line in Get-Content -LiteralPath $envFile) {
    if ($line -match '^\s*([^#=\s]+)=(.*)$') {
        $name = $Matches[1].Trim()
        if ($names -contains $name) {
            $value = $Matches[2].Trim().Trim('"').Trim("'")
            [Environment]::SetEnvironmentVariable($name, $value, 'Process')
        }
    }
}

if ($env:CAMPAIGN_PERSISTENCE_BACKEND -ne 'supabase') { throw 'CAMPAIGN_PERSISTENCE_BACKEND must be supabase.' }
foreach ($name in @('SUPABASE_URL','SUPABASE_PUBLISHABLE_KEY','SUPABASE_SERVICE_ROLE_KEY','CAMPAIGN_AUTH_ISSUER')) {
    if (-not [Environment]::GetEnvironmentVariable($name, 'Process')) { throw "Required setting is missing: $name" }
}
if ($env:CAMPAIGN_AUTH_ALGORITHM -notin @('ES256','RS256','HS256')) { throw 'Choose the active Supabase Auth algorithm in CAMPAIGN_AUTH_ALGORITHM.' }
if ($env:CAMPAIGN_LIVE_ENABLED -ne '0' -or $env:CAMPAIGN_LIVE_GATES_ACCEPTED -ne '0') {
    throw 'Both live-generation flags must be 0 for this submission runtime.'
}

$portProbe = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $Port)
$portProbe.Server.ExclusiveAddressUse = $true
try { $portProbe.Start() }
catch { throw "Port $Port is unavailable on 127.0.0.1; no process was terminated." }
finally { $portProbe.Stop() }

Write-Host "Starting FastAPI on 127.0.0.1:$Port with live generation disabled. No setting values are printed."
& $python -B -m uvicorn backend.api:app --host 127.0.0.1 --port $Port
exit $LASTEXITCODE
