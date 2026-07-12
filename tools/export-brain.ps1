<#
  ArchiTECH Agent — export the "brain" for transfer to another machine.
  Produces (into .\artifacts, git-ignored):
    1. a Qdrant snapshot of the collection (the vectors = the knowledge)
    2. (optional) a zip of the source vault (only needed for the `learn` tier)

  The MODEL is not exported here (weights are large/opaque): rebuild it on the target with
  `ollama create` from model\Modelfile.architech-agent, after making qwen3.5:9b available
  there (ollama pull, private registry push/pull, or copying ~/.ollama/models). See SETUP.md.

  Run this on the SOURCE machine while Qdrant is up on :6335.
#>
[CmdletBinding()]
param(
  [string]$Qdrant     = $(if ($env:ARCHITECH_QDRANT) { $env:ARCHITECH_QDRANT } else { "http://127.0.0.1:6335" }),
  [string]$Collection = $(if ($env:ARCHITECH_COLLECTION) { $env:ARCHITECH_COLLECTION } else { "architech_nodes" }),
  [string]$VaultRoot  = $env:ARCHITECH_VAULT_ROOT,
  [switch]$IncludeVault
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Art  = Join-Path $Root "artifacts"
New-Item -ItemType Directory -Force -Path $Art | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"

Write-Host "== export-brain :: collection '$Collection' from $Qdrant ==" -ForegroundColor Cyan

# 1. Ask Qdrant to snapshot the collection, then download it.
$snap = Invoke-RestMethod -Method Post -Uri "$Qdrant/collections/$Collection/snapshots"
$name = $snap.result.name
if (-not $name) { throw "Qdrant did not return a snapshot name. Is the collection '$Collection' present?" }
$out = Join-Path $Art "$Collection-$stamp.snapshot"
Invoke-WebRequest -Uri "$Qdrant/collections/$Collection/snapshots/$name" -OutFile $out
$mb = [math]::Round((Get-Item $out).Length / 1MB, 1)
Write-Host "   -> $out  ($mb MB)" -ForegroundColor Green

# 2. Optional: zip the vault for the learn tier.
if ($IncludeVault) {
  if (-not $VaultRoot) { throw "Set ARCHITECH_VAULT_ROOT or pass -VaultRoot to include the vault." }
  $zip = Join-Path $Art "vault-$stamp.zip"
  Write-Host "   zipping vault (this can be large)..."
  Compress-Archive -Path $VaultRoot -DestinationPath $zip -Force
  Write-Host "   -> $zip" -ForegroundColor Green
}

Write-Host "Done. Transfer the artifacts\ folder to the target machine, then run import-brain.ps1." -ForegroundColor Cyan
