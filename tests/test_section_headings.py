"""Section headings the statute chunker used to miss, and hyphenated section numbers in citations.

Seven provisions mapped by the code converter (F8) could not be opened because their headings were not found:
IPC 17, 124A and 171-I, CrPC 105-I and 265-I, Evidence Act 86 and BNSS 2."""
from __future__ import annotations

from pathlib import Path

import pytest

from nyaya import chunking, citations, parsing

ACTS = Path(__file__).resolve().parent.parent / "data" / "library" / "bare_acts"


def _nums(text: str) -> list[str]:
    return [h.num for h in chunking._find_heads(text, False)]


def test_hyphenated_letter_suffix_is_a_heading():
    text = ("171H. Illegal payments.—Whoever without authority incurs expenses.\n"
            "171-I. Failure to keep election accounts.—Whoever being required by law to keep accounts.\n"
            "172. Absconding.—Whoever absconds.\n")
    assert _nums(text) == ["171H", "171I", "172"]


def test_footnote_marker_before_the_number():
    text = ("123. Concealing.—Whoever conceals.\n"
            "10[124A. Sedition.—Whoever by words brings into hatred.\n"
            "125. Waging war.—Whoever wages war.\n")
    assert _nums(text) == ["123", "124A", "125"]


def test_missing_full_stop_before_a_quoted_defined_term():
    text = ("[14. “Servant of Government”.—The words denote any officer.]\n"
            "[17 “Government”.—The word “Government” denotes the Central Government.]\n"
            "[18. “India”.—“India” means the territory of India.]\n")
    assert _nums(text) == ["14", "17", "18"]


def test_a_footnote_numbered_1_does_not_push_out_section_2():
    text = ("1. Short title.—(1) This Sanhita may be called the Sanhita.\n"
            "2. Definitions.—(1) In this Sanhita, unless the context otherwise requires.\n"
            "1. Vide notification No. S.O. 850(E), dated 23rd February, 2024.—see Gazette.\n"
            "3. Construction of references.—Any reference shall be construed.\n"
            "4. Trial of offences.—All offences shall be tried.\n")
    assert _nums(text) == ["1", "2", "3", "4"]


def test_heading_without_a_dash_fills_a_one_number_gap():
    text = ("85C. Presumption as to certificates.—The Court shall presume.\n"
            "86. Presumption as to certified copies of foreign judicial records. The Court may presume that\n"
            "any document purporting to be a certified copy is genuine.\n"
            "87. Presumption as to books, maps and charts.—The Court may presume.\n")
    heads = chunking._find_heads(text, False)
    assert [h.num for h in heads] == ["85C", "86", "87"]
    assert heads[1].title == "Presumption as to certified copies of foreign judicial records"


def test_undashed_numbered_lines_are_not_taken_when_the_number_does_not_fit():
    text = ("5. Powers.—The Collector may do the following:\n"
            "2. The Collector shall keep a register. It shall be open.\n"
            "6. Appeals.—An appeal lies.\n"
            "7. Bar of suits.—No suit lies.\n")
    assert _nums(text) == ["5", "6", "7"]


def test_lettered_sections_keep_statutory_order():
    assert chunking._order_key("376A") < chunking._order_key("376AB") < chunking._order_key("376B") \
        < chunking._order_key("377")
    assert chunking._follows("85C", "86") and chunking._follows("86", "86A") and chunking._follows("86A", "86B")
    assert not chunking._follows("85", "87") and not chunking._follows("86A", "86C")


@pytest.mark.parametrize("text,keys", [
    ("section 65-B of the Evidence Act", ["S65B"]),
    ("Section 498-A IPC", ["S498A"]),
    ("Section 171-I of the Indian Penal Code", ["S171I"]),
    ("sections 65A and 65-B of the Evidence Act", ["S65A", "S65B"]),
    ("sections 64-71 of the Bharatiya Nyaya Sanhita", ["S64"]),   # a range, not a lettered section
])
def test_hyphenated_section_numbers_in_citations(text, keys):
    assert [r.key for r in citations.parse_refs(text)] == keys


@pytest.mark.parametrize("pdf,keys", [
    ("the_indian_penal_code_1860.pdf", ["S17", "S124A", "S171I"]),
    ("the_code_of_criminal_procedure_1973.pdf", ["S105I", "S265I"]),
    ("the_indian_evidence_act_1872.pdf", ["S86"]),
    ("the_bharatiya_nagarik_suraksha_sanhita_2023.pdf", ["S2"]),
])
def test_the_seven_missed_sections_are_found_in_the_official_pdfs(pdf, keys):
    from nyaya import parsing
    path = ACTS / pdf
    if not path.exists():
        pytest.skip(f"{pdf} is not in the library folder")
    chunks = chunking.chunk_statute(parsing._pdf(path).pages, pdf)
    found = {c.section for c in chunks}
    assert set(keys) <= found


def test_repeated_footnote_numbers_do_not_push_out_a_section():
    """Dowry Prohibition Act s. 6 and Registration Act s. 6 were stored inside section 5."""
    text = ("4. Penalty.—Whoever demands dowry.\n"
            "5. Agreement to be void.—Any agreement shall be void.\n"
            "6. Dowry to be for the benefit of the wife.—(1) Where any dowry is received.\n"
            "5. The proviso inserted by Act 4 of 1914, s. 2.—see Gazette.\n"
            "5. The words omitted by the A.O. 1937.—see Gazette.\n"
            "7. Cognizance of offences.—No court shall try.\n"
            "8. Offences to be cognizable.—The Code shall apply.\n")
    assert _nums(text) == ["4", "5", "6", "7", "8"]


