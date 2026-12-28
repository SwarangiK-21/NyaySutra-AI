"""F4 — the judgments verification table: one row per judgment, dated by the FINAL judgment. Offline.

The fixture mirrors how the Supreme Court register really holds Sushila Aggarwal v. State (NCT of Delhi): the
15 May 2018 three-judge referral order and the 29 Jan 2020 Constitution Bench judgment are two entries with the same
case number (SLP (Crl) 7281/2017) and, in the dataset, the same neutral citation (2020 INSC 106).
"""
import pytest

from nyaya import db, judgmentcheck, judgments

BASE = {"year": 2000, "title": "", "petitioner": "", "respondent": "", "scr": "", "neutral": "", "cnr": "",
        "coram": "", "author": "", "decided": "", "case_no": "", "disposal": "", "bench": "", "headnote": ""}


def _j(**kw) -> dict:
    return {**BASE, **kw}


SUSHILA_REFERRAL = _j(path="2018_6_825_852", year=2018, title="SUSHILA AGGARWAL & ORS. versus STATE (NCT OF DELHI) & ANR.",
                      scr="[2018] 6 S.C.R. 825", neutral="2020 INSC 106", decided="2018-05-15", bench="3 Judges",
                      case_no="SPECIAL LEAVE PETITION (CRIMINAL) No. 7281/2017", disposal="Dismissed",
                      headnote="Bail – whether anticipatory bail should be for a limited period – referred to a larger Bench.")
SUSHILA_FINAL = _j(path="2020_2_1_131", year=2020,
                   title="SUSHILA AGGARWAL AND OTHERS versus STATE (NCT OF DELHI) AND ANOTHER",
                   scr="[2020] 2 S.C.R. 1", neutral="2020 INSC 106", decided="2020-01-29", bench="5 Judges",
                   case_no="SPECIAL LEAVE PETITION (CRIMINAL) No. 7281/2017", disposal="Directions issued",
                   headnote="Code of Criminal Procedure, 1973 – s.438 – anticipatory bail – life and operation.")
# A matter whose two entries share only the case (diary) number: different neutral citations.
MEHTA_INTERIM = _j(path="2016_3_100_110", year=2016, title="RAJESH MEHTA versus KOTHARI TEXTILES LTD.",
                   neutral="2016 INSC 501", scr="[2016] 3 S.C.R. 100", decided="2016-03-10",
                   case_no="CIVIL APPEAL No. 4321/2015", headnote="Interim directions.")
MEHTA_FINAL = _j(path="2017_5_200_240", year=2017, title="RAJESH MEHTA versus KOTHARI TEXTILES LTD.",
                 neutral="2017 INSC 777", scr="[2017] 5 S.C.R. 200", decided="2017-08-02",
                 case_no="CIVIL APPEAL No. 4321/2015", headnote="Appeal allowed.")
# Same parties, a different matter (different case number and citation): must NOT be merged.
MEHTA_OTHER = _j(path="2019_1_50_60", year=2019, title="RAJESH MEHTA versus KOTHARI TEXTILES LTD. AND ORS.",
                 neutral="2019 INSC 12", scr="[2019] 1 S.C.R. 50", decided="2019-01-07",
                 case_no="CIVIL APPEAL No. 999/2018", headnote="Arbitration award.")


@pytest.fixture
def register(fresh_db, monkeypatch):
    judgments._cat_id.clear()
    with db.system():
        # Referral order first: a plain lookup by the shared citation used to land on it.
        assert judgments.add_to_catalogue([SUSHILA_REFERRAL, SUSHILA_FINAL, MEHTA_INTERIM, MEHTA_FINAL]) == 4
    monkeypatch.setattr(judgmentcheck, "_full_text", lambda path: "")   # headnotes only, no downloads
    yield
    judgments._cat_id.clear()


def _rows(text):
    return judgmentcheck.verify(text, fetch=False)


