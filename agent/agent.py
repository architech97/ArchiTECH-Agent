"""ArchiTECH Agent — one command-line entry point for the local offline agent.

    python agent.py review          # system + BIM-workflow self-review (healthcheck)
    python agent.py learn           # run the daily RAG self-improvement loop now
    python agent.py status          # last learning run + quick liveness
    python agent.py ask "question"  # offline, RAG-grounded answer from architech-agent

`ask` is the whole stack in one call: embed (nomic-embed-text) -> retrieve from Qdrant
architech_nodes -> generate with the architech-agent Ollama model (think:false),
grounded on the retrieved vault notes. Fully local, no internet.

Endpoints are env-overridable so this runs unchanged on any machine:
    ARCHITECH_OLLAMA     (default http://localhost:11434)
    ARCHITECH_QDRANT     (default http://127.0.0.1:6335)
    ARCHITECH_COLLECTION (default architech_nodes)
    ARCHITECH_MODEL      (default architech-agent)
"""
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
OLLAMA = os.environ.get("ARCHITECH_OLLAMA", "http://localhost:11434")
QDRANT = os.environ.get("ARCHITECH_QDRANT", "http://127.0.0.1:6335")  # 127.0.0.1 not localhost: Qdrant is IPv4-only; localhost adds ~2s IPv6 delay
COLLECTION = os.environ.get("ARCHITECH_COLLECTION", "architech_nodes")
AGENT_MODEL = os.environ.get("ARCHITECH_MODEL", "architech-agent")


def _post(url, payload, timeout=120):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _rag_context(question, limit=5):
    """Embed -> Qdrant top-k -> compact grounding block + citations (runner-compatible)."""
    emb = _post(f"{OLLAMA}/api/embeddings",
                {"model": "nomic-embed-text", "prompt": question,
                 "options": {"num_gpu": 0}}, timeout=30)
    vec = emb.get("embedding") or []
    if not vec:
        return "", []
    hits = _post(f"{QDRANT}/collections/{COLLECTION}/points/search",
                 {"vector": vec, "limit": limit, "with_payload": True},
                 timeout=12).get("result", [])
    ctx, cites = "", []
    for i, h in enumerate(hits, 1):
        p = h.get("payload", {}) or {}
        title = p.get("title") or p.get("note_title") or f"Source {i}"
        body = (p.get("text") or p.get("content") or "")[:700]
        ctx += f"[{i}] {title}: {body}\n"
        cites.append({"n": i, "title": title, "score": round(h.get("score", 0), 3)})
    if ctx:
        ctx = ("MEMORY RAG (ArchiTECH vault — ground your answer on these notes, prefer "
               "them over general knowledge for ArchiTECH-specific facts):\n" + ctx)
    return ctx, cites


def cmd_ask(question):
    ctx, cites = _rag_context(question)
    user = (ctx + "\n\nQuestion: " + question) if ctx else question
    resp = _post(f"{OLLAMA}/api/chat", {
        "model": AGENT_MODEL,
        "messages": [{"role": "user", "content": user}],
        "stream": False, "think": False,
        "options": {"temperature": 0.2, "num_ctx": 8192},
    }, timeout=180)
    answer = (resp.get("message") or {}).get("content", "").strip()
    print(answer or "(empty response — is architech-agent installed and think:false honored?)")
    if cites:
        print("\n— grounded on: " + ", ".join(f"[{c['n']}] {c['title']} ({c['score']})" for c in cites))
    return 0


def _run(script, *args):
    return subprocess.call([sys.executable, str(HERE / script), *args])


def cmd_status():
    state = HERE / "state" / "self_improve.json"
    if state.exists():
        st = json.loads(state.read_text(encoding="utf-8"))
        print(f"Last learning run : {st.get('last_run')}")
        print(f"Index notes       : {st.get('index_notes')}")
        print(f"Qdrant points     : {st.get('points_before')} -> {st.get('points_after')} "
              f"(delta {st.get('delta')})")
        print(f"Learnings ingested: {st.get('learnings_converted')}")
    else:
        print("Learning loop has not run yet. Run:  python agent.py learn")
    return 0


USAGE = "usage: python agent.py {review|learn|status|ask <question>}"

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(USAGE); sys.exit(2)
    cmd = sys.argv[1]
    if cmd == "review":
        sys.exit(_run("self_review/healthcheck.py", *sys.argv[2:]))
    elif cmd == "learn":
        sys.exit(_run("self_improve/ingest_daily.py"))
    elif cmd == "status":
        sys.exit(cmd_status())
    elif cmd == "ask":
        if len(sys.argv) < 3:
            print('usage: python agent.py ask "your question"'); sys.exit(2)
        sys.exit(cmd_ask(" ".join(sys.argv[2:])))
    else:
        print(USAGE); sys.exit(2)
