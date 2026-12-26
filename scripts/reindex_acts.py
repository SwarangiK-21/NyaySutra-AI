"""Bring the stored passages of Bare Acts up to date after the statute splitter was improved.

An Act's PDF is split again and compared with the passages in the database. Only Acts that gain a section, article or
rule and lose none are changed, and inside them only the passages that differ: identical ones keep their id and
embedding. The passages to be removed are first saved to a backup file, and each Act is written in one transaction.

    python scripts/reindex_acts.py                 # show what would change, write nothing
    python scripts/reindex_acts.py --apply         # write; restart the app afterwards (its index is in memory)
    python scripts/reindex_acts.py --act "Dowry"   # only Acts whose title contains this text
"""
from __future__ import annotations

import argparse
import base64
import json
import pickle
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from nyaya import chunking, config, db, embeddings, ingest, parsing  # noqa: E402

COLS = ("header", "text", "page_start", "page_end", "label", "section", "title", "chapter")


def _key(row) -> tuple:
    return tuple((row[c] if c in ("page_start", "page_end") else (row[c] or "")) for c in COLS)


def _provisions(keys) -> set[str]:
    return {k for k in keys if k and k[0] in "SAO"}   # not the entries of schedules


def plan(act: str, pages_cache: dict) -> list[dict]:
    c = db.conn()
    docs = [db.row_to_dict(r) for r in c.execute(
        "SELECT id, title, path, doc_type, meta FROM documents WHERE collection='bare_act' AND status='ready' "
        "ORDER BY title").fetchall()]
    docs = [d for d in docs if act.lower() in d["title"].lower()]
    stored = defaultdict(list)
    for d in docs:
        stored[d["id"]] = c.execute(f"SELECT id, ord, {', '.join(COLS)} FROM chunks WHERE doc_id=? ORDER BY ord",
                                    (d["id"],)).fetchall()
    out = []
    for d in docs:
        path = ROOT / d["path"]
        pages = pages_cache.get(path.name)
        if pages is None:
            if not path.exists():
                print(f"  skipped, no local PDF: {d['title']}")
                continue
            pages = parsing.extract(path).pages
        new = [{c: getattr(x, c) for c in COLS} for x in
               chunking.chunk_document(pages, d["doc_type"], d["title"], (d["meta"] or {}).get("short", ""))]
        old = stored[d["id"]]
        gained = _provisions(x["section"] for x in new) - _provisions(r["section"] for r in old)
        lost = _provisions(r["section"] for r in old) - _provisions(x["section"] for x in new)
        if lost:
            print(f"  NOT changed, would lose {sorted(lost)}: {d['title']}")
        if lost or not gained:
            continue
        free = defaultdict(list)
        for r in old:
            free[_key(r)].append(r)
        insert, move = [], []
        for i, x in enumerate(new):
            same = free[_key(x)]
            if same:
                r = same.pop(0)
                if r["ord"] != i:
                    move.append((i, r["id"]))
            else:
                insert.append((i, x))
        out.append({"doc": d, "gained": sorted(gained), "insert": insert, "move": move, "n": len(new),
                    "delete": [r["id"] for rs in free.values() for r in rs]})
    return out


def backup(todo: list[dict]) -> Path:
    path = config.HOME_DIR / f"reindex-backup-{time.strftime('%Y%m%d-%H%M%S')}.json"
    rows = []
    for t in todo:
        ids = t["delete"]
        for i in range(0, len(ids), 200):
            part = ids[i:i + 200]
            for r in db.conn().execute(f"SELECT id, doc_id, ord, emb, {', '.join(COLS)} FROM chunks "
                                       f"WHERE id IN ({','.join('?' * len(part))})", part).fetchall():
                rows.append({**{k: r[k] for k in ("id", "doc_id", "ord", *COLS)},
                             "emb": base64.b64encode(bytes(r["emb"] or b"")).decode()})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    if len(rows) != sum(len(t["delete"]) for t in todo):
        raise SystemExit("The backup is incomplete; nothing was changed.")
    return path


def apply(t: dict) -> None:
    doc_id = t["doc"]["id"]
    vecs = embeddings.embed_passages([f"{x['header']}\n{x['text']}"[:ingest.EMBED_CHARS] for _, x in t["insert"]])
    with db.tx() as c:
        c.executemany("DELETE FROM chunks WHERE id=?", [(i,) for i in t["delete"]])
        c.executemany("UPDATE chunks SET ord=? WHERE id=?", t["move"])
        c.executemany(f"INSERT INTO chunks(doc_id, ord, {', '.join(COLS)}, emb) VALUES({','.join('?' * 11)})",
                      [(doc_id, i, *(x[k] for k in COLS), v.tobytes()) for (i, x), v in zip(t["insert"], vecs)])
        n = c.execute("SELECT COUNT(*) FROM chunks WHERE doc_id=?", (doc_id,)).fetchone()[0]
        if n != t["n"]:
            raise RuntimeError(f"{t['doc']['title']}: {n} passages instead of {t['n']}; rolled back")
        c.execute("UPDATE documents SET n_chunks=? WHERE id=?", (n, doc_id))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write the changes to the database")
    ap.add_argument("--act", default="", help="only Acts whose title contains this text")
    ap.add_argument("--pages", nargs="*", default=[], help="pickled {pdf: pages} files, to skip reading the PDFs again")
    a = ap.parse_args()
    cache = {Path(k).name: v for f in a.pages for k, v in pickle.loads(Path(f).read_bytes()).items()}
    db.init()
    with db.system():
        todo = plan(a.act, cache)
        for t in todo:
            print(f"{t['doc']['title'][:60]:60} +{len(t['insert'])} -{len(t['delete'])} passages; new: {', '.join(t['gained'])}")
        total = {k: sum(len(t[k]) for t in todo) for k in ("insert", "delete", "move", "gained")}
        print(f"{len(todo)} Acts, {total['gained']} provisions found; passages: {total['insert']} added, "
              f"{total['delete']} removed, {total['move']} renumbered only")
        if not a.apply:
            print("Nothing was written. Use --apply to write.")
            return
        if todo:
            print("Backup of the removed passages:", backup(todo))
        for t in todo:
            apply(t)
            print("done:", t["doc"]["title"])


if __name__ == "__main__":
    main()
