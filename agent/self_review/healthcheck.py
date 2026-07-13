"""ArchiTECH Agent — self-review / health harness.

The runnable "review our ArchiTECH System + BIM workflow" capability. Pure stdlib
(urllib/json) so it runs in ANY python — no venv required. It exercises every layer
end-to-end, not just port pings:

  * Ollama         — service up AND architech-agent actually GENERATES (with think:false,
                     the qwen3 gotcha; empty output = a real, silent failure).
  * Qdrant RAG     — collection exists, point count, status green.
  * Embedder       — nomic-embed-text returns a real vector (RAG is dead without it).
  * RAG round-trip — embed a BIM question -> search architech_nodes -> got grounded hits.
  * Command Center — runner /health (OPTIONAL; only if you run the Command Center too).
  * Revit MCP      — :1997 (OPTIONAL; down when Revit is closed — reported as info).
  * Learning loop  — self_improve state freshness (is it actually learning?).

Usage:  python healthcheck.py            (human report; exit 1 if a CORE layer is down)
        python healthcheck.py --json     (machine-readable, for the agent/dashboard)

All endpoints are env-overridable (ARCHITECH_OLLAMA / ARCHITECH_QDRANT /
ARCHITECH_COLLECTION / ARCHITECH_MODEL / ARCHITECH_RUNNER / ARCHITECH_REVIT_PORT).
"""
import json
import os
import socket
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

OLLAMA = os.environ.get("ARCHITECH_OLLAMA", "http://localhost:11434")
QDRANT = os.environ.get("ARCHITECH_QDRANT", "http://127.0.0.1:6335")  # 127.0.0.1 not localhost: Qdrant is IPv4-only; localhost adds ~2s IPv6 delay
COLLECTION = os.environ.get("ARCHITECH_COLLECTION", "architech_nodes")
RUNNER = os.environ.get("ARCHITECH_RUNNER", "http://localhost:8801")
REVIT_MCP_PORT = int(os.environ.get("ARCHITECH_REVIT_PORT", "1997"))
AGENT_MODEL = os.environ.get("ARCHITECH_MODEL", "architech-agent")
STATE = Path(__file__).resolve().parent.parent / "state" / "self_improve.json"

results = []  # (layer, ok, core, detail)


def add(layer, ok, core, detail):
    results.append({"layer": layer, "ok": bool(ok), "core": core, "detail": detail})


def _post(url, payload, timeout=60):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _get(url, timeout=10):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode())


def check_ollama_generate():
    try:
        tags = _get(f"{OLLAMA}/api/tags", timeout=8)
        names = [m.get("name", "") for m in tags.get("models", [])]
        if not any(n.startswith(AGENT_MODEL) for n in names):
            add("Ollama agent", False, True, f"{AGENT_MODEL} not installed (have: {len(names)} models)")
            return
        t0 = time.time()
        # think:false is mandatory — qwen3 returns empty content (HTTP 200) otherwise.
        resp = _post(f"{OLLAMA}/api/generate", {
            "model": AGENT_MODEL, "prompt": "Reply with exactly: OK",
            "stream": False, "think": False, "options": {"num_predict": 16},
        }, timeout=120)
        out = (resp.get("response") or "").strip()
        dt = time.time() - t0
        if out:
            add("Ollama agent", True, True, f"generates ('{out[:24]}') in {dt:.1f}s")
        else:
            add("Ollama agent", False, True, "EMPTY response — check think:false / model health")
    except Exception as ex:
        add("Ollama agent", False, True, f"{type(ex).__name__}: {ex}")


def check_qdrant():
    try:
        data = _get(f"{QDRANT}/collections/{COLLECTION}", timeout=8).get("result", {})
        n = data.get("points_count")
        status = data.get("status")
        ok = (status == "green") and bool(n)
        add("Qdrant RAG", ok, True, f"{n} points, status={status}")
    except Exception as ex:
        add("Qdrant RAG", False, True, f"{type(ex).__name__}: {ex}")


