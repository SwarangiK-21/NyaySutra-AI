"""Section headings the statute chunker used to miss, and hyphenated section numbers in citations.

Seven provisions mapped by the code converter (F8) could not be opened because their headings were not found:
IPC 17, 124A and 171-I, CrPC 105-I and 265-I, Evidence Act 86 and BNSS 2."""
from __future__ import annotations

from pathlib import Path

import pytest

from nyaya import chunking, citations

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
