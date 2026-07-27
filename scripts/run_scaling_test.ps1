<#
.SYNOPSIS
    Runs the k6 scalability load test using the official k6 docker image.
#>

Write-Host "Running k6 scalability test..." -ForegroundColor Yellow

Get-Content loadtest/k6_scaling.js | docker run --rm -i --net=host grafana/k6 run -
