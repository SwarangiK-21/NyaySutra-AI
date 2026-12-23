"""Build data/offence_schedule/schedule.json: is an offence cognizable, is it bailable, and which court tries it.

Source: Part I of the First Schedule of the official India Code copies already in the library — the CrPC 1973 (offences
under the IPC) and the BNSS 2023 (offences under the BNS). State amendments printed after the CrPC schedule are left
out. The columns are read from the position of the words on the page, never from the running text, and "Ditto" is
replaced by the entry above it in the same column.

Usage:  python scripts/build_offence_schedule.py

Nothing here guesses: a row whose "bailable" or "cognizable" entry is not one the parser knows is printed and the build
fails.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import pypdfium2 as pdfium

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "data" / "library" / "bare_acts"
OUT = ROOT / "data" / "offence_schedule" / "schedule.json"

# offences under -> (schedule of, file, first page, last page)
TABLES = {
    "IPC": ("CrPC", "the_code_of_criminal_procedure_1973.pdf", 196, 223),
    "BNS": ("BNSS", "the_bharatiya_nagarik_suraksha_sanhita_2023.pdf", 175, 221),
}
_SECTION = re.compile(r"^\d{1,3}[A-Z]{0,2}(?:\(\w{1,4}\))*$")


def words(page) -> list[tuple[float, float, float, str]]:
    """(left, top, right, text) in the order the PDF writes them. A gap inside a word ("f ine") is closed."""
    tp, height, out, cur = page.get_textpage(), page.get_height(), [], None
    for i in range(tp.count_chars()):
        c = tp.get_text_range(i, 1)
        if not c.strip():
            cur = None
            continue
        left, bottom, right, top = tp.get_charbox(i, loose=True)
        y = height - top
        if cur and abs(cur[1] - y) < 4 and -6 < left - cur[2] < 2:
            cur[2], cur[3] = right, cur[3] + c
        else:
            cur = [left, y, right, c]
            out.append(cur)
    return [tuple(w) for w in out]


def rulers(page) -> list[tuple[float, list[float]]]:
    """[(y, left edges of the six columns)] for every ruled line across the table, top first."""
    height, segs = page.get_height(), []
    for o in page.get_objects():
        if o.type == 2:
            left, bottom, right, top = o.get_bounds()
            if right - left > 20 and top - bottom < 3:
                segs.append((height - top, left))
    segs.sort()
    groups: list[list[tuple[float, float]]] = []
    for y, left in segs:
        if groups and y - groups[-1][0][0] < 3:
            groups[-1].append((y, left))
        else:
            groups.append([(y, left)])
    out = []
    for g in groups:
        lefts: list[int] = []
        for x in sorted(round(x) for _, x in g):
            if not lefts or x - lefts[-1] > 3:
                lefts.append(x)
        if len(lefts) == 6:
            out.append((g[0][0], lefts))
    return out


def _split(ws: list, n: int, upper: list[float], lower: list[float] | None = None, at: float = 0) -> list[dict]:
    """The page's table rows, read with these column edges (`lower` from height `at` down)."""
    out, prev_col = [], 9
    for left, y, _, text in ws:
        if y < 40 or (y > 715 and text == str(n)):     # page number
            continue
        edges = lower if lower and y >= at else upper
        col = max(i for i, e in enumerate(edges) if i == 0 or left >= e - 3) + 1
        if not out or col < prev_col:
            out.append({"page": n, "cells": {}})
        out[-1]["cells"].setdefault(col, []).append(text)
        prev_col = col
    return out


def _unreadable(rows_: list[dict]) -> int:
    return sum(1 for r in rows_ for k, what in ((4, "cognizable"), (5, "bailable"))
               if not (_DITTO.match(v := _MARK.sub("", _join(r["cells"].get(k, []))).strip("[] .")) or kind(v, what)))


def rows(doc, first: int, last: int) -> list[dict]:
    """Table rows as the PDF writes them: the cells of one row follow each other, column by column. Header and entries
    can sit on different columns, and on a few pages the columns shift part-way down, so each page is read with the ruled columns (and
    the place where they change) that leave the fewest unreadable cells."""
    out, edges = [], None
    for n in range(first, last + 1):
        page = doc[n - 1]
        choices = [e for _, e in rulers(page)] or [edges]
        ws = words(page)
        best = min((_split(ws, n, e) for e in choices), key=_unreadable)
        shifts = [_split(ws, n, a, b, at) for a in choices for b in choices if a != b
                  for at in sorted({round(w[1]) for w in ws if w[0] < choices[0][1]})]
        best = min([best, *shifts], key=_unreadable)
        edges = choices[-1]
        out += best
    return out


