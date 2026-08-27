#!/usr/bin/env bash
# ArchiTECH Agent — Cloud Agent environment start (per-boot service startup).
#
# Launches the two background services the agent talks to and reconciles the RAG
# collection, then returns. Idempotent: detects already-running services, avoids
# duplicate processes, and fails clearly if a service never becomes ready.
#
#   * Ollama   -> http://localhost:11434   (LLM + embedder)
#   * Qdrant   -> http://127.0.0.1:6335    (vector DB, collection architech_nodes)
#
# The seeded architech_nodes collection here is a small DEV set (see seed_qdrant.py),
# NOT the proprietary ~14k-point Memory-RAG brain (transferred out-of-band per SETUP.md).
set -euo pipefail

BIN_DIR="$HOME/.local/bin"
STATE_HOME="$HOME/.architech"
LOG_DIR="$STATE_HOME/logs"
QDRANT_STORAGE="$STATE_HOME/qdrant"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="$BIN_DIR:$PATH"

ARCHITECH_QDRANT="${ARCHITECH_QDRANT:-http://127.0.0.1:6335}"
QDRANT_PORT="${ARCHITECH_QDRANT##*:}"
ARCHITECH_COLLECTION="${ARCHITECH_COLLECTION:-architech_nodes}"

mkdir -p "$LOG_DIR" "$QDRANT_STORAGE/storage" "$QDRANT_STORAGE/snapshots"
log() { echo ">>> $*"; }

wait_ready() {  # <url> <name>
  for _ in $(seq 1 60); do
    curl -fsS "$1" >/dev/null 2>&1 && return 0
    sleep 1
  done
  echo "ERROR: $2 not ready at $1 after 60s" >&2
  return 1
}

# --- Ollama -------------------------------------------------------------------------
if curl -fsS http://localhost:11434/api/tags >/dev/null 2>&1; then
  log "ollama already running"
else
  log "starting ollama serve"
  nohup ollama serve >"$LOG_DIR/ollama.log" 2>&1 &
fi
wait_ready "http://localhost:11434/api/tags" "ollama"

# --- Qdrant -------------------------------------------------------------------------
if curl -fsS "${ARCHITECH_QDRANT}/" >/dev/null 2>&1; then
  log "qdrant already running on :${QDRANT_PORT}"
else
  log "starting qdrant on :${QDRANT_PORT} (storage: $QDRANT_STORAGE)"
  # Run from the storage dir so qdrant's .qdrant-initialized marker lands there, not in the repo.
  ( cd "$QDRANT_STORAGE" && \
    QDRANT__SERVICE__HTTP_PORT="$QDRANT_PORT" \
    QDRANT__STORAGE__STORAGE_PATH="$QDRANT_STORAGE/storage" \
    QDRANT__STORAGE__SNAPSHOTS_PATH="$QDRANT_STORAGE/snapshots" \
      nohup "$BIN_DIR/qdrant" >"$LOG_DIR/qdrant.log" 2>&1 & )
fi
wait_ready "${ARCHITECH_QDRANT}/" "qdrant"

# --- Seed the DEV RAG collection if missing/empty (idempotent) ----------------------
info_json="$(curl -fsS "${ARCHITECH_QDRANT}/collections/${ARCHITECH_COLLECTION}" 2>/dev/null || true)"
count="$(printf '%s' "$info_json" | python3 -c 'import sys, json
try:
    d = json.load(sys.stdin)
    print(int((d.get("result") or {}).get("points_count") or 0))
except Exception:
    print(0)' 2>/dev/null || echo 0)"
if [ "${count:-0}" -gt 0 ]; then
  log "collection ${ARCHITECH_COLLECTION} present (${count} points)"
else
  log "seeding dev collection ${ARCHITECH_COLLECTION}"
  python3 "$REPO_ROOT/.cursor/seed_qdrant.py"
fi

log "start complete — ollama + qdrant up, ${ARCHITECH_COLLECTION} ready"
