"""ArchiTECH Agent — daily self-improvement loop (RAG learning).

This is the "learns/grows everyday" mechanism. It is an ORCHESTRATOR over the existing,
battle-tested Knowledge Brain pipeline — it does NOT re-implement embedding/upsert
(that would fragment the architech_nodes collection). Each daily run:

  1. CONVERT  every new learning_*.json (written by the runner on each /ask) into a
     learning_*.md note. THIS IS THE KEY FIX: the compiler only indexes .md, so the
     agent's learnings were being written but never ingested. Now they are.
  2. COMPILE  Phase1 (compile.py) — refreshes unified_vault_index.json from the vault,
     picking up the new learnings + any notes you edited today. Incremental (.dna_cache).
  3. INGEST   Phase2 (load_vectors.py) against the LIVE Qdrant server —
     incremental (content-hash cache), embeds only new/changed chunks.
  4. LOG      point-count before/after + a state.json heartbeat.

NOTE: this "learn" tier needs the Knowledge Brain pipeline + vault present on the machine.
The core `ask`/`review` commands do NOT need it. All paths are env-overridable:
    ARCHITECH_VAULT_ROOT   root of the Memory RAG vault
    ARCHITECH_KB_DIR       the Knowledge Brain folder (default <vault>/ArchiTECH_Knowledge_Brain)
    ARCHITECH_KB_PY        python that runs the KB pipeline (default <KB>/.venv/Scripts/python.exe)
    ARCHITECH_QDRANT / ARCHITECH_COLLECTION / ARCHITECH_MIN_NOTES
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# Default to a generic, home-based layout; override with ARCHITECH_VAULT_ROOT.
VAULT_ROOT = Path(os.environ.get(
    "ARCHITECH_VAULT_ROOT", str(Path.home() / "ArchiTECH" / "ArchiTECH ( Memory RAG )")))
KB = Path(os.environ.get("ARCHITECH_KB_DIR", str(VAULT_ROOT / "ArchiTECH_Knowledge_Brain")))
KB_PY = Path(os.environ.get("ARCHITECH_KB_PY", str(KB / ".venv" / "Scripts" / "python.exe")))
LEARNINGS = VAULT_ROOT / "ArchiTECH - Architecture" / "ArchiTECH - Revit API" / "Revit MCP - Memory" / "_agent_learnings"
QDRANT = os.environ.get("ARCHITECH_QDRANT", "http://127.0.0.1:6335")  # 127.0.0.1: localhost adds ~2s IPv6 delay
COLLECTION = os.environ.get("ARCHITECH_COLLECTION", "architech_nodes")

# Transient system-state / refusal snapshots must never enter the RAG. The runner already
# filters these at capture; this is belt-and-suspenders for learnings saved before that
# shipped (or by any other writer) so nightly conversion can't reintroduce "I am OFFLINE".
_TRANSIENT_MARKERS = (
    "currently offline", "am offline", "is offline", "mcp bridge is not",
    "bridge is not active", "not connected to the revit", "no active model",
    "momentarily offline", "core and the local models", "unreachable",
    "cannot access or display", "please ensure the mcp",
)
_TRANSIENT_STARTS = ("no, i am", "no, i'm", "sorry", "i'm sorry", "i am sorry",
                     "i am currently", "as an ai", "i don't have access",
                     "i do not have access")

COMPILE = KB / "Phase1_DNACompiler" / "compile.py"
OUT_DIR = KB / "Phase1_DNACompiler" / "output"
INDEX = OUT_DIR / "unified_vault_index.json"
LOAD = KB / "Phase2_QdrantIngestor" / "load_vectors.py"

STATE_DIR = Path(__file__).resolve().parent.parent / "state"
LOG_DIR = Path(__file__).resolve().parent.parent / "logs"
STATE_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG = LOG_DIR / f"self_improve_{datetime.now():%Y%m%d}.log"


def log(msg):
    stamp = datetime.now().strftime("%H:%M:%S")
    line = f"[{stamp}] {msg}"
    print(line)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def qdrant_count():
    try:
        with urllib.request.urlopen(f"{QDRANT}/collections/{COLLECTION}", timeout=8) as r:
            data = json.loads(r.read().decode())
        return data.get("result", {}).get("points_count")
    except Exception:
        return None


def ollama_has_embedder():
    """True only if nomic-embed-text is available. The collection was built with it; if
    the ingester can't reach it, load_vectors silently falls back to a DIFFERENT model
    (sentence-transformers) whose vectors are incompatible -> corrupts retrieval. So we
    refuse to ingest unless the exact embedder is up."""
    ollama = os.environ.get("ARCHITECH_OLLAMA", "http://localhost:11434")
    try:
        with urllib.request.urlopen(f"{ollama}/api/tags", timeout=8) as r:
            names = [m.get("name", "") for m in json.loads(r.read().decode()).get("models", [])]
        return any(n.startswith("nomic-embed-text") for n in names)
    except Exception:
        return False


def _fm_escape(s):
    return s.replace('"', "'").replace("\n", " ").strip()


def convert_learnings():
    """learning_*.json -> learning_*.md (idempotent). Returns count newly converted.

    Without this, the compiler (.md-only) never sees the agent's learnings and the
    'self-improving' loop silently no-ops.
    """
    if not LEARNINGS.exists():
        log(f"learnings dir not found: {LEARNINGS} (nothing to convert)")
        return 0
    converted = 0
    for jf in sorted(LEARNINGS.glob("learning_*.json")):
        md = jf.with_suffix(".md")
        if md.exists():
            continue
        try:
            rec = json.loads(jf.read_text(encoding="utf-8"))
        except Exception as ex:
            log(f"  skip malformed {jf.name}: {ex}")
            continue
        q = (rec.get("question") or "").strip()
        insight = (rec.get("insight") or "").strip()
        if not q or not insight:
            continue
        il = insight.lower()
        if any(m in il for m in _TRANSIENT_MARKERS) or il.startswith(_TRANSIENT_STARTS):
            log(f"  skip transient learning {jf.name}")
            continue
        title = _fm_escape(q)[:90]
        ts = rec.get("timestamp", "")
        src = rec.get("source", "architech-agent")
        cat = rec.get("category", "bim_knowledge")
        body = (
            "---\n"
            f'title: "Agent learning — {title}"\n'
            f"tags: [agent-learning, {cat}]\n"
            f'source: "{_fm_escape(src)}"\n'
            f'created: "{ts}"\n'
            "index_tier: operational\n"
            "retrieval_mode: default\n"
            "---\n\n"
            f"# {q}\n\n"
            f"{insight}\n"
        )
        try:
            md.write_text(body, encoding="utf-8")
            converted += 1
        except OSError as ex:
            log(f"  failed writing {md.name}: {ex}")
    log(f"converted {converted} new learning(s) json->md "
        f"(total md: {len(list(LEARNINGS.glob('learning_*.md')))})")
    return converted


def run(step, argv):
    log(f"{step}: {' '.join(str(a) for a in argv)}")
    t0 = time.time()
    proc = subprocess.run([str(KB_PY)] + [str(a) for a in argv],
                          cwd=str(KB), capture_output=True, text=True)
    dt = time.time() - t0
    tail = (proc.stdout or "").strip().splitlines()[-8:]
    for ln in tail:
        log(f"    | {ln}")
    if proc.returncode != 0:
        err = (proc.stderr or "").strip().splitlines()[-6:]
        for ln in err:
            log(f"    ! {ln}")
        raise SystemExit(f"{step} failed (exit {proc.returncode}) after {dt:.0f}s")
    log(f"{step}: OK ({dt:.0f}s)")


def main():
    log("=" * 56)
    log("ArchiTECH daily self-improvement run")
    if not KB_PY.exists():
        raise SystemExit(f"KB venv python not found: {KB_PY} (set ARCHITECH_KB_PY). "
                         "The 'learn' tier needs the Knowledge Brain pipeline + vault.")

    before = qdrant_count()
    log(f"Qdrant {COLLECTION} points BEFORE: {before}")

    n_new = convert_learnings()

    # Compile always (cheap+incremental); it's how new learnings/notes enter the index.
    run("compile", [COMPILE, "--src", VAULT_ROOT, "--out", OUT_DIR])

    # SAFETY GUARD before ingest: load_vectors.py purges Qdrant points whose paths are
    # not in this fresh index. A mis-pathed / empty compile would therefore delete the
    # whole RAG brain. Refuse to ingest if the index looks implausibly small.
    try:
        notes = json.loads(INDEX.read_text(encoding="utf-8"))
        n_notes = len(notes)
    except Exception as ex:
        raise SystemExit(f"guard: cannot read fresh index {INDEX}: {ex}")
    floor = int(os.environ.get("ARCHITECH_MIN_NOTES", "200"))
    baseline = None
    prev = STATE_DIR / "self_improve.json"
    if prev.exists():
        try:
            baseline = json.loads(prev.read_text(encoding="utf-8")).get("index_notes")
        except Exception:
            baseline = None
    if n_notes < floor or (baseline and n_notes < 0.6 * baseline):
        raise SystemExit(
            f"guard: fresh index has {n_notes} notes (floor {floor}, prev {baseline}). "
            "Refusing to ingest — this would orphan-purge the live collection. "
            "Check compile.py --src / output before re-running.")
    log(f"guard OK: index has {n_notes} notes (floor {floor}, prev {baseline})")

    # Embedder guard: never ingest with the wrong embedding model (see docstring).
    if not ollama_has_embedder():
        raise SystemExit("guard: nomic-embed-text not reachable — skipping ingest to "
                         "avoid mixing embedding models. Start Ollama, then rerun.")
    log("guard OK: nomic-embed-text embedder available")

    # Ingest into the LIVE server the agent queries, not the local-disk db.
    port = QDRANT.rsplit(":", 1)[-1].strip("/") or "6335"
    run("ingest", [LOAD, "--index", INDEX,
                   "--qdrant-path", "none", "--qdrant-host", "localhost",
                   "--qdrant-port", port])

    after = qdrant_count()
    log(f"Qdrant {COLLECTION} points AFTER: {after} (was {before})")

    state = {
        "last_run": datetime.now(timezone.utc).isoformat(),
        "learnings_converted": n_new,
        "index_notes": n_notes,
        "points_before": before,
        "points_after": after,
        "delta": (after - before) if (after is not None and before is not None) else None,
    }
    (STATE_DIR / "self_improve.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
    log(f"done. state -> {STATE_DIR / 'self_improve.json'}")
    log("=" * 56)


if __name__ == "__main__":
    main()
