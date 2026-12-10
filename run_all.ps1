# ============================================================================
# SIGAP KAPUAS - peluncur demo satu perintah (Windows / PowerShell)
# ============================================================================
# Menyalakan API (sekaligus broker MQTT), menunggu sehat, menjalankan node
# SIMULASI, lalu membuka dashboard di browser.
#
# Pakai:
#   .\run_all.ps1                      # normal, node berjalan terus
#   .\run_all.ps1 -NoNode              # hanya API + dashboard
#   .\run_all.ps1 -Scenario event -Interval 2
#   .\run_all.ps1 -NodeSeconds 120     # node berhenti otomatis setelah 2 menit
# ============================================================================
param(
    [switch]$NoNode,
    [string]$Scenario = "normal",
    [double]$Interval = 3,
    [int]$NodeSeconds = 0,
    [int]$Port = 8090
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
$env:API_PORT = "$Port"
$Base = "http://127.0.0.1:$Port"

function Test-Api {
    try {
        $r = Invoke-RestMethod -Uri "$Base/api/health" -TimeoutSec 3
        return $r.ok -eq $true
    } catch { return $false }
}

Write-Host "=== SIGAP KAPUAS - Demo Launcher ===" -ForegroundColor Cyan
Write-Host "Dashboard : $Base" -ForegroundColor Green
Write-Host "Broker    : 127.0.0.1:18830 (dimiliki API)" -ForegroundColor DarkGray

# --- API (sekaligus broker) -------------------------------------------------
if (Test-Api) {
    Write-Host "API sudah berjalan; memakai yang ada." -ForegroundColor Yellow
} else {
    Write-Host "Menyalakan API..." -ForegroundColor Yellow
    $api = Start-Process python -ArgumentList "-m", "src.api.main" `
        -WorkingDirectory $PSScriptRoot -PassThru -WindowStyle Minimized
    $ok = $false
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep -Milliseconds 750
        if (Test-Api) { $ok = $true; break }
    }
    if (-not $ok) {
        Write-Host "API gagal sehat. Cek port $Port / log." -ForegroundColor Red
        exit 1
    }
    Write-Host "API sehat (pid $($api.Id))." -ForegroundColor Green
}

# --- Node SIMULASI ----------------------------------------------------------
if (-not $NoNode) {
    $args = @("-m", "src.edge.node", "--all", "--scenario", $Scenario,
              "--interval", "$Interval")
    if ($NodeSeconds -gt 0) {
        $ticks = [int][Math]::Ceiling($NodeSeconds / $Interval)
        $args += @("--ticks", "$ticks")
    }
    Write-Host "Menjalankan node SIMULASI (scenario=$Scenario, interval=${Interval}s)..." -ForegroundColor Yellow
    Start-Process python -ArgumentList $args -WorkingDirectory $PSScriptRoot `
        -WindowStyle Minimized | Out-Null
}

# --- Buka dashboard ---------------------------------------------------------
Start-Sleep -Seconds 1
Start-Process $Base | Out-Null
Write-Host "Selesai. Tutup jendela ini tidak mematikan API/node." -ForegroundColor Cyan
Write-Host "Untuk menghentikan: .\stop_all.ps1" -ForegroundColor DarkGray