def check_embed_and_rag():
    """Embed a real BIM question and confirm we get grounded hits back."""
    try:
        emb = _post(f"{OLLAMA}/api/embeddings", {
            "model": "nomic-embed-text",
            "prompt": "How do I run a model health / QA report in Revit?",
            "options": {"num_gpu": 0}}, timeout=30)
        vec = emb.get("embedding") or []
        if not vec:
            add("Embedder", False, True, "nomic-embed-text returned no vector")
            return
        add("Embedder", True, True, f"nomic-embed-text dim={len(vec)}")
        hits = _post(f"{QDRANT}/collections/{COLLECTION}/points/search",
                     {"vector": vec, "limit": 3, "with_payload": True},
                     timeout=12).get("result", [])
        if hits:
            top = hits[0]
            title = (top.get("payload") or {}).get("title") or (top.get("payload") or {}).get("note_title") or "?"
            add("RAG round-trip", True, True,
                f"{len(hits)} hits, top='{str(title)[:40]}' score={top.get('score'):.2f}")
        else:
            add("RAG round-trip", False, True, "no hits (empty/broken collection?)")
    except Exception as ex:
        add("RAG round-trip", False, True, f"{type(ex).__name__}: {ex}")


def check_runner():
    try:
        # 20s, not 6: /health probes optional down services (voice/notebooklm/revit)
        # server-side, so it can take ~12-15s to answer — 6s false-flagged the runner as down.
        _get(f"{RUNNER}/health", timeout=20)
        add("Command Center runner", True, False, "/health OK")
    except Exception as ex:
        add("Command Center runner", False, False, f"down ({type(ex).__name__}) — optional, only if you run the Command Center")


def check_revit_mcp():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(2)
    try:
        up = s.connect_ex(("127.0.0.1", REVIT_MCP_PORT)) == 0
    finally:
        s.close()
    # Optional: expected down when Revit is closed. Never a hard failure.
    add(f"Revit MCP :{REVIT_MCP_PORT}", up, False,
        "connected" if up else "closed (open Revit + ArchiTECH switch to exercise in-Revit agent)")


def check_learning_state():
    if not STATE.exists():
        add("Learning loop", False, False, "never run — schedule architech-learn.cmd (daily)")
        return
    try:
        st = json.loads(STATE.read_text(encoding="utf-8"))
        last = datetime.fromisoformat(st["last_run"])
        age_h = (datetime.now(timezone.utc) - last).total_seconds() / 3600
        fresh = age_h < 48
        add("Learning loop", fresh, False,
            f"last run {age_h:.0f}h ago, points {st.get('points_before')}->{st.get('points_after')}")
    except Exception as ex:
        add("Learning loop", False, False, f"state unreadable: {ex}")


def main():
    as_json = "--json" in sys.argv
    check_ollama_generate()
    check_qdrant()
    check_embed_and_rag()
    check_runner()
    check_revit_mcp()
    check_learning_state()

    core_ok = all(r["ok"] for r in results if r["core"])
    if as_json:
        print(json.dumps({"ok": core_ok, "checks": results}, indent=2))
        sys.exit(0 if core_ok else 1)

    print("=" * 60)
    print("  ArchiTECH Agent — system self-review")
    print("=" * 60)
    for r in results:
        sym = "OK  " if r["ok"] else ("FAIL" if r["core"] else "----")
        tag = "" if r["core"] else "  (optional)"
        print(f"  [{sym}] {r['layer']:<24}{tag}  {r['detail']}")
    print("-" * 60)
    if core_ok:
        print("  VERDICT: core stack HEALTHY — agent + RAG operational.")
    else:
        down = [r["layer"] for r in results if r["core"] and not r["ok"]]
        print(f"  VERDICT: DEGRADED — core layer(s) down: {', '.join(down)}")
    print("=" * 60)
    sys.exit(0 if core_ok else 1)


if __name__ == "__main__":
    main()
