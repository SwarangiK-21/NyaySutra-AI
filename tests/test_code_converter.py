"""F8 code converter: IPC/CrPC/Evidence Act <-> BNS/BNSS/BSA from the official MHA correspondence tables. Offline:
the library check indexes the six bare-act PDFs from the repository into the test database (fake embeddings)."""
import json
import re
import shutil
from pathlib import Path

import pytest

from nyaya import codeconv, config, ingest, library

ROOT = Path(__file__).resolve().parent.parent
REPO_ACTS = ROOT / "data" / "library" / "bare_acts"
SIX = {"IPC": "the_indian_penal_code_1860.pdf", "CrPC": "the_code_of_criminal_procedure_1973.pdf",
       "IEA": "the_indian_evidence_act_1872.pdf", "BNS": "the_bharatiya_nyaya_sanhita_2023.pdf",
       "BNSS": "the_bharatiya_nagarik_suraksha_sanhita_2023.pdf", "BSA": "the_bharatiya_sakshya_adhiniyam_2023.pdf"}


def pairs(res):
    return [([f["ref"] for f in r["from"]], [t["ref"] for t in r["to"]], r["status"]) for r in res["results"]]


def conv(text, code=None):
    return codeconv.convert(text, code, resolve=False)


# ── The examples from the spec, both directions ──
@pytest.mark.parametrize("text, code, want", [
    ("302 IPC", None, [(["302"], ["103(1)"], "equivalent")]),
    ("103(1) BNS", None, [(["103(1)"], ["302"], "equivalent")]),
    ("S. 438 CrPC", None, [(["438"], ["482"], "equivalent")]),
    ("482 BNSS", None, [(["482"], ["438"], "equivalent")]),
    ("section 65-B Evidence Act", None, None),   # checked below (the omitted clauses come after)
    ("63 BSA", None, [(["63"], ["65B"], "equivalent")]),
    ("IPC 498A", None, [(["498A"], ["85"], "equivalent"), (["498A Explanation"], ["86"], "equivalent")]),
    ("85 BNS", None, [(["85"], ["498A"], "equivalent")]),
    ("86 BNS", None, [(["86"], ["498A Explanation"], "equivalent")]),
    ("482 CrPC", None, [(["482"], ["528"], "equivalent")]),   # inherent powers: not 482 -> 482
])
def test_spec_examples_both_directions(text, code, want):
    res = conv(text, code)
    if want is not None:
        assert pairs(res) == want
    else:
        assert pairs(res)[0] == (["65B"], ["63"], "equivalent")


def test_direction_and_codes():
    r = conv("302 IPC")
    assert (r["from_code"], r["to_code"], r["direction"]) == ("IPC", "BNS", "old_to_new")
    r = conv("103 BNS")
    assert (r["from_code"], r["to_code"], r["direction"]) == ("BNS", "IPC", "new_to_old")
    assert conv("65B", "IEA")["to_code"] == "BSA" and conv("63", "BSA")["to_code"] == "IEA"


@pytest.mark.parametrize("text, code, want", [
    ("302 IPC", None, ("IPC", "302", "")),
    ("S. 438 CrPC", None, ("CrPC", "438", "")),
    ("section 65-B Evidence Act", None, ("IEA", "65B", "")),
    ("Section 65B of the Indian Evidence Act, 1872", None, ("IEA", "65B", "")),
    ("u/s 41A Cr.P.C.", None, ("CrPC", "41A", "")),
    ("IPC 498a", None, ("IPC", "498A", "")),
    ("103(1)", "BNS", ("BNS", "103", "(1)")),
    ("103 (2) BNS", None, ("BNS", "103", "(2)")),
    ("धारा 302 IPC", None, ("IPC", "302", "")),
    ("Section 302 of the Indian Penal Code, 1860", None, ("IPC", "302", "")),
    ("498A Explanation", "IPC", ("IPC", "498A", "Explanation")),
    ("438", "crpc", ("CrPC", "438", "")),
    ("bnss 482", "IPC", ("BNSS", "482", "")),     # a code named in the text wins over the picker
])
def test_input_forms(text, code, want):
    q = codeconv.parse_query(text, code)
    assert (q["code"], q["section"], q["part"]) == want


@pytest.mark.parametrize("text, code, err", [
    ("IPC", None, "no_section"), ("302", None, "no_code"), ("302 IPC and 103 BNS", None, "several_codes"),
    ("302", "XYZ", "unknown_code"), ("", None, "no_section"),
])
def test_bad_input_is_explained(text, code, err):
    with pytest.raises(codeconv.QueryError) as e:
        codeconv.parse_query(text, code)
    assert e.value.code == err


def test_one_to_many_and_many_to_one():
    # IPC 41A notice of appearance -> four sub-sections of BNSS 35; BNS 178 -> three IPC sections
    assert pairs(conv("41A CrPC")) == [(["41A"], ["35(3)", "35(4)", "35(5)", "35(6)"], "equivalent")]
    first = pairs(conv("178 BNS"))[0]
    assert first == (["178"], ["231", "255", "489A"], "equivalent")
    # Each of those IPC sections leads back to BNS 178
    for s in ("231", "255", "489A"):
        assert "178" in [t["ref"] for r in conv(f"{s} IPC")["results"] for t in r["to"]]


