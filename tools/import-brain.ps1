<#
  ArchiTECH Agent — restore a Qdrant snapshot on the target machine.
  Recreates the collection ('architech_nodes') from the .snapshot produced by export-brain.ps1.

  Run this on the TARGET machine with Qdrant up on :6335.

  Usage:
    .\tools\import-brain.ps1 -Snapshot .\artifacts\architech_nodes-2026....snapshot
#>
[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)][string]$Snapshot,
  [string]$Qdrant     = $(if ($env:ARCHITECH_QDRANT) { $env:ARCHITECH_QDRANT } else { "http://127.0.0.1:6335" }),
  [string]$Collection = $(if ($env:ARCHITECH_COLLECTION) { $env:ARCHITECH_COLLECTION } else { "architech_nodes" })
)
$ErrorActionPreference = "Stop"
if (-not (Test-Path $Snapshot)) { throw "Snapshot not found: $Snapshot" }
$Snapshot = (Resolve-Path $Snapshot).Path

Write-Host "== import-brain :: restoring '$Collection' into $Qdrant ==" -ForegroundColor Cyan

# Upload + recover the snapshot in one call (multipart form to Qdrant's upload endpoint).
$uri = "$Qdrant/collections/$Collection/snapshots/upload?priority=snapshot"
try {
  Invoke-RestMethod -Method Post -Uri $uri -Form @{ snapshot = Get-Item $Snapshot }
} catch {
  Write-Warning "Multipart upload failed ($($_.Exception.Message))."
  Write-Host   "Fallback: copy the snapshot into Qdrant's snapshots dir and recover by location:" -ForegroundColor Yellow
  Write-Host   "  Invoke-RestMethod -Method Put -Uri '$Qdrant/collections/$Collection/snapshots/recover' -ContentType application/json -Body '{""location"":""file:///qdrant/snapshots/$(Split-Path $Snapshot -Leaf)""}'"
  throw
}

# Verify.
$info = Invoke-RestMethod -Uri "$Qdrant/collections/$Collection"
$n = $info.result.points_count
Write-Host "Restored. Collection '$Collection' now has $n points, status=$($info.result.status)." -ForegroundColor Green
