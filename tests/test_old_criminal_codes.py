"""The Code of Criminal Procedure and the Indian Evidence Act in the library (repealed 1 July 2024, still applied to
pending matters), and the plain "Act not in library" message that replaces a misleading "section not found". Offline."""
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from nyaya import citations, config, ingest, lawcheck, library, retrieval

REPO_ACTS = Path(__file__).resolve().parent.parent / "data" / "library" / "bare_acts"
CRPC = "the_code_of_criminal_procedure_1973.pdf"
IEA = "the_indian_evidence_act_1872.pdf"


def _missing(act_in_library: bool):
    def lookup(act, ref, max_chars=0):
        return {"act": act, "ref": ref, "found": False}
    return lookup, (lambda act: act_in_library)


@pytest.mark.parametrize("lang, words", [
    ("en", ["is not in the app's library of official Acts", "does not mean the section does not exist",
            "Act not in library"]),
    ("hi", ["लाइब्रेरी में नहीं है", "धारा 438", "अधिनियम लाइब्रेरी में नहीं"]),
    ("mr", ["ग्रंथालयात नाही", "कलम 438", "कायदा ग्रंथालयात नाही"]),
])
def test_an_act_missing_from_the_library_is_said_plainly(monkeypatch, lang, words):
    lookup, has = _missing(act_in_library=False)
    monkeypatch.setattr(library, "lookup_provision", lookup)
    monkeypatch.setattr(library, "has_act", has)
    rows = lawcheck.verify(lawcheck.cited("Anticipatory bail lies under Section 438 CrPC."), live=False)
    out = lawcheck.render(rows, lang)
    assert rows[0]["act_in_library"] is False
    assert "**Information unavailable**" in out and all(w in out for w in words)
    assert "was not found in the official text" not in out   # the old, misleading wording


def test_a_section_missing_from_an_act_the_library_holds_is_still_flagged(monkeypatch):
    lookup, has = _missing(act_in_library=True)
    monkeypatch.setattr(library, "lookup_provision", lookup)
    monkeypatch.setattr(library, "has_act", has)
    out = lawcheck.render(lawcheck.verify(lawcheck.cited("Section 999 of the Hindu Marriage Act"), live=False))
    assert "**Requires verification**" in out and "Section 999 was not found in the official text" in out


def test_has_act_matches_titles_in_the_library(monkeypatch):
    monkeypatch.setattr(library, "act_titles", lambda: ["The Code of Criminal Procedure, 1973"])
    assert library.has_act("Code of Criminal Procedure") and not library.has_act("Evidence Act")
    assert not library.has_act("")


def test_citations_name_the_crpc_and_the_evidence_act():
    refs = lawcheck.cited("Apply under S.438 CrPC; the CDR needs a certificate under Section 65B of the Evidence Act.")
    assert [(r["number"], r["act"]) for r in refs] == [("438", "Code of Criminal Procedure"), ("65B", "Evidence Act")]


def test_both_acts_are_in_the_manifest_with_their_checked_files():
    manifest = json.loads((REPO_ACTS / "manifest.json").read_text("utf-8"))
    for fname, title, new in ((CRPC, "The Code of Criminal Procedure, 1973", "BNSS"),
                              (IEA, "The Indian Evidence Act, 1872", "BSA")):
        m = manifest[fname]
        assert m["title"] == title and m["repealed"] is True and new in m["note"]
        assert hashlib.sha256((REPO_ACTS / fname).read_bytes()).hexdigest() == m["sha256"]


@pytest.fixture
def crpc_library(fresh_db):
    """The real CrPC file from the repository, indexed into the test database (fake embeddings)."""
    config.BARE_ACTS_DIR.mkdir(parents=True, exist_ok=True)
    meta = json.loads((REPO_ACTS / "manifest.json").read_text("utf-8"))[CRPC]
    p = config.BARE_ACTS_DIR / CRPC
    shutil.copyfile(REPO_ACTS / CRPC, p)
    (config.BARE_ACTS_DIR / "manifest.json").write_text(json.dumps({CRPC: meta}), "utf-8")
    library.clear_cache()
    doc, _ = ingest.register(p, collection="bare_act", case_id=None, doc_type="statute", title=meta["title"],
                             filename=p.name, meta={k: v for k, v in meta.items() if k != "sha256"})
    assert ingest.process(doc["id"])["status"] == "ready"
    yield doc
    # The test library folder is shared by the whole session: leave it as it was.
    p.unlink(missing_ok=True)
    (config.BARE_ACTS_DIR / "manifest.json").unlink(missing_ok=True)
    library.clear_cache()


def test_s438_crpc_returns_the_section_and_its_repeal(crpc_library):
    hit = library.lookup_provision("CrPC", "Section 438")
    assert hit["found"] and hit["act_title"] == "The Code of Criminal Procedure, 1973" and hit["repealed"]
    assert "may be arrested" in hit["text"] and "non-bailable offence" in hit["text"]
    # The fake-citation trap: the answer cites S.438 CrPC — it is found, and the repeal is explained, not "not found".
    rows = lawcheck.verify(lawcheck.cited("Pre-arrest bail is governed by S.438 CrPC."), live=False)
    out = lawcheck.render(rows)
    assert rows[0]["found"] and "not found" not in out and "Act not in library" not in out
    assert "The library records the Code of Criminal Procedure, 1973 as repealed" in out
    assert "Bharatiya Nagarik Suraksha Sanhita, 2023" in out and "1 July 2024" in out
    assert library.has_act("Code of Criminal Procedure") and not library.has_act("Evidence Act")