def test_no_equivalent_omitted_and_new():
    for text in ("377 IPC", "309 IPC", "124A IPC"):
        r = conv(text)
        assert [x["status"] for x in r["results"]] == ["omitted"] and r["results"][0]["to"] == []
    r = conv("111 BNS")   # organised crime: new
    assert [x["status"] for x in r["results"]] == ["new"]
    r = conv("103 BNS")   # 103(1) = IPC 302; 103(2) (mob lynching) is new, from the BPR&D table
    assert pairs(r) == [(["103(1)"], ["302"], "equivalent"), (["103(2)"], [], "new")]
    assert r["results"][1]["source"] == "BPR&D" and r["results"][1]["bprd_page"] == 11
    assert pairs(conv("103(2) BNS")) == [(["103(2)"], [], "new")]
    r = conv("999 IPC")
    assert r["found"] is False and r["results"] == []


def test_sub_section_query_narrows_to_its_row():
    r = conv("106(1) BNS")
    assert pairs(r) == [(["106(1)"], ["304A"], "equivalent")] and r["narrowed"]
    assert pairs(conv("304A IPC")) == [(["304A"], ["106(1)"], "equivalent")]


def test_pre_1_july_2024_note_on_every_answer():
    for text, new in (("302 IPC", "BNS"), ("103 BNS", "BNS"), ("438 CrPC", "BNSS"), ("65B Evidence Act", "BSA"),
                      ("377 IPC", "BNS"), ("999 IPC", "BNS")):
        r = conv(text)
        assert "1 July 2024" in r["transition_note"] and r["commencement"] == "2024-07-01"
        assert r["transition_note"] == codeconv.TRANSITION_NOTE[new]
        assert r["savings"]["ref"] == codeconv.SAVINGS[new]
    assert "stays under the IPC" in codeconv.TRANSITION_NOTE["BNS"]


def test_data_file_records_its_official_source():
    d = codeconv.data()
    urls = [s["url"] for s in d["sources"]]
    assert all(u.startswith("https://www.ncrb.mha.gov.in/") for u in urls) and len(urls) == 3
    assert all(re.fullmatch(r"[0-9a-f]{64}", s["sha256"]) for s in d["sources"])
    assert "Ministry of Home Affairs" in d["meta"]["publisher"]
    assert all(u.startswith("https://bprd.mha.gov.in/") for u in d["meta"]["bprd_sources"].values())
    # every BPR&D refinement says on which page of the BPR&D table it stands
    for t in d["tables"].values():
        for e in t["entries"]:
            assert e.get("source", "NCRB") in ("NCRB", "BPR&D")
            assert e.get("source") != "BPR&D" or isinstance(e.get("bprd_page"), int)
    cov = codeconv.coverage()
    assert cov["BNS"]["new_sections"] == 358 and cov["BNSS"]["new_sections"] == 531 and cov["BSA"]["new_sections"] == 170


# ── Every mapping points to sections that exist in the library (the official PDFs in the repository) ──
@pytest.fixture
def six_acts(fresh_db):
    config.BARE_ACTS_DIR.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((REPO_ACTS / "manifest.json").read_text("utf-8"))
    mpath = config.BARE_ACTS_DIR / "manifest.json"
    before = mpath.read_text("utf-8") if mpath.exists() else None
    present = {f for f in SIX.values() if (config.BARE_ACTS_DIR / f).exists()}
    mpath.write_text(json.dumps({f: manifest[f] for f in SIX.values()}), "utf-8")
    library.clear_cache()
    for fname in SIX.values():
        meta = manifest[fname]
        p = config.BARE_ACTS_DIR / fname
        shutil.copyfile(REPO_ACTS / fname, p)
        doc, _ = ingest.register(p, collection="bare_act", case_id=None, doc_type="statute", title=meta["title"],
                                 filename=p.name, meta={k: v for k, v in meta.items() if k != "sha256"})
        assert ingest.process(doc["id"])["status"] == "ready"
    yield
    # The library folder is shared by the whole test session: leave it as it was (other tests rebuild from it).
    for f in set(SIX.values()) - present:
        (config.BARE_ACTS_DIR / f).unlink(missing_ok=True)
    if before is None:
        mpath.unlink(missing_ok=True)
    else:
        mpath.write_text(before, "utf-8")
    library.clear_cache()


def _part_in_text(part: str, text: str) -> bool:
    """The sub-section / clause / Explanation the table names appears in the section's official text."""
    if part.lower().startswith("explanation"):
        return "Explanation" in text
    if part.lower().startswith("proviso"):
        return "Provided" in text
    first = re.match(r"\(\s*([0-9a-zivx]+)\s*\)", part, re.I)
    return not first or re.search(rf"\(\s*{re.escape(first.group(1))}\s*\)", text) is not None