def _join(ws: list[str]) -> str:
    return re.sub(r"\s+", " ", " ".join(ws).replace("\ufffe ", "-").replace("\ufffe", "-").replace("\u00ad ", "")).strip()


_DITTO = re.compile(r"^ditto$", re.I)
_MARK = re.compile(r"\b\d\s*(?=\[)")          # the footnote number before an amended entry: "1 [Non-bailable]"

# Rows the printed table runs together. (section, words the offence starts with) -> the rows as printed, checked by eye.
SPLIT = {("IPC", "171F"): [
    ("Undue influence at an election.", "Imprisonment for one year, or fine, or both.", "Ditto", "Ditto", "Ditto"),
    ("Personation at an election.", "Ditto", "Cognizable", "Ditto", "Ditto")]}


def kind(value: str, what: str) -> str | None:
    """'yes' (bailable / cognizable), 'no', or 'depends' (on the offence abetted, attempted …); None if unreadable."""
    v = value.lower().strip(" .")
    if v.startswith("according as"):
        return "depends"
    tail = r"(?: if information relating to .*| \(only on the complaint of the victim\))?"   # the two qualified entries
    if re.fullmatch(rf"non-\s?{what}{tail}", v):
        return "no"
    return "yes" if re.fullmatch(rf"{what}{tail}", v) else None


def table(code: str) -> tuple[list[dict], list[str]]:
    schedule, name, first, last = TABLES[code]
    doc = pdfium.PdfDocument(LIB / name)
    entries, problems, dead_page, carry, started = [], [], 0, "", False
    for r in rows(doc, first, last):
        c = {i: _join(r["cells"].get(i, [])) for i in range(1, 7)}
        line = " ".join(c.values())
        if re.search(r"II\s*\.\s*[-–—]+\s*CLASSIFICATION OF OFFENCES", line):
            break
        if r["page"] == dead_page or re.match(r"\d\s*\.\s*(Ins|Subs)\b", line):   # footnotes run to the end of the page
            dead_page = r["page"]
            continue
        if c[4] == "4" and c[5] == "5":     # the row of column numbers; on one page it also holds the first section
            carry, started = c[1].removeprefix("1").strip(), True
            continue
        if not started:                     # the schedule's title and explanatory notes
            continue
        if "CHAPTER" in line or c[1] == "Section" or re.fullmatch(r"[IndiaCode ]+", line):
            continue
        c[1], carry = c[1] or carry, ""
        if not c[4] and not c[5]:           # the end of a row carried over from the previous page
            if entries and not c[1]:
                for i, key in ((2, "offence"), (3, "punishment"), (6, "court")):
                    entries[-1][key] = f"{entries[-1][key]} {c[i]}".strip()
            else:
                problems.append(f"{code} p.{r['page']}: {line[:140]}")
            continue
        if m := re.match(r"^(\d{1,3}[A-Z]{0,2}?)\s*([A-Z][a-z].*)$", c[1]):     # "231Counterfeiting,": two cells touch
            c[1], c[2] = m.group(1), f"{m.group(2)} {c[2]}"
        if c[2].endswith("Imprisonment") and c[3][:1].islower():
            c[2], c[3] = c[2].removesuffix("Imprisonment").strip(), f"Imprisonment {c[3]}"
        if not c[2] and not c[1] and entries:       # a second punishment for the offence above (repeat conviction)
            c[2] = entries[-1]["offence"]
        if not c[2] or not c[3] or not c[6] or not re.match(r"[A-Z0-9\[]", c[3]):
            problems.append(f"{code} p.{r['page']}: check {line[:160]}")
        entries.append({"section": c[1], "offence": c[2], "punishment": c[3], "cognizable": c[4], "bailable": c[5],
                        "court": c[6], "page": r["page"]})
    return resolve(code, entries, problems), problems