def test_a_number_alone_on_its_line_is_a_heading():
    """Information Technology Act s. 43 was stored inside section 42."""
    text = ("42. Control of private key.—Every subscriber shall exercise care.\n"
            "43.\n[Penalty and compensation] for damage to computer, computer system, etc.–If any person\nwithout permission.\n"
            "44. Penalty for failure to furnish information.—If any person fails.\n")
    heads = chunking._find_heads(text, False)
    assert [h.num for h in heads] == ["42", "43", "44"]
    assert heads[1].title == "Penalty and compensation for damage to computer, computer system, etc"


def test_a_space_between_the_footnote_marker_and_the_bracket():
    text = ("46D. Credit Fund.—The Bank shall maintain a Fund.\n"
            "10 [47. Allocation of surplus profits.—After making provision for bad debts.\n"
            "48. Exemption.—(1) The Bank shall not be liable.\n")
    assert _nums(text) == ["46D", "47", "48"]


@pytest.mark.parametrize("pdf,keys", [
    ("the_information_technology_act_2000.pdf", {"S43", "S72A"}),
    ("the_dowry_prohibition_act_1961.pdf", {"S6"}),
    ("the_registration_act_1908.pdf", {"S6"}),
])
def test_sections_stored_inside_their_neighbour_are_found_in_the_official_pdfs(pdf, keys):
    from nyaya import parsing
    path = ACTS / pdf
    if not path.exists():
        pytest.skip(f"{pdf} is not in the library folder")
    assert keys <= {c.section for c in chunking.chunk_statute(parsing._pdf(path).pages, pdf)}


def test_reindex_script_changes_only_the_passages_that_differ():
    """scripts/reindex_acts.py: section 6, stored inside section 5, becomes its own passage; the others keep their ids."""
    from nyaya import db
    from scripts import reindex_acts
    db.init()
    names = {1: "Short title", 2: "Definitions", 3: "Penalty", 4: "Demand", 5: "Agreement void", 6: "Benefit of the wife",
             7: "Cognizance"}
    pages = ["\n".join(f"{n}. {t}.—The text of the provision about {t.lower()} is long enough to keep."
                       for n, t in names.items())]
    doc_id, title = db.new_id("doc_"), "The Reindex Test Act, 1961"
    new = [{c: getattr(x, c) for c in reindex_acts.COLS} for x in chunking.chunk_document(pages, "statute", title, "")]
    old = [dict(x) for x in new if x["section"] != "S6"]
    next(x for x in old if x["section"] == "S5")["text"] += "\n6. Benefit of the wife.—The text"
    with db.tx() as c:
        c.execute("INSERT INTO documents(id, title, filename, path, sha256, doc_type, collection, status, created_at) "
                  "VALUES(?,?,?,?,?,?,?,?,?)", (doc_id, title, "t.pdf", "t.pdf", doc_id, "statute", "bare_act", "ready", db.now()))
        c.executemany(f"INSERT INTO chunks(doc_id, ord, {', '.join(reindex_acts.COLS)}, emb) VALUES({','.join('?' * 11)})",
                      [(doc_id, i, *(x[k] for k in reindex_acts.COLS), b"\0" * 4) for i, x in enumerate(old)])

    def rows():
        return {r["section"]: r for r in db.conn().execute("SELECT * FROM chunks WHERE doc_id=? ORDER BY ord", (doc_id,))}
    before = rows()
    todo = reindex_acts.plan(title, {"t.pdf": pages})
    assert [t["gained"] for t in todo] == [["S6"]] and len(todo[0]["insert"]) == 2 and len(todo[0]["delete"]) == 1
    assert rows().keys() == before.keys()                      # planning writes nothing
    assert reindex_acts.backup(todo).stat().st_size > 100
    reindex_acts.apply(todo[0])
    after = rows()
    assert list(after) == [f"S{n}" for n in names] and "Benefit" not in after["S5"]["text"]
    assert all(after[s]["id"] == before[s]["id"] for s in ("S1", "S2", "S3", "S4", "S7"))
    assert reindex_acts.plan(title, {"t.pdf": pages}) == []    # a second run finds nothing to do
    with db.tx() as c:
        c.execute("DELETE FROM documents WHERE id=?", (doc_id,))


def test_a_heading_that_opens_with_another_section_is_not_a_footnote():
    """SC/ST (Prevention of Atrocities) Act ss. 18 and 19 and Probation of Offenders Act s. 19 were deleted as footnotes,
    so their text was stored inside the section before."""
    page = ("17. Preventive action.—A District Magistrate may take preventive action.\n"
            "18. Section 438 of the Code not to apply to persons committing an offence under the Act.—\n"
            "Nothing in section 438 of the Code shall apply.\n"
            "19. Section 360 of the Code or the provisions of the Probation of Offenders Act not to apply to\n"
            "persons guilty of an offence under the Act.—The provisions shall not apply.\n"
            "20. Act to override other laws.—Save as otherwise provided.\n")
    assert _nums(parsing.clean_pages([page])[0]) == ["17", "18", "19", "20"]


@pytest.mark.parametrize("footnote", [
    "4 Section 10 of Mah. 5 of 1982 reads as under:—", "1 Section 41 was renumbered as sub-section (1) of that section.",
    "3 Section 262 was substituted by Mah. 44 of 1969, s. 20.", "2. Sub-section (2) omitted by Act 104 of 1976, s. 20."])
def test_real_footnotes_are_still_removed(footnote):
    assert parsing.clean_pages([f"5. Title.—Text of the section.\n{footnote}"]) == ["5. Title.—Text of the section."]
