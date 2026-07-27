<#
.SYNOPSIS
    Executes a failure injection (chaos) test against the InferenceMesh worker.
    Measures Gateway retry handling, recovery downtime, and request drop rate.
#>

$ErrorActionPreference = "Continue"

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host " INFERENCEMESH CHAOS TEST" -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

# 1. Start continuous background requests
$Script:RequestsMade = 0
$Script:RequestsFailed = 0
$Script:RecoveredAt = $null

Write-Host "Waiting for Worker to be initially healthy..." -ForegroundColor Yellow
while ($true) {
    try {
        $body = @{ model = "model-1"; prompt = "Hello"; max_tokens = 5 } | ConvertTo-Json
        $resp = Invoke-WebRequest -Uri "http://localhost:8080/api/v1/generate" -Method Post -Headers @{ "Authorization" = "Bearer secret-key-1"; "Content-Type" = "application/json" } -Body $body -TimeoutSec 5 -UseBasicParsing
        if ($resp.StatusCode -eq 200) {
            Write-Host "Worker is healthy. Beginning test..." -ForegroundColor Green
            break
        }
    } catch {}
    Start-Sleep -Seconds 1
}

Write-Host "Starting continuous background requests to Gateway..." -ForegroundColor Yellow

# Start a background job to pump requests
$job = Start-Job {
    $failedCount = 0
    $successCount = 0
    $firstSuccessAfterFailure = $null
    $failureStarted = $false

    for ($i = 0; $i -lt 150; $i++) {
        try {
            $body = @{
                model = "model-1"
                prompt = "Hello"
                max_tokens = 5
            } | ConvertTo-Json

            $response = Invoke-WebRequest -Uri "http://localhost:8080/api/v1/generate" -Method Post -Headers @{ "Authorization" = "Bearer secret-key-1"; "Content-Type" = "application/json" } -Body $body -TimeoutSec 2 -UseBasicParsing
            if ($response.StatusCode -eq 200) {
                $successCount++
                if ($failureStarted -and $null -eq $firstSuccessAfterFailure) {
                    $firstSuccessAfterFailure = Get-Date
                }
            } else {
                $failedCount++
                $failureStarted = $true
            }
        } catch {
            $failedCount++
            $failureStarted = $true
        }
        Start-Sleep -Milliseconds 200
    }
    
    return @{
        Success = $successCount;
        Failed = $failedCount;
        RecoveredAt = $firstSuccessAfterFailure
    }
}

Start-Sleep -Seconds 2

# 2. Inject Failure
Write-Host "INJECTING FAILURE: Killing worker container..." -ForegroundColor Red
$KillTime = Get-Date
# Get worker container ID
$workerId = docker ps -q -f "name=worker-1"
if ($workerId) {
    docker kill $workerId | Out-Null
    Write-Host "Worker killed at $($KillTime.ToString('HH:mm:ss.fff'))" -ForegroundColor Red
    Start-Sleep -Seconds 1
    docker start $workerId | Out-Null
    Write-Host "Worker restarting..." -ForegroundColor Yellow
} else {
    Write-Host "Worker container not found. Is docker compose up?" -ForegroundColor Red
    Stop-Job $job
    exit 1
}

# Wait for Job to finish
Wait-Job $job | Out-Null
$result = Receive-Job $job

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host " CHAOS TEST RESULTS" -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

Write-Host "Total Requests Succeeded: $($result.Success)"
Write-Host "Total Requests Failed: $($result.Failed)"

if ($result.RecoveredAt) {
    $downtime = ($result.RecoveredAt - $KillTime).TotalSeconds
    Write-Host "System Recovered At: $($result.RecoveredAt.ToString('HH:mm:ss.fff'))" -ForegroundColor Green
    Write-Host "Effective Downtime: $downtime seconds" -ForegroundColor Green
} else {
    Write-Host "System did NOT recover during the test window." -ForegroundColor Red
}

Write-Host "==========================================================" -ForegroundColor Cyan