@pytest.mark.parametrize("title", [m["title"] for m in json.loads((REPO_ACTS / "manifest.json").read_text("utf-8")).values()] + [
    "The Protection of Women from Domestic Violence Act, 2005",
    "The Juvenile Justice (Care and Protection of Children) Act, 2015.",
    "The Scheduled Castes and the Scheduled Tribes (Prevention of Atrocities) Act, 1989",
    "The Sexual Harassment of Women at Workplace (Prevention, Prohibition and Redressal) Act, 2013",
    "The Pre-conception and Pre-natal Diagnostic Techniques (Prohibition of Sex Selection) Act, 1994",
    "The Securitisation and Reconstruction of Financial Assets and Enforcement of Security Interest Act, 2002",
])
def test_a_provision_is_looked_up_only_in_the_act_that_was_cited(monkeypatch, title):
    """Section 18 of the Domestic Violence Act was once shown as section 18 of the Benami Property Act."""
    monkeypatch.setattr(citations, "_acts", citations._acts)   # put back after the test
    citations.set_library_acts([title])
    asked = []
    monkeypatch.setattr(retrieval, "exact", lambda refs, *a, **k: asked.extend(refs) or [])
    cited = lawcheck.cited(f"Section 18 of the {title.removeprefix('The ').strip('.')} allows this.")
    assert cited, title
    library.lookup_provision(cited[0]["act"], "Section 18")
    assert [r.key for r in asked] == ["S18"] and asked[0].act and asked[0].act in title


@pytest.mark.parametrize("text, expected", [
    ("यदि ठग ने धोखा दिया, तो Information Technology Act, 2000 की Section 66D लागू हो सकती है; Bharatiya Nyaya Sanhita, 2023 की "
     "Section 318 भी देखी जा सकती है।", [("66D", "Information Technology Act"), ("318", "Bharatiya Nyaya Sanhita")]),
    ("Bharatiya Nyaya Sanhita (BNS) च्या Section 85 नुसार, Dowry Prohibition Act, 1961 च्या Section 4 सह.",
     [("85", "Bharatiya Nyaya Sanhita"), ("4", "Dowry Prohibition Act")]),
    ("Under the IT Act, Section 318 of the BNS and Section 66D of the IT Act may apply.",
     [("318", "Bharatiya Nyaya Sanhita"), ("66D", "Information Technology Act")]),
    # धारा / कलम, Hindi names of the acts, Devanagari digits
    ("यदि ठगी हुई, तो IT Act के तहत धारा 66D और भारतीय न्याय संहिता की धारा ३१८ लागू हो सकती है।",
     [("66D", "Information Technology Act"), ("318", "Bharatiya Nyaya Sanhita")]),
    ("BNS च्या कलम 85 व 86 नुसार, आणि Dowry Prohibition Act, 1961 — कलम 4.",
     [("85", "Bharatiya Nyaya Sanhita"), ("86", "Bharatiya Nyaya Sanhita"), ("4", "Dowry Prohibition Act")]),
    ("Negotiable Instruments Act, 1881 की धारा 138 लागू है।\n- धारा 142 के तहत शिकायत करें।",
     [("138", "Negotiable Instruments Act"), ("142", "Negotiable Instruments Act")]),
    # the act right before the section is its act, whatever is named next
    ("BNS Section 103(1) खुनासाठी शिक्षा सांगते. [4] IPC Section 302 मध्येही तीच शिक्षा आहे.",
     [("103", "Bharatiya Nyaya Sanhita"), ("302", "Indian Penal Code")]),
    # lists, but not terms and amounts
    ("Sections 85–86 of the BNS and Section 498A of the IPC.",
     [("85", "Bharatiya Nyaya Sanhita"), ("86", "Bharatiya Nyaya Sanhita"), ("498A", "Indian Penal Code")]),
    ("Dowry Prohibition Act, 1961, Sections 3, 4 और 5 — दंड", [(n, "Dowry Prohibition Act") for n in ("3", "4", "5")]),
    ("Under Section 318 of the BNS, 7 years; Section 85, 3 years, of the BNS; BNS की धारा 319, 5 साल",
     [("318", "Bharatiya Nyaya Sanhita"), ("85", "Bharatiya Nyaya Sanhita"), ("319", "Bharatiya Nyaya Sanhita")]),
    # "of that Act"
    ("Section 4 of the Dowry Prohibition Act, 1961 and the BNS apply.\nThe IPC is older. Section 12 of the Arbitration "
     "Act applies; Section 34 of that Act too.",
     [("4", "Dowry Prohibition Act"), ("12", "Arbitration and Conciliation Act"), ("34", "Arbitration and Conciliation Act")]),
    # several acts and no sign which: left out rather than guessed
    ("The BNS and the IPC differ.\nSection 5 is unclear.", []),
])
def test_hindi_and_marathi_name_the_act_before_the_section(text, expected):
    assert [(r["number"], r["act"]) for r in lawcheck.cited(text)] == expected


def test_an_unknown_act_never_returns_another_acts_section(monkeypatch):
    asked = []
    monkeypatch.setattr(retrieval, "exact", lambda refs, *a, **k: asked.extend(refs) or [])
    assert not library.lookup_provision("Space Travel Act", "Section 18")["found"]
    assert not library.lookup_provision("", "Section 18")["found"]
    assert [r.act for r in asked] == ["Space Travel Act"]
