<#
  ArchiTECH Agent — one-shot new-machine bootstrap (Core tier: ask + review).
  Idempotent: safe to re-run. Does NOT touch any existing ArchiTECH install.

  Usage:
    .\bootstrap\setup.ps1                         # pull embedder, create model, run review
    .\bootstrap\setup.ps1 -Snapshot .\artifacts\architech_nodes-2026....snapshot   # + restore Qdrant
#>
[CmdletBinding()]
param(
  [string]$Snapshot = "",
  [string]$Qdrant   = $env:ARCHITECH_QDRANT,
  [string]$Collection = $(if ($env:ARCHITECH_COLLECTION) { $env:ARCHITECH_COLLECTION } else { "architech_nodes" })
)
$ErrorActionPreference = "Stop"
if (-not $Qdrant) { $Qdrant = "http://127.0.0.1:6335" }
$Root = Split-Path -Parent $PSScriptRoot   # repo root

function Have($cmd) { [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }

Write-Host "== ArchiTECH Agent bootstrap ==" -ForegroundColor Cyan

if (-not (Have "ollama")) { throw "Ollama not found. Install from https://ollama.com and re-run." }
if (-not (Have "python")) { throw "Python not found on PATH." }

Write-Host "-> pulling embedder (nomic-embed-text)..."
ollama pull nomic-embed-text

$tags = (ollama list) -join "`n"
if ($tags -notmatch "qwen3\.5:9b") {
  Write-Warning "Base model qwen3.5:9b not present. Pull it (ollama pull qwen3.5:9b) or transfer it, then re-run. See SETUP.md."
} else {
  Write-Host "-> building architech-agent from Modelfile..."
  ollama create architech-agent -f (Join-Path $Root "model\Modelfile.architech-agent")
}

if ($Snapshot) {
  Write-Host "-> restoring Qdrant snapshot..."
  & (Join-Path $Root "tools\import-brain.ps1") -Snapshot $Snapshot -Qdrant $Qdrant -Collection $Collection
}

Write-Host "-> running self-review..." -ForegroundColor Cyan
python (Join-Path $Root "agent\agent.py") review
