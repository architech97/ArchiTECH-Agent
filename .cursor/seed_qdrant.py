#!/usr/bin/env python3
"""Seed a small DEV `architech_nodes` collection so the RAG stack runs end-to-end.

This is NOT the proprietary Memory-RAG brain (that ~14k-point Qdrant snapshot is
transferred out-of-band, per SETUP.md). It is a tiny, self-contained set of BIM/Revit
notes embedded with the real `nomic-embed-text` (768-dim) so that `agent.py review`
and `agent.py ask` exercise the exact embed -> Qdrant search -> generate code path in
a fresh Cloud Agent environment. Pure stdlib; idempotent (safe to re-run).

Endpoints follow the same env vars the agent uses:
    ARCHITECH_OLLAMA     (default http://localhost:11434)
    ARCHITECH_QDRANT     (default http://127.0.0.1:6335)
    ARCHITECH_COLLECTION (default architech_nodes)
"""
import json
import os
import sys
import urllib.request

OLLAMA = os.environ.get("ARCHITECH_OLLAMA", "http://localhost:11434")
QDRANT = os.environ.get("ARCHITECH_QDRANT", "http://127.0.0.1:6335")
COLLECTION = os.environ.get("ARCHITECH_COLLECTION", "architech_nodes")
EMBEDDER = os.environ.get("ARCHITECH_EMBEDDER", "nomic-embed-text")

# Small, generic dev knowledge — enough to make retrieval meaningful, nothing proprietary.
NOTES = [
    ("Model QA / health report in Revit",
     "To run a model health or QA report in Revit, open the ArchiTECH Command Center and "
     "trigger revit_query with a QA scope. It aggregates warnings, unplaced rooms, "
     "duplicate marks, and model integrity checks into a single report for the active model."),
    ("Revit MCP connector",
     "The Revit MCP connector runs on port 1997 and bridges the local agent to the live "
     "Revit session. When Revit is closed the port is down; open Revit and toggle the "
     "ArchiTECH switch to exercise the in-Revit agent and live element queries."),
    ("ISO 19650 information management",
     "ISO 19650 defines the information management process for BIM using a Common Data "
     "Environment (CDE). Deliverables move through work-in-progress, shared, published, and "
     "archived states, governed by the BIM Execution Plan (BEP) and exchange information "
     "requirements (EIR)."),
    ("Level of Development (LOD)",
     "Level of Development (LOD 100-500) describes how reliable a Revit element's geometry "
     "and data are at a project stage: LOD 100 conceptual, LOD 200 approximate, LOD 300 "
     "precise design, LOD 350 with interfaces, LOD 400 fabrication, LOD 500 as-built."),
    ("Memory-RAG vault and Knowledge Brain",
     "The ArchiTECH Memory-RAG vault holds the .md notes that the Knowledge Brain compiles "
     "and embeds into the Qdrant architech_nodes collection with nomic-embed-text. The daily "
     "learn loop converts each /ask learning into a note so tomorrow's answers retrieve today's."),
    ("Worksharing and central models",
     "Revit worksharing uses a central model with local copies. Users sync-with-central to "
     "publish changes and reload others' work. Worksets group elements for control and "
     "visibility; borrowing elements avoids full workset ownership conflicts."),
]


def _req(method, url, payload=None, timeout=60):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def embed(text):
    resp = _req("POST", f"{OLLAMA}/api/embeddings",
                {"model": EMBEDDER, "prompt": text, "options": {"num_gpu": 0}}, timeout=60)
    vec = resp.get("embedding") or []
    if not vec:
        raise SystemExit(f"embedder {EMBEDDER} returned no vector — is Ollama up with it pulled?")
    return vec


def main():
    dim = len(embed("dimension probe"))
    print(f"embedder {EMBEDDER} dim={dim}")

    # (Re)create the collection with the correct vector size / distance. Idempotent.
    _req("PUT", f"{QDRANT}/collections/{COLLECTION}",
         {"vectors": {"size": dim, "distance": "Cosine"}}, timeout=30)
    print(f"collection {COLLECTION} ready ({dim}-dim, Cosine)")

    points = []
    for i, (title, text) in enumerate(NOTES, 1):
        points.append({"id": i, "vector": embed(f"{title}\n{text}"),
                       "payload": {"title": title, "text": text}})
    _req("PUT", f"{QDRANT}/collections/{COLLECTION}/points?wait=true",
         {"points": points}, timeout=60)

    info = _req("GET", f"{QDRANT}/collections/{COLLECTION}", timeout=15).get("result", {})
    print(f"seeded {len(points)} points -> points_count={info.get('points_count')} "
          f"status={info.get('status')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
