# SETUP — running ArchiTECH Agent on a new machine

Two tiers. Do **Core** to get `ask` + `review` working. Add **Learn** only if you want the
nightly self-improvement loop.

## Prerequisites

- **Python 3.9+** (the agent core is pure stdlib — no `pip install` needed).
- **[Ollama](https://ollama.com)** installed and running (`ollama --version`).
- **[Qdrant](https://qdrant.tech)** reachable on `:6335` (Docker: `docker run -p 6335:6333 qdrant/qdrant`, or the same `.qdrant/start-qdrant.ps1` you use on the source machine).
- A GPU with ~8 GB VRAM is recommended for the 9B model (CPU works, slower).

---

## Core tier — `ask` + `review`

### 1. Get the model
```powershell
ollama pull nomic-embed-text          # the embedder the collection was built with
ollama pull qwen3.5:9b                 # the base (skip if you transferred it — see note)
ollama create architech-agent -f model/Modelfile.architech-agent
```
> **If `qwen3.5:9b` is not pullable on this machine**, copy the base model over: on the
> source machine `ollama push <your-registry>/qwen3.5:9b` (private registry) and pull it
> here, or copy `~/.ollama/models` blobs across, then re-run `ollama create`.

### 2. Restore the knowledge (Qdrant collection)
On the **source** machine, export once:
```powershell
.\tools\export-brain.ps1              # writes artifacts\architech_nodes-*.snapshot (+ vault zip)
```
Copy `artifacts\` here, then:
```powershell
.\tools\import-brain.ps1 -Snapshot .\artifacts\architech_nodes-<stamp>.snapshot
```

### 3. Configure + verify
```powershell
copy .env.example .env                # edit if your ports/paths differ
python agent\agent.py review          # expect: core stack HEALTHY
python agent\agent.py ask "How do I run a model QA report in Revit?"
```

One-shot: `bootstrap\setup.ps1` does steps 1–3 (pull embedder, create model, optional
import, run review).

---

## Learn tier — nightly self-improvement (optional)

Needs the **Knowledge Brain pipeline** and the **source vault** on this machine.

1. Copy the vault (`ArchiTECH ( Memory RAG )`, incl. `ArchiTECH_Knowledge_Brain\`) over —
   or unzip the one `export-brain.ps1` produced.
2. Recreate the KB venv and install its requirements (see the vault's own
   `ArchiTECH_Knowledge_Brain` README).
3. Point the env vars at it:
   ```powershell
   setx ARCHITECH_VAULT_ROOT "C:\ArchiTECH\ArchiTECH ( Memory RAG )"
   setx ARCHITECH_KB_DIR     "%ARCHITECH_VAULT_ROOT%\ArchiTECH_Knowledge_Brain"
   setx ARCHITECH_KB_PY      "%ARCHITECH_KB_DIR%\.venv\Scripts\python.exe"
   ```
4. Run it once, then schedule it:
   ```powershell
   python agent\agent.py learn
   schtasks /Create /TN "ArchiTECH Daily Learning" /SC DAILY /ST 03:00 ^
     /TR "\"%CD%\agent\self_improve\architech-learn.cmd\""
   ```

---

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `ask` prints an empty answer | qwen3 needs `think:false` (already sent). Confirm the model exists: `ollama list`. |
| `review` → Qdrant FAIL | Qdrant not on `:6335`, or the `architech_nodes` collection wasn't restored. |
| `review` → Embedder FAIL | `ollama pull nomic-embed-text` (the collection is 768-dim nomic vectors). |
| RAG hits look wrong / empty | Collection restored with a *different* embedder → re-import the snapshot; never re-embed with another model. |
| `learn` → "KB venv python not found" | Learn tier not set up — see above, or just skip it (core tier is independent). |
| Chatting in the **Ollama desktop app** shows "Thought for a moment" then a truncated / empty reply | The app runs the model with thinking **on** — the agent CLI sends `think:false` per request, the app doesn't, and there is no model-level switch (`PARAMETER think false` is rejected by `ollama create`; the `/no_think` soft-switch is ignored by the qwen3.5 renderer). Use `python agent\agent.py ask "..."` for clean replies, or accept the think block in the app. |
| Ollama app replies come back **empty / stuck on a web search** | Turn the app's web-search (🌐) toggle **off**. With it on, Ollama registers a `web_search` tool and this model routes *every* prompt into a `web_search` call (empty text returned) instead of answering. |
| App shows an `【ACTION:…】` line but nothing happens | Expected — the bare Ollama app is chat-only. Action markers (open app, play video, folder/RAG ops) are executed by the Command Center runner, not the desktop app. |
