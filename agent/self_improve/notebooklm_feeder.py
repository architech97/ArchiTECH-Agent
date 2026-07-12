"""ArchiTECH Agent — NotebookLM knowledge feeder.

Materializes knowledge pulled FROM NotebookLM notebooks INTO the Memory RAG vault as
`.md` notes, so the daily loop (ingest_daily.py) embeds them into Qdrant and the agent
learns external domains (ISO 19650, LOD, Revit API, etc.) it wouldn't otherwise know.

Direction: NotebookLM -> vault -> Qdrant  (the reverse of sync-vault-to-notebooklm.ps1).

How it's used:
  The actual "ask NotebookLM" step is an MCP action (needs the notebooklm-mcp server +
  Google auth), so an agent performs the pull and feeds the answer here. This module owns
  the vault-note side (format + provenance):

      python notebooklm_feeder.py "<notebook name>" "<note title>" <body_file>
      # or pipe the body on stdin:
      echo "<synthesized knowledge>" | python notebooklm_feeder.py "<nb>" "<title>" -

Notes land in  <vault>/.../Revit MCP - Memory/_notebooklm_feed/  (operational tier).
A manifest (_feed_manifest.json) records provenance (notebook, title, when).
Paths are env-overridable (ARCHITECH_VAULT_ROOT, ARCHITECH_NBLM_FEED).
"""
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

VAULT_ROOT = Path(os.environ.get(
    "ARCHITECH_VAULT_ROOT", str(Path.home() / "ArchiTECH" / "ArchiTECH ( Memory RAG )")))
FEED_DIR = Path(os.environ.get("ARCHITECH_NBLM_FEED", str(
    VAULT_ROOT / "ArchiTECH - Architecture" / "ArchiTECH - Revit API"
    / "Revit MCP - Memory" / "_notebooklm_feed")))
MANIFEST = FEED_DIR / "_feed_manifest.json"


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:70] or "note"


def _fm(s):
    return str(s).replace('"', "'").replace("\n", " ").strip()


def write_feed_note(notebook, title, body, url="", topics=None):
    """Write one NotebookLM-sourced knowledge note into the vault feed folder.

    Frontmatter marks it operational + provenance so it's indexed and traceable.
    Returns the note path. Overwrites same-title notes (idempotent refresh).
    """
    FEED_DIR.mkdir(parents=True, exist_ok=True)
    topics = topics or []
    ts = datetime.now(timezone.utc).isoformat()
    tags = ["notebooklm", "external-knowledge"] + [_slug(t) for t in topics[:6]]
    fname = f"nblm_{_slug(notebook)}__{_slug(title)}.md"
    path = FEED_DIR / fname
    note = (
        "---\n"
        f'title: "{_fm(title)}"\n'
        f"tags: [{', '.join(tags)}]\n"
        f'source: "NotebookLM: {_fm(notebook)}"\n'
        f'source_url: "{_fm(url)}"\n'
        f'fed_at: "{ts}"\n'
        "index_tier: operational\n"
        "retrieval_mode: default\n"
        "---\n\n"
        f"# {_fm(title)}\n\n"
        f"> Synthesized by NotebookLM from the **{_fm(notebook)}** notebook and fed into "
        f"the ArchiTECH Memory RAG for the local agent.\n\n"
        f"{body.strip()}\n"
    )
    path.write_text(note, encoding="utf-8")

    manifest = {}
    if MANIFEST.exists():
        try:
            manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        except Exception:
            manifest = {}
    manifest[fname] = {"notebook": notebook, "title": title, "url": url,
                       "topics": topics, "fed_at": ts}
    MANIFEST.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return path


if __name__ == "__main__":
    if len(sys.argv) < 4:
        sys.exit('usage: notebooklm_feeder.py "<notebook>" "<title>" <body_file|->')
    nb, title, src = sys.argv[1], sys.argv[2], sys.argv[3]
    body = sys.stdin.read() if src == "-" else Path(src).read_text(encoding="utf-8")
    p = write_feed_note(nb, title, body)
    print(f"wrote {p}")