def test_sushila_aggarwal_is_one_row_dated_29_jan_2020(register):
    text = ("Anticipatory bail is not limited in time: Sushila Aggarwal v. State (NCT of Delhi), (2020) 5 SCC 1. "
            "The question had been referred by Sushila Aggarwal & Ors. v. State (NCT of Delhi) & Anr., (2018) 7 SCC 731, "
            "and was answered in 2020 INSC 106.")
    rows = _rows(text)
    assert len(rows) == 1
    r = rows[0]
    assert r["decided"] == "2020-01-29" and r["court"] == "Supreme Court of India"
    assert r["register_citation"] == "2020 INSC 106" and r["title"].startswith("SUSHILA AGGARWAL AND OTHERS")
    assert r["link"].endswith("/year=2020/english/2020_2_1_131_EN.pdf")
    assert "15 May 2018" in r["status"] and "referral order" in r["status"]
    table = judgmentcheck.render(rows)
    line = next(x for x in table.splitlines() if x.startswith("| SUSHILA"))
    assert "Supreme Court of India · 29 Jan 2020" in line
    assert sum(1 for x in table.splitlines() if x.startswith("| ") and "SUSHILA" in x) == 1
    assert "(2020) 5 SCC 1, (2018) 7 SCC 731, 2020 INSC 106" in line   # every citation given, on the one row
    assert "2018-05-15" not in line and "· 15 May 2018" not in line


def test_referral_order_cited_alone_shows_the_final_judgment(register):
    rows = _rows("See Sushila Aggarwal v. State (NCT of Delhi) (2018) 7 SCC 731, which referred the question.")
    assert len(rows) == 1 and rows[0]["decided"] == "2020-01-29"
    assert rows[0]["earlier"] == [{"decided": "2018-05-15", "citation": "[2018] 6 S.C.R. 825"}]


def test_case_name_without_year_is_not_ambiguous(register):
    """Two register entries of one matter used to read as "2 Supreme Court judgments match these party names"."""
    rows = _rows("Sushila Aggarwal v. State (NCT of Delhi) settled the point.")
    assert len(rows) == 1 and rows[0]["decided"] == "2020-01-29" and "match these party names" not in rows[0]["status"]


def test_shared_neutral_citation_resolves_to_the_final_judgment(register):
    row, year = judgments.find_citation("2020 INSC 106")
    assert year == 2020 and judgments._decided(row["header"]) == "2020-01-29"
    rows = _rows("The Constitution Bench in 2020 INSC 106 held so.")
    assert len(rows) == 1 and rows[0]["decided"] == "2020-01-29"


def test_rows_with_the_same_neutral_citation_are_merged(register):
    text = "Rajesh Mehta v. Kothari Textiles (2017) applies. The same rule is restated in 2017 INSC 777."
    assert len(judgmentcheck.named(text)) == 2          # a named row and a bare-citation row, one judgment
    rows = _rows(text)
    assert len(rows) == 1 and rows[0]["register_citation"] == "2017 INSC 777"
    assert rows[0]["also_cited"] == ["2017 INSC 777"]
    assert "2017 INSC 777" in judgmentcheck.render(rows).split("| RAJESH MEHTA")[1].split("|")[0]


def test_rows_with_the_same_diary_number_are_merged(register):
    """Two entries with different neutral citations but one case number are one matter: one row, final date."""
    rows = _rows("Interim directions were given in 2016 INSC 501; the appeal was decided in 2017 INSC 777.")
    assert len(rows) == 1
    assert rows[0]["decided"] == "2017-08-02" and rows[0]["case_no"] == "CIVIL APPEAL No. 4321/2015"
    assert "10 Mar 2016" in rows[0]["status"]


def test_merge_keeps_different_matters_apart(register):
    with db.system():
        judgments.add_to_catalogue([MEHTA_OTHER])
    finals = judgments.collapse(judgments.find_case(["mehta", "kothari", "textiles"]))
    assert sorted(judgments._decided(f["header"]) for f in finals) == ["2017-08-02", "2019-01-07"]
    rows = _rows("Interim directions were given in 2016 INSC 501. Arbitration: 2019 INSC 12.")
    assert sorted(r["decided"] for r in rows) == ["2017-08-02", "2019-01-07"]


