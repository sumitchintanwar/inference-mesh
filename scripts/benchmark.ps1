<#
.SYNOPSIS
    Executes the full local benchmarking campaign for InferenceMesh.
    Generates reproducibility environment data and runs all Go microbenchmarks.

.DESCRIPTION
    This script is designed to capture all environment variables and hardware
    configurations (Sections 9 & 10) to ensure the benchmarks are scientifically
    reproducible by other engineers.

.EXAMPLE
    .\benchmark.ps1
#>

$ErrorActionPreference = "Stop"

$ResultsDir = "benchmarks\results"
if (!(Test-Path $ResultsDir)) {
    New-Item -ItemType Directory -Force -Path $ResultsDir | Out-Null
}

$EnvFile = "$ResultsDir\environment.txt"
$GoBenchFile = "$ResultsDir\go_benchmarks.txt"

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host " INFERENCEMESH BENCHMARK CAMPAIGN" -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

# ---------------------------------------------------------
# SECTION 9 & 10: BENCHMARK ENVIRONMENT
# ---------------------------------------------------------
Write-Host "[1/3] Capturing Hardware & Software Environment..." -ForegroundColor Yellow

$Date = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
"Benchmark Date: $Date" > $EnvFile

"--- Operating System ---" >> $EnvFile
(Get-CimInstance Win32_OperatingSystem).Caption >> $EnvFile

"--- CPU ---" >> $EnvFile
$CPU = Get-CimInstance Win32_Processor
"Model: $($CPU.Name)" >> $EnvFile
"Physical Cores: $($CPU.NumberOfCores)" >> $EnvFile
"Logical Cores: $($CPU.NumberOfLogicalProcessors)" >> $EnvFile

"--- RAM ---" >> $EnvFile
$RAM = Get-CimInstance Win32_ComputerSystem
"Total RAM (GB): $([math]::Round($RAM.TotalPhysicalMemory / 1GB, 2))" >> $EnvFile

"--- Software Versions ---" >> $EnvFile
go version >> $EnvFile 2>&1
docker --version >> $EnvFile 2>&1
docker compose version >> $EnvFile 2>&1

"--- Git Revision ---" >> $EnvFile
git rev-parse HEAD >> $EnvFile 2>&1

Write-Host "Environment captured to $EnvFile." -ForegroundColor Green

# ---------------------------------------------------------
# SECTION 2: GO BENCHMARKS
# ---------------------------------------------------------
Write-Host "[2/3] Executing Go Microbenchmarks..." -ForegroundColor Yellow
Write-Host "This will test Gateway Routing, Middleware Contention, Admission Latency, and gRPC Serialization." -ForegroundColor Gray

# Run all Go benchmarks in the gateway module
Set-Location gateway
go test -bench . -benchmem ./... > "..\$GoBenchFile"
Set-Location ..

Write-Host "Go Benchmarks captured to $GoBenchFile." -ForegroundColor Green

# ---------------------------------------------------------
# SECTION 3: K6 LOAD TESTS (Instructions)
# ---------------------------------------------------------
Write-Host "[3/3] Load Test Instructions" -ForegroundColor Yellow
Write-Host "To execute the End-to-End Load Tests (Section 3 & 4), please start the Docker containers and run k6:" -ForegroundColor Gray
Write-Host "  docker compose -f docker-compose.prod.yml up -d"
Write-Host "  k6 run loadtest/k6_health.js"
Write-Host "  k6 run loadtest/k6_unary.js"
Write-Host "  k6 run loadtest/k6_streaming.js"

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host " CAMPAIGN COMPLETE!" -ForegroundColor Cyan
Write-Host " Results saved to $ResultsDir" -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan
