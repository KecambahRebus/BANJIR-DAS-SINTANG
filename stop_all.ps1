# ============================================================================
# SIGAP KAPUAS - hentikan API & node demo
# ============================================================================
param([int]$Port = 8090)

$ErrorActionPreference = "SilentlyContinue"
Set-Location $PSScriptRoot

Write-Host "Menghentikan node SIMULASI..." -ForegroundColor Yellow
Get-CimInstance Win32_Process |
    Where-Object { $_.CommandLine -like "*src.edge.node*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

Write-Host "Menghentikan API (port $Port)..." -ForegroundColor Yellow
$conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($conn) {
    $conn | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }
} else {
    Get-CimInstance Win32_Process |
        Where-Object { $_.CommandLine -like "*src.api.main*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
}

Write-Host "Selesai." -ForegroundColor Green
