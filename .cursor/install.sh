#!/usr/bin/env bash
# ArchiTECH Agent — Cloud Agent environment install (durable setup).
#
# Stands up the CORE-tier dependency stack the pure-stdlib agent orchestrates:
#   * Ollama runtime + the real `nomic-embed-text` embedder (768-dim, the exact one
#     the architech_nodes collection is built with).
#   * A CPU-friendly stand-in for the proprietary `architech-agent` model. The committed
#     recipe is FROM qwen3.5:9b (~6.6 GB, GPU) and is transferred out-of-band per SETUP.md;
#     here we build `architech-agent` from the SAME Modelfile (system prompt, template,
#     params) but on a small qwen3 base so the exact model name/behaviour exists on CPU.
#   * The Qdrant vector DB binary (services + seed run in start.sh).
#
# Idempotent and non-interactive: safe to re-run. Heavy, durable work (packages, model
# pulls, model build) lives here; per-boot service startup + seeding live in start.sh.
set -euo pipefail

ARCHITECH_DEV_BASE="${ARCHITECH_DEV_BASE:-qwen3:1.7b}"   # CPU-friendly stand-in base
ARCHITECH_MODEL="${ARCHITECH_MODEL:-architech-agent}"
QDRANT_VERSION="${QDRANT_VERSION:-v1.19.0}"
BIN_DIR="$HOME/.local/bin"
STATE_HOME="$HOME/.architech"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

mkdir -p "$BIN_DIR" "$STATE_HOME"
export PATH="$BIN_DIR:$PATH"

log() { echo ">>> $*"; }

# --- 1. System packages: zstd (ollama install needs it), curl, tar ------------------
if ! command -v zstd >/dev/null 2>&1; then
  log "installing zstd (+curl,tar) via apt"
  sudo apt-get update -qq
  sudo apt-get install -y -qq zstd curl tar
fi

# --- 2. Ollama runtime --------------------------------------------------------------
if ! command -v ollama >/dev/null 2>&1; then
  log "installing Ollama"
  curl -fsSL https://ollama.com/install.sh | sh
fi
log "ollama: $(ollama --version 2>/dev/null | head -1 || echo unknown)"

# --- 3. Qdrant binary ---------------------------------------------------------------
if [ ! -x "$BIN_DIR/qdrant" ]; then
  log "downloading Qdrant $QDRANT_VERSION"
  url="https://github.com/qdrant/qdrant/releases/download/${QDRANT_VERSION}/qdrant-x86_64-unknown-linux-musl.tar.gz"
  curl -fsSL -o /tmp/qdrant.tar.gz "$url"
  tar -xzf /tmp/qdrant.tar.gz -C /tmp qdrant
  mv -f /tmp/qdrant "$BIN_DIR/qdrant"
  chmod +x "$BIN_DIR/qdrant"
fi
log "qdrant: $("$BIN_DIR/qdrant" --version 2>/dev/null || echo unknown)"

# --- 4. Start Ollama temporarily to pull/build models -------------------------------
# (Models persist to ~/.ollama and are captured in the environment snapshot; this
#  temporary server is only needed for the pull/create during install.)
_started_ollama=""
if ! curl -fsS http://localhost:11434/api/tags >/dev/null 2>&1; then
  log "starting temporary ollama serve for model setup"
  nohup ollama serve >"$STATE_HOME/ollama-install.log" 2>&1 &
  _started_ollama=$!
  for _ in $(seq 1 60); do
    curl -fsS http://localhost:11434/api/tags >/dev/null 2>&1 && break
    sleep 1
  done
fi

have_model() { ollama list 2>/dev/null | awk '{print $1}' | grep -qx "$1"; }

log "pulling embedder nomic-embed-text"
have_model "nomic-embed-text:latest" || ollama pull nomic-embed-text

log "pulling stand-in base $ARCHITECH_DEV_BASE"
have_model "${ARCHITECH_DEV_BASE}" || ollama pull "$ARCHITECH_DEV_BASE"

log "building $ARCHITECH_MODEL from committed Modelfile (FROM -> $ARCHITECH_DEV_BASE)"
sed "s|^FROM .*|FROM ${ARCHITECH_DEV_BASE}|" \
  "$REPO_ROOT/model/Modelfile.architech-agent" > "$STATE_HOME/Modelfile.dev"
ollama create "$ARCHITECH_MODEL" -f "$STATE_HOME/Modelfile.dev"

# --- 5. Stop the temporary Ollama so start.sh owns the live services -----------------
model_count="$(ollama list 2>/dev/null | tail -n +2 | grep -c . || true)"
if [ -n "$_started_ollama" ]; then
  log "stopping temporary ollama serve (pid $_started_ollama)"
  kill "$_started_ollama" 2>/dev/null || true
  wait "$_started_ollama" 2>/dev/null || true
fi

log "install complete — models present: ${model_count:-unknown} (expect 3: nomic-embed-text, ${ARCHITECH_DEV_BASE}, ${ARCHITECH_MODEL})"
