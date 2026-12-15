# One command to run everything locally on CPU (Windows): creates .env with random secrets on first run.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
if (-not (Test-Path .env)) {
  function New-Key { $b = New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); [Convert]::ToBase64String($b) }
  $lines = Get-Content .env.example | ForEach-Object {
    if ($_ -match '^VT_JWT_SECRET=') { "VT_JWT_SECRET=$(New-Key)" }
    elseif ($_ -match '^VT_MASTER_KEY=') { "VT_MASTER_KEY=$(New-Key)" }
    elseif ($_ -match '^VT_WORKER_TOKEN=') { "VT_WORKER_TOKEN=$(New-Key)" }
    else { $_ }
  }
  [IO.File]::WriteAllLines((Join-Path (Get-Location) ".env"), $lines)
  Write-Host "Created .env (add GROQ_API_KEY there for faster answers; it works without one)."
}
docker compose up -d --build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "Starting. First run downloads the voice and language models; open http://localhost:3000"