def test_collapse_groups_by_citation_or_case_number_and_picks_the_latest():
    def entry(label, decided, case_no, section, title="SUSHILA AGGARWAL versus STATE (NCT OF DELHI)"):
        return {"label": label, "title": title, "header": f"{title} — Supreme Court of India | {label} | decided {decided}",
                "chapter": decided[:4], "section": section, "text": f"Case: {title}\nCase number: {case_no}\nCNR: Y"}
    a = entry("2020 INSC 106", "2018-05-15", "SLP (CRL) 7281/2017", "a")
    b = entry("2020 INSC 106", "2020-01-29", "SLP (CRL) 7281/2017", "b")
    c = entry("2016 INSC 1", "2016-01-01", "CA 1/2015", "c", "RAJESH MEHTA versus KOTHARI")
    d = entry("2017 INSC 2", "2017-01-01", "CA 1/2015", "d", "RAJESH MEHTA AND ORS. versus KOTHARI LTD.")
    e = entry("2019 INSC 3", "2019-01-01", "CA 9/2018", "e", "RAJESH MEHTA versus KOTHARI")
    f = entry("2018 INSC 4", "2018-01-01", "CA 1/2015", "f", "GOVIND SARAN versus COMMISSIONER")   # number clash only
    out = judgments.collapse([a, b, c, d, e, f])
    assert [o["section"] for o in out] == ["b", "d", "e", "f"]
    assert [x["section"] for x in out[0]["earlier"]] == ["a"] and out[2]["earlier"] == out[3]["earlier"] == []


def test_describe_case_names_the_final_judgment(register):
    said = judgments.describe_case(name="Sushila Aggarwal v. State (NCT of Delhi)",
                                   parties=(["sushila", "aggarwal"], ["nct", "delhi"]))
    assert "decided 2020-01-29" in said and "2 Supreme Court judgments" not in said
    assert "decided 2020-01-29" in judgments.describe_case(citation="2020 INSC 106")


def test_bracketed_and_others_party_names_are_read():
    names = judgmentcheck.named("Sushila Aggarwal & Ors. v. State (NCT of Delhi) & Anr., (2020) 5 SCC 1, para 7.")
    assert names[0]["name"] == "Sushila Aggarwal v. State (NCT of Delhi)"
    assert names[0]["parties"] == (["sushila", "aggarwal"], ["nct", "delhi"])
    assert (names[0]["year"], names[0]["citation"], names[0]["paras"]) == (2020, "(2020) 5 SCC 1", [7])
    assert judgmentcheck.named("Petitioner v. Respondent (in person)") == []


@pytest.mark.parametrize("iso,shown", [("2020-01-29", "29 Jan 2020"), ("2018-05-15", "15 May 2018"), ("", ""),
                                       ("2020", "2020")])
def test_dates_are_shown_as_law_reports_write_them(iso, shown):
    assert judgmentcheck._date(iso) == shown


def test_a_bare_section_takes_the_act_the_answer_gives_it_elsewhere():
    from nyaya import lawcheck
    text = ("Apply under Section 482 of the BNSS. [1]\n"
            "- Section 482(4) says this section does not apply to an accusation under Section 65 or Section 70(2) of the BNS. [1]\n"
            "- **Section 531, BNSS (central law):** Repeals the CrPC. [10]\n"
            "- **Section 438, CrPC:** relevant where the Section 531 saving applies. [2]")
    got = {(c["label"], c["act"]) for c in lawcheck.cited(text)}
    bnss, bns = "Bharatiya Nagarik Suraksha Sanhita", "Bharatiya Nyaya Sanhita"
    assert got == {("Section 482", bnss), ("Section 482(4)", bnss), ("Section 65", bns), ("Section 70(2)", bns),
                   ("Section 531", bnss), ("Section 438", "Code of Criminal Procedure")}


def test_a_section_given_to_two_acts_is_not_settled_by_the_other_mentions():
    from nyaya import lawcheck
    text = "Section 85 of the BNS applies.\nSection 85 of the IT Act is different.\nUnder the BNS, see also Section 85."
    assert [(c["label"], c["act"]) for c in lawcheck.cited(text)] == [
        ("Section 85", "Bharatiya Nyaya Sanhita"), ("Section 85", "Information Technology Act")]
