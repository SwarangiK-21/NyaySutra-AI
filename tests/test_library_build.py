"""`python -m nyaya.ingest library` must never drop the Supreme Court judgment register or fetched judgments.

Both are stored as collection 'judgment' but have no file in the library folders, so the "file removed from disk"
cleanup and `--rebuild` used to delete them."""
from __future__ import annotations

import sys

from nyaya import config, db, ingest, judgments


def _pdf_bytes(text: str) -> bytes:
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    for line in text.splitlines():
        pdf.multi_cell(0, 6, line or " ", new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def _ids(collection: str) -> set[str]:
    return {r["id"] for r in db.conn().execute("SELECT id FROM documents WHERE collection=?", (collection,))}


def _register_and_fetched_judgment() -> tuple[str, str]:
    judgments._cat_id.clear()                      # the catalogue id is cached per process
    cat = judgments._ensure_catalogue()
    fetched = db.new_id("doc_")
    ingest._insert_document(doc_id=fetched, case_id=None, collection="judgment", doc_type="judgment",
                            title="Fetched judgment", filename="2020_1_1_1.pdf",
                            path="data/library/judgments/supreme_court/2020_1_1_1.pdf",
                            sha=f"{judgments.SOURCE}:2020_1_1_1:abc",
                            meta={"source": judgments.SOURCE, "jurisdiction": "Supreme Court of India"})
    with db.tx() as c:
        c.execute("UPDATE documents SET status='ready' WHERE id=?", (fetched,))
    return cat, fetched


def test_library_build_keeps_the_register_and_fetched_judgments(fresh_db):
    acts = config.BARE_ACTS_DIR
    acts.mkdir(parents=True, exist_ok=True)
    act = acts / "keeps_register_act.pdf"
    act.write_bytes(_pdf_bytes("THE KEEPS REGISTER ACT, 2026\n1. Short title. This Act may be called the Keeps "
                               "Register Act.\n2. Duty. Every register shall be kept.\n" * 3))
    try:
        with db.system():
            cat, fetched = _register_and_fetched_judgment()
            stale = db.new_id("doc_")              # a library Act whose file was removed from disk
            ingest._insert_document(doc_id=stale, case_id=None, collection="bare_act", doc_type="statute",
                                    title="The Removed Act", filename="removed_act.pdf",
                                    path="data/library/bare_acts/removed_act.pdf", sha="removed", meta={})

            ingest.build_library(progress=lambda s: None)
            assert {cat, fetched} <= _ids("judgment")           # register and fetched judgment kept
            assert stale not in _ids("bare_act")                # a removed library file is still cleaned up
            assert any(r["filename"] == act.name for r in
                       db.conn().execute("SELECT filename FROM documents WHERE collection='bare_act'"))

            ingest.build_library(rebuild=True, progress=lambda s: None)
            assert {cat, fetched} <= _ids("judgment")           # --rebuild keeps them too
            assert any(r["filename"] == act.name and r["status"] == "ready" for r in
                       db.conn().execute("SELECT filename, status FROM documents WHERE collection='bare_act'"))
    finally:
        act.unlink(missing_ok=True)


def test_ingest_command_runs_as_internal_work(fresh_db, monkeypatch):
    """Library documents are shared, so the Supabase policies only let internal work write them."""
    seen = {}

    def fake_build(rebuild=False, progress=print):
        seen["system"] = db.current().system
        return {}

    monkeypatch.setattr(ingest, "build_library", fake_build)
    monkeypatch.setattr(sys, "argv", ["python -m nyaya.ingest", "library"])
    assert ingest.main() == 0
    assert seen["system"] is True
