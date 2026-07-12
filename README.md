# ArchiTECH Agent — local, offline, self-improving

The unified **local** AI for the ArchiTECH Command Center + Revit MCP Connector.
One identity (`architech-agent` on Ollama), grounded on a Memory-RAG vault, that
**answers, reviews the system, and learns every day** — fully offline, no internet.

```
python agent/agent.py review          # end-to-end system self-review (health harness)
python agent/agent.py ask "How do I run a model QA report in Revit?"   # offline RAG answer
python agent/agent.py status          # last learning run + summary
python agent/agent.py learn           # run the daily RAG self-improvement loop now
```

---

## What the agent actually is (and why "portable" has two tiers)

The agent is a **thin RAG orchestrator** (~200 lines of stdlib Python). Its intelligence
lives in four artifacts — and only one of them fits in git:

| # | Artifact | What it is | Ships how |
|---|----------|-----------|-----------|
| 1 | **Model** | `architech-agent` on Ollama, built from `model/Modelfile.architech-agent` on top of `qwen3.5:9b` (~6.6 GB) + `nomic-embed-text` embedder | Rebuilt from the Modelfile recipe (`ollama create`) — base model pulled or transferred |
| 2 | **Vector DB** | Qdrant collection `architech_nodes` (~14k points) — *the actual knowledge* | Qdrant **snapshot** (out-of-band; see `tools/`) |
| 3 | **Source vault** | The `.md` notes the vectors are built from (`Revit MCP - Memory`, …) | Zipped (out-of-band) — only needed for the `learn` tier |
| 4 | **Code** | this repo | git |

Because of that split there are **two capability tiers**:

- **Core tier — `ask` + `review`** needs only: Ollama + the `architech-agent` model +
  `nomic-embed-text` + Qdrant with the `architech_nodes` collection restored. **Fully
  portable via this repo + one Qdrant snapshot.**
- **Learn tier — `learn`** additionally needs the **Knowledge Brain pipeline** (Phase1
  `compile.py` + Phase2 `load_vectors.py`) and the **source vault** present on the
  machine. Heavier; documented in `SETUP.md`.

> **This repo is private and contains no secrets or personal data.** The heavy brain
> artifacts (model weights, Qdrant snapshot, vault) are **never committed** — they are
> produced by `tools/export-brain.ps1` and transferred out-of-band (release asset, USB,
> private registry). See `.gitignore`.

---

## Everything is env-configurable

Nothing is hardcoded to one machine. Copy `.env.example` → `.env` (or set real env vars):

| Var | Default | Used by |
|-----|---------|---------|
| `ARCHITECH_OLLAMA` | `http://localhost:11434` | core |
| `ARCHITECH_QDRANT` | `http://127.0.0.1:6335` | core |
| `ARCHITECH_COLLECTION` | `architech_nodes` | core |
| `ARCHITECH_MODEL` | `architech-agent` | core |
| `ARCHITECH_RUNNER` / `ARCHITECH_REVIT_PORT` | `:8801` / `1997` | review (optional) |
| `ARCHITECH_VAULT_ROOT` / `ARCHITECH_KB_DIR` / `ARCHITECH_KB_PY` | — | learn |

---

## How "learns every day" works

Retrieval-augmented learning — cheap, reversible, compounding (not nightly weight surgery):

1. Every `/ask` writes a `learning_*.json`.
2. `agent/self_improve/ingest_daily.py` converts those to `.md` — *the fix that made the
   loop real; the compiler only indexes `.md`* — then runs the Knowledge Brain's
   incremental compile + re-embed against the live Qdrant.
3. Tomorrow's questions retrieve today's learnings. A **safety guard** refuses to ingest
   if a fresh compile yields implausibly few notes (which would otherwise orphan-purge
   the whole collection).

Schedule it nightly with `agent/self_improve/architech-learn.cmd` (see `SETUP.md`).

## Layout
```
ArchiTECH-Agent/
  agent/
    agent.py                     # single CLI entry point
    self_review/healthcheck.py   # runnable system/BIM self-review
    self_improve/
      ingest_daily.py            # daily RAG learning loop (guarded)
      notebooklm_feeder.py       # pull external knowledge into the vault
      architech-learn.cmd        # Scheduled-Task wrapper
  model/Modelfile.architech-agent  # the model recipe (rebuild with `ollama create`)
  bootstrap/setup.ps1            # one-shot new-machine bootstrap
  tools/export-brain.ps1         # snapshot Qdrant + zip vault  → artifacts to transfer
  tools/import-brain.ps1         # restore snapshot on the new machine
  .env.example  .gitignore  SETUP.md
```

See **[SETUP.md](SETUP.md)** for standing the whole thing up on a fresh machine.