def resolve(code: str, raw: list[dict], problems: list[str]) -> list[dict]:
    """Sections for the rows printed without one, and the entry each "Ditto" stands for.

    An entry in square brackets was put in by a later amendment. A "Ditto" printed below it was written before that,
    so it can stand for the entry above the amended one. Both readings are worked out; where they differ, the row is
    marked "unclear" and both are kept, instead of choosing one."""
    out, section, open_bracket = [], "", False
    last = {k: {"printed": "", "before": ""} for k in ("punishment", "cognizable", "bailable", "court")}
    expanded = []
    for e in raw:
        sec = _MARK.sub("", e["section"]).replace(" ", "")
        parts = SPLIT.get((code, sec.strip("[]")))
        expanded += [{**e, "section": sec if i == 0 else "", "offence": p[0], "punishment": p[1], "cognizable": p[2],
                      "bailable": p[3], "court": p[4]} for i, p in enumerate(parts)] if parts else [{**e, "section": sec}]
    for e in expanded:
        whole = e["section"].startswith("[") or open_bracket
        joined = " ".join(str(v) for v in e.values())
        open_bracket = (open_bracket or e["section"].startswith("[")) and "]" not in joined.split("[")[-1]
        if e["section"].count("[") and "]" in " ".join(str(e[k]) for k in ("court",)):
            open_bracket = False
        sec = e["section"].strip("[]").replace("-", "")
        if re.fullmatch(r"\(\w\)", sec):       # "(b)" under "501(a)"
            sec = re.sub(r"\(.*", "", section) + sec
        if sec and not _SECTION.match(sec):
            problems.append(f"{code} p.{e['page']}: section {e['section']!r}")
        section = sec or section
        row = {"section": section, "offence": e["offence"].strip("[] "), "page": e["page"]}
        for k in last:
            text = _MARK.sub("", e[k]).strip()
            amended = whole or text.startswith("[")
            text = text.strip("[] .").strip("[] ")
            if _DITTO.match(text):
                printed, before = last[k]["printed"], last[k]["before"]
                if amended:
                    before = last[k]["before"]
            else:
                printed = before = text
            if amended:
                last[k]["printed"] = printed                       # "before" stays as it was above the amendment
                row[k] = printed
            else:
                last[k] = {"printed": printed, "before": before}
                row[k] = printed
                if k in ("cognizable", "bailable") and kind(printed, k) != kind(before, k):
                    row.setdefault("unclear", {})[k] = [printed, before]
        for k in ("cognizable", "bailable"):
            row[f"is_{k}"] = "unclear" if k in row.get("unclear", {}) else kind(row[k], k)
            if row[f"is_{k}"] is None:
                problems.append(f"{code} p.{e['page']}: section {section}: {k} = {row[k]!r}")
        out.append(row)
    return out


def settle(offences: dict[str, list[dict]]) -> None:
    """The BNSS table has no "Ditto". Where an IPC entry can be read two ways, take the reading its BNS successor (from
    the official correspondence table) has, and say so; leave it unclear if the successors disagree."""
    sys.path.insert(0, str(ROOT))
    from nyaya import codeconv
    for e in offences["IPC"]:
        for k, readings in e.get("unclear", {}).items():
            refs = [t["ref"] for r in codeconv.convert(f"{e['section']} IPC", resolve=False)["results"] for t in r["to"]]
            found = {b["section"]: b[f"is_{k}"] for b in offences["BNS"] for ref in refs
                     if codeconv.section_of(b["section"]) == codeconv.section_of(ref)
                     and codeconv._part_matches(b["section"], codeconv.part_of(ref))}
            match = [v for v in readings if {kind(v, k)} == set(found.values())]
            if match:
                e[k], e[f"is_{k}"] = match[0], kind(match[0], k)
                e.setdefault("settled_by", {})[k] = " and ".join(found)


def main() -> int:
    data, bad = {"note": "Built by scripts/build_offence_schedule.py from the official India Code PDFs. Do not edit.",
                 "sources": {}, "offences": {}}, []
    for code, (schedule, name, first, last) in TABLES.items():
        data["offences"][code], problems = table(code)
        bad += problems
        data["sources"][code] = {"schedule": schedule, "file": name, "pages": [first, last],
                                 "sha256": hashlib.sha256((LIB / name).read_bytes()).hexdigest()}
    settle(data["offences"])
    for code, rows_ in data["offences"].items():
        print(code, len(rows_), "entries,", len({r["section"] for r in rows_}), "sections,",
              sum("unclear" in r for r in rows_), "read two ways,",
              sum("unclear" in (r["is_bailable"], r["is_cognizable"]) for r in rows_), "still unclear")
    if bad:
        print("\n".join(["Could not read:", *bad]))
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
