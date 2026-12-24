"""First Schedule lookup: bailable, cognizable, trial court. Values below were read off the official PDF pages."""
import pytest

from nyaya import db, offences


@pytest.mark.parametrize("code, ref, cognizable, bailable", [
    ("IPC", "302", {"yes"}, {"no"}), ("IPC", "304A", {"yes"}, {"yes"}), ("IPC", "304B", {"yes"}, {"no"}),
    ("IPC", "324", {"yes"}, {"yes"}), ("IPC", "353", {"yes"}, {"no"}), ("IPC", "354A", {"yes"}, {"yes"}),
    ("IPC", "354C", {"yes"}, {"yes", "no"}), ("IPC", "420", {"yes"}, {"no"}), ("IPC", "498A", {"yes"}, {"no"}),
    ("IPC", "506", {"no"}, {"yes"}), ("IPC", "109", {"depends"}, {"depends"}),
    ("BNS", "318(4)", {"yes"}, {"no"}), ("BNS", "318(2)", {"no"}, {"yes"}), ("BNS", "85", {"yes"}, {"no"}),
    ("BNS", "303(2)", {"yes", "no"}, {"no", "yes"}), ("BNS", "77", {"yes"}, {"yes", "no"}),
])
def test_known_entries(code, ref, cognizable, bailable):
    rows = offences.entries(code, ref)
    assert {r["is_cognizable"] for r in rows} == cognizable and {r["is_bailable"] for r in rows} == bailable


def test_a_ditto_below_an_amended_entry_is_not_read_blindly():
    """307 is printed "Ditto" under the later-inserted 304B, 363 under the later-substituted 354D: the two need opposite
    readings, so each is settled by the entry for its BNS successor, and the answer's source says so."""
    for ref, bailable, bns in (("307", "no", "109(1)"), ("363", "yes", "137(2)"), ("355", "yes", "133")):
        for e in offences.entries("IPC", ref):
            assert e["is_bailable"] == bailable and bns in e["settled_by"]["bailable"]
            assert "Ditto" in offences.describe("IPC", e) and bns in offences.describe("IPC", e)


def test_every_entry_is_readable_and_every_ditto_replaced():
    for code, rows in offences.data()["offences"].items():
        assert len(rows) > 450
        for e in rows:
            assert e["offence"] and e["punishment"] and e["court"], e
            assert {e["is_bailable"], e["is_cognizable"]} <= {"yes", "no", "depends"}, e
            assert not any("ditto" in e[k].lower() for k in ("punishment", "bailable", "cognizable", "court")), e


@pytest.fixture
def codes(monkeypatch):
    """The lookup without a library: the source keeps its schedule, page and text."""
    monkeypatch.setattr(offences, "_hit", lambda schedule, page, text: (schedule, page, text))
    monkeypatch.setattr(offences, "own_rules", lambda message, query: [])


@pytest.mark.parametrize("question", ["Is section 420 bailable?", "Is 420 IPC a cognizable offence?", "क्या धारा 420 जमानती है?",
                                      "कलम ४२० जामीनपात्र आहे का?".replace("४२०", "420")])
def test_a_question_gets_the_old_entry_and_its_new_counterpart(codes, question):
    found = offences.sources_for(question, "bail for cheating under section 420 IPC", [])
    assert [f[0] for f in found] == ["CrPC", "BNSS"] and [f[1] for f in found] == [217, 212]
    assert "Bailable or non-bailable: Non-bailable" in found[0][2] and "318(4)" in found[1][2]
    assert "318(2)" not in found[1][2]


def test_other_acts_get_the_general_rule_and_other_questions_nothing(codes):
    general = offences.sources_for("Is section 138 bailable?", "section 138 bailable", [])
    assert len(general) == 1 and "less than 3 years or with fine only: non-cognizable, bailable" in general[0][2]
    assert offences.sources_for("What is the punishment under section 420 IPC?", "punishment 420 IPC", []) == []
    assert offences.sources_for("What is section 437 of the CrPC on bail?", "section 437 CrPC bail", []) == []
    assert offences.sources_for("Is a lease bailable?", "lease", []) == []


def test_an_offence_can_be_asked_about_by_name(codes):
    text = "\n".join(f[2] for f in offences.sources_for("Is stalking bailable?", "stalking bailable", []))
    assert "Section 78(2)" in text and "Section 354D" in text
    assert offences.named("Is theft a bailable offence?")[0] == ("BNS", "303(2)")
    assert offences.named("Is murder bailable?")[0] == ("BNS", "103(1)")
    assert offences.named("क्या चोरी जमानती है?") == [] and offences.named("Is it bailable?") == []


def test_nothing_is_added_when_the_code_is_not_in_the_library(fresh_db):
    with db.system():
        assert offences.sources_for("Is section 420 IPC bailable?", "section 420 IPC", []) == []


@pytest.mark.parametrize("question", ["Is 420 IPC bailable?", "IPC 420 bailable or not", "kya 420 IPC jamanati hai, bailable?",
                                      "क्या 420 IPC जमानती है?", "Is 420 of the IPC cognizable?"])
def test_a_section_without_the_word_section_is_found_in_the_users_own_words(codes, question):
    found = offences.sources_for(question, question, [])      # no help from the planner's rewrite
    assert [f[0] for f in found] == ["CrPC", "BNSS"] and "Section 420" in found[0][2] and "318(4)" in found[1][2]


def test_short_form_keeps_the_sub_section_and_or_not_is_not_part_of_the_offence(codes):
    text = offences.sources_for("Is 318(4) BNS bailable?", "", [])[0][2]
    assert "Section 318(4)" in text and "318(2)" not in text
    assert offences.named("Is murder bailable or not?") == offences.named("Is murder bailable?")


def test_a_special_acts_own_bail_rule_comes_before_the_general_rule(fresh_db):
    """Section 8 of the Dowry Prohibition Act makes a two-year offence non-bailable; the general rule says the opposite."""
    from test_react import _doc
    with db.system():
        _doc("The Dowry Prohibition Act, 1961", [
            ("4", "4. Penalty for demanding dowry. Imprisonment for a term which may extend to two years."),
            ("8", "8. Offences to be cognizable for certain purposes and to be non-bailable and non-compoundable.")])
        _doc("The Bharatiya Nagarik Suraksha Sanhita, 2023", [("1", "First Schedule. Classification of offences.")])
        for q in ("Is section 4 of the Dowry Prohibition Act bailable?", "Are offences under the Dowry Prohibition Act cognizable?"):
            found = offences.sources_for(q, q, [])
            assert [h.section for h in found][0] == "S8" and "against other laws" in found[-1].text, q
        assert offences.own_rules("Is section 420 IPC bailable under the BNSS?", "") == []
    assert "do not apply the general rule against it" in offences.NOTE