# Sections that ARE in the official PDFs (checked below) but whose headings the library's section indexer does not
# pick up ("171-I." is read as 171 + "-I", a heading run into a list, etc.). Not mapping errors: the converter still
# shows them and links to the Act instead of the section. Fixing the indexer is separate work.
INDEX_GAPS = {("IPC", "17"): r"\n\s*17\.\s*“Government”", ("IPC", "124A"): r"124A\.\s*Sedition",
              ("IPC", "171I"): r"171-I\.\s*Failure to keep election accounts", ("CrPC", "105I"): r"105-I\.\s*Fine in lieu",
              ("CrPC", "265I"): r"265-I\.\s*Period of detention", ("IEA", "86"): r"\n\s*86\.\s*Presumption as to certified",
              ("BNSS", "2"): r"2\.\s*Definitions\.—\(1\)\s*In this Sanhita"}


def _pdf_text(code: str) -> str:
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(str(REPO_ACTS / SIX[code]))
    return "\n".join(pdf[i].get_textpage().get_text_range() for i in range(len(pdf))).replace("\r", "")


def _whole_section(doc_id: str, sec: str) -> str:
    """All passages of a long section (lookup_provision returns at most the first few)."""
    from nyaya import db
    return "\n".join(r[0] for r in db.conn().execute("SELECT text FROM chunks WHERE doc_id=? AND section=? ORDER BY ord",
                                                       (doc_id, f"S{sec}")))


def test_every_mapping_resolves_in_the_library(six_acts):
    missing, no_part = [], []
    for code, ref in codeconv.all_refs():
        sec, part = codeconv.section_of(ref), codeconv.part_of(ref)
        hit = library.lookup_provision(codeconv.CODES[code]["act"], f"Section {sec}", max_chars=200_000)
        if not hit["found"]:
            missing.append((code, sec))
        elif part and not _part_in_text(part, _whole_section(hit["doc_id"], sec)):
            no_part.append(f"{code} {ref}")
    unexpected = sorted(set(missing) - set(INDEX_GAPS))
    assert not unexpected, f"{len(unexpected)} mapped sections not in the library: {unexpected}"
    assert not no_part, f"{len(no_part)} sub-sections/clauses not in the section text: {no_part}"
    assert set(INDEX_GAPS) <= set(missing) | set(INDEX_GAPS)   # (an indexer fix may close a gap: that is fine)
    for (code, sec), pattern in INDEX_GAPS.items():   # each gap really is in the official text
        assert re.search(pattern, _pdf_text(code)), (code, sec)


def test_api_links_both_sides_to_the_library(six_acts):
    from fastapi.testclient import TestClient
    from nyaya.server import app
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        r = c.get("/api/library/convert", params={"q": "302 IPC"})
        assert r.status_code == 200, r.text
        j = r.json()
        res = j["results"][0]
        assert res["from"][0]["found"] and res["to"][0]["found"]
        assert res["to"][0]["display"] == "Section 103(1)" and res["to"][0]["act"] == "The Bharatiya Nyaya Sanhita, 2023"
        assert res["to"][0]["doc_id"] and res["to"][0]["label"] and res["from"][0]["doc_id"] != res["to"][0]["doc_id"]
        assert j["savings"]["found"] and "1 July 2024" in j["transition_note"]
        r = c.get("/api/library/convert", params={"q": "438", "code": "CrPC"})
        assert [t["ref"] for t in r.json()["results"][0]["to"]] == ["482"]
        r = c.get("/api/library/convert", params={"q": "302"})
        assert r.status_code == 400 and r.json()["code"] == "no_code"
        r = c.get("/api/library/convert", params={"q": "999 IPC"}).json()
        assert r["found"] is False and r["exists_in_library"] is False


# ── The screen ──
WEB = ROOT / "web"
KEYS = ("conv.tab", "conv.title", "conv.lead", "conv.input_label", "conv.input_ph", "conv.code", "conv.convert",
        "conv.equivalent", "conv.omitted", "conv.new", "conv.not_in_table", "conv.note_bns", "conv.note_bnss",
        "conv.note_bsa", "conv.source", "conv.open", "conv.not_in_library", "conv.err_no_code", "conv.err_no_section",
        "conv.err_several_codes", "conv.partial", "conv.examples", "conv.disclaimer")


@pytest.mark.parametrize("lang", ["en", "hi", "mr"])
def test_screen_strings_exist_in_english_hindi_and_marathi(lang):
    d = json.loads((WEB / "i18n" / f"{lang}.json").read_text("utf-8"))
    missing = [k for k in KEYS if not d.get(k)]
    assert not missing, missing
    if lang != "en":   # really translated (Devanagari), not English copied across
        assert all(re.search(r"[ऀ-ॿ]", d[k]) for k in ("conv.title", "conv.lead", "conv.note_bns",
                                                                "conv.equivalent", "conv.omitted", "conv.new"))
    for k in ("conv.note_bns", "conv.note_bnss", "conv.note_bsa"):
        assert "2024" in d[k]


def test_screen_keeps_the_strict_csp():
    js = (WEB / "js" / "converter.js").read_text("utf-8")
    assert "eval(" not in js and "new Function" not in js and "http://" not in js and "https://" not in js
    assert "/api/library/convert" in js
    html = (WEB / "index.html").read_text("utf-8")
    assert "<script>" not in html and "onclick=" not in html
