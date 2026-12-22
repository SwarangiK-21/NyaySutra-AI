"""Build data/code_converter/correspondence.json from the official correspondence tables.

Source (primary): the "Corresponding Section Table" pages of the National Crime Records Bureau (Ministry of Home
Affairs) "New Criminal Laws" portal — one table each for BNS↔IPC, BNSS↔CrPC and BSA↔Indian Evidence Act:
    https://www.ncrb.mha.gov.in/uploads/SankalanPortal/SectionTableBNS.html
    https://www.ncrb.mha.gov.in/uploads/SankalanPortal/SectionTableBNSS.html
    https://www.ncrb.mha.gov.in/uploads/SankalanPortal/SectionTableBSA.html
Where NCRB gives a whole new section and the Bureau of Police Research & Development (MHA) "Correspondence Table and
Comparison Summary" splits it by sub-section (e.g. BNS 103(1) = IPC 302, BNS 103(2) new), the sub-sections are taken
from the BPR&D table; those refinements are listed by hand in data/code_converter/refinements.json, each with its
page in the BPR&D document, and never inferred from titles.

Usage (offline, from saved copies of the pages):
    python scripts/build_code_correspondence.py SectionTableBNS.html SectionTableBNSS.html SectionTableBSA.html

Nothing here guesses: a row the parser cannot read is printed and the build fails.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "code_converter" / "correspondence.json"
REFINEMENTS = ROOT / "data" / "code_converter" / "refinements.json"

TABLES = {  # file stem -> (new code, old code, NCRB page)
    "SectionTableBNS": ("BNS", "IPC"),
    "SectionTableBNSS": ("BNSS", "CrPC"),
    "SectionTableBSA": ("BSA", "IEA"),
}
NCRB_BASE = "https://www.ncrb.mha.gov.in/uploads/SankalanPortal/"
RETRIEVED = "2026-12-16"   # when the saved copies of the NCRB pages and BPR&D PDFs were downloaded

_SEC = r"\d{1,3}[A-Z]{0,3}"
_SUB = r"(?:\s*\(\s*[0-9a-zivx]{1,5}\s*\))"
NEW_MARK = re.compile(r"^new\s*(section|sub-?\s*section|clause|sub-?\s*clause|provision|explanation|proviso)?\b", re.I)
DELETED = re.compile(r"^(deleted|omitted|repealed)\b", re.I)


def _clean(s: str) -> str:
    s = html.unescape(re.sub(r"<[^>]+>", "", s)).replace("\xa0", " ")
    s = s.replace("–", "-").replace("—", "-").replace("―", "-")
    return re.sub(r"\s+", " ", s).strip()


def table_rows(page: str) -> list[tuple[list[str], list[str]]]:
    body = page[page.find("<tbody"):page.find("</tbody>")]
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
        cells = [[p for p in (_clean(x) for x in re.findall(r"<p[^>]*>(.*?)</p>", td, re.S)) if p]
                 for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(cells) != 2:
            raise ValueError(f"row without two cells: {tr[:200]}")
        rows.append((cells[0], cells[1]))
    return rows


def norm_ref(s: str) -> str:
    """'189 (2)' -> '189(2)', '171-I' -> '171I', '65B (3) (a)' -> '65B(3)(a)', '14-' -> '14'."""
    s = s.strip().rstrip(".")
    s = re.sub(r"^(\d+)-([A-Z]+)\b", r"\1\2", s)
    s = re.sub(r"^(\d+)-$", r"\1", s)
    return re.sub(r"\s+", "", s)


# A provision as the tables write it, at the start of a paragraph.
_HEAD = re.compile(rf"^(?P<ref>{_SEC}(?:-[A-Z]+)?(?:{_SUB})*)(?:\s*-\s*(?P<to>{_SEC}?(?:{_SUB})+))?(?P<rest>.*)$")


def parse_side(paras: list[str], *, current: str | None = None) -> tuple[list[str], str | None, bool, bool, list[str]]:
    """-> (refs, section heading number, is_new, is_deleted, unread paragraphs)."""
    refs, head, new, deleted, unread = [], None, False, False, []
    for p in paras:
        p2 = re.sub(r"\(\s*change\s*\)", "", p, flags=re.I).strip()
        if NEW_MARK.match(p2):
            new = True
            continue
        if DELETED.match(p2):
            deleted = True
            continue
        m = re.match(rf"^Explanation(?:\s+(\d+))?\s+(?:to|of)\s+(?:section\s+|s\.\s*)?({_SEC}(?:{_SUB})*)\.?$", p2, re.I)
        if m:
            refs.append(norm_ref(m.group(2)) + " Explanation" + (f" {m.group(1)}" if m.group(1) else ""))
            continue
        if re.match(r"^Explanation\.?$", p2, re.I):
            sec = re.match(_SEC, head).group(0) if head else current
            if not sec:
                unread.append(p)
            else:
                refs.append(f"{sec} Explanation")
            continue
        p2 = re.sub(rf"^({_SEC})\s+(\d{{1,2}})\s*(\(\w{{1,4}}\))", r"\1(\2)\3", p2)   # "65B 5 (b)" -> "65B(5)(b)"
        m = _HEAD.match(p2)
        if not m or not re.match(r"^\d", p2):
            if re.search(r"\d", p2) and not p2.startswith(("(", "-")):
                unread.append(p)   # headings ("Cheating by personation") and notes ("(reference ... removed)") are fine
            continue
        ref, rest = norm_ref(m.group("ref")), m.group("rest").strip()
        if m.group("to"):   # "396(1) - 396(6)"
            to = norm_ref(m.group("to"))
            base = re.match(_SEC, ref).group(0)
            if not to.startswith(base):
                to = base + to
            ref = f"{ref}-{to[len(base):]}"
        part = re.match(r"^\.\s*(Explanation|Proviso)(?:\s+(\d+))?\.?$", rest, re.I)   # "498A. Explanation", "22. Proviso 1"
        if part:
            refs.append(f"{ref} {part.group(1).capitalize()}" + (f" {part.group(2)}" if part.group(2) else ""))
            continue
        if rest.startswith(".") and "(" not in ref and head is None and not refs:
            head = ref          # "103. Punishment for murder." — a section heading
            refs.append(ref)
            continue
        # "309 (1)(2)(3)", "35(3), 35(4) 35(5), 35(6)", "65B (3) (a) by a combination ..."
        more = re.findall(rf"(?:^|[,\s])({_SEC}{_SUB}+)", p2)
        if len(more) > 1 and all(re.match(_SEC, x) for x in more):
            refs.extend(norm_ref(x) for x in more)
        else:
            refs.append(ref)
    return refs, head, new, deleted, unread


def _strip_sub_dupes(refs: list[str]) -> list[str]:
    """['103', '103(1)'] (a heading and its first sub-section on one row) -> ['103(1)']."""
    out = []
    for r in refs:
        if any(o != r and o.startswith(r + "(") for o in refs):
            continue
        if r not in out:
            out.append(r)
    return out


def parse_table(rows, new_code: str, old_code: str) -> tuple[list[dict], list[str]]:
    entries, problems = [], []
    current_new = None   # last new section heading (for a bare "Explanation" row)
    pending_head, pending_title = None, ""  # a heading row with nothing on the old side, waiting for its sub-section rows
    for i, (left, right) in enumerate(rows):
        lrefs, lhead, lnew, ldel, lunread = parse_side(left, current=current_new)
        marked = []
        if lhead and len(lrefs) > 1 and not _sub_rows_follow(rows, i, lhead):
            # "173. Information in cognizable cases. / 173(1)(ii) / 173(3)" with no sub-section rows after it: the
            # sub-sections only mark what changed; the row maps the whole section.
            marked, lrefs = [r for r in lrefs if r != lhead], [lhead]
        rrefs, _, rnew, rdel, runread = parse_side(right)
        if lhead:
            current_new = re.match(_SEC, lhead).group(0)
        if not rrefs and not rnew and (not lrefs and not ldel or ldel or lrefs == [f"{current_new} Explanation"]):
            continue   # chapter / part headings, a deleted chapter heading, an "Explanation" sub-heading
        if lunread and lrefs or runread and rrefs:
            problems.append(f"{new_code}: partly unread row {left} | {right}")
        if pending_head and not (lrefs and lrefs[0].startswith(pending_head + "(")) and not ldel:
            entries.append(_blank(pending_head, pending_title))   # filled from BPR&D (refinements.json) or reported
            pending_head = None
        if lrefs and not rrefs and not rnew and not ldel:
            if len(lrefs) == 1 and "(" not in lrefs[0]:
                pending_head, pending_title = lrefs[0], _title(left)
                continue
            problems.append(f"{new_code}: new side without old side {left} | {right}")
            continue
        if pending_head and lrefs and lrefs[0].startswith(pending_head + "("):
            pending_head = None
        new = [] if ldel else _strip_sub_dupes(lrefs)
        old = [] if rnew else list(dict.fromkeys(rrefs))
        if not new and not old:
            problems.append(f"{new_code}: empty row {left} | {right}")
            continue
        if ldel and not old:
            problems.append(f"{new_code}: deleted row with no old provision {left} | {right}")
            continue
        entries.append({"new": new, "old": old,
                        "new_title": _title(left), "old_title": _title(right),
                        "changed": any(re.search(r"\(\s*change\s*\)", p, re.I) for p in left),
                        **({"changed_parts": marked} if marked else {})})
    if pending_head:
        entries.append(_blank(pending_head, pending_title))
    return entries, problems


def _sub_rows_follow(rows, i: int, head: str) -> bool:
    """Whether the next row that is not a "Deleted" row is a sub-section row of section `head`."""
    for left, _ in rows[i + 1:]:
        if any(DELETED.match(p) for p in left):
            continue
        return bool(left) and bool(re.match(rf"^{re.escape(head)}\s*\(", left[0]))
    return False


def _blank(ref: str, title: str) -> dict:
    """A new section the NCRB table lists with nothing on the old side and no sub-section rows."""
    return {"new": [ref], "old": [], "new_title": title, "old_title": "", "changed": True, "ncrb_blank": True}


def _title(paras: list[str]) -> str:
    for p in paras:
        m = re.match(rf"^{_SEC}(?:-[A-Z]+)?\.\s*(.+)$", p)
        if m:
            return re.sub(r"\(\s*change\s*\)", "", m.group(1), flags=re.I).strip().rstrip(".")
    return ""


def apply_refinements(code: str, entries: list[dict], refinements: list[dict]) -> list[str]:
    problems = []
    for rf in refinements:
        hit = [e for e in entries if e["new"] == [rf["replace"]["new"]] and e["old"] == rf["replace"]["old"]]
        if len(hit) != 1:
            problems.append(f"{code}: refinement does not match exactly one NCRB row: {rf['replace']}")
            continue
        i = entries.index(hit[0])
        title = hit[0]["new_title"]
        repl = [{"new": r["new"], "old": r["old"], "new_title": title, "old_title": hit[0]["old_title"] if r["old"] else "",
                 "changed": hit[0]["changed"], "source": "BPR&D", "bprd_page": rf["bprd_page"],
                 **({"note": r["note"]} if r.get("note") else {})}
                for r in rf["with"]]
        entries[i:i + 1] = repl
    for e in entries:
        if e.pop("ncrb_blank", False):
            problems.append(f"{code} {e['new']}: NCRB gives no old provision and no sub-sections; add it to refinements.json")
    return problems


def main(paths: list[str]) -> int:
    refinements = json.loads(REFINEMENTS.read_text("utf-8")) if REFINEMENTS.exists() else {"codes": {}}
    out = {"tables": {}, "sources": []}
    problems: list[str] = []
    for p in map(Path, paths):
        new_code, old_code = TABLES[p.stem]
        raw = p.read_bytes()
        entries, probs = parse_table(table_rows(raw.decode("utf-8")), new_code, old_code)
        problems += probs
        problems += apply_refinements(new_code, entries, refinements["codes"].get(new_code, []))
        out["tables"][new_code] = {"old_code": old_code, "entries": entries}
        out["sources"].append({"code": new_code, "url": NCRB_BASE + p.name, "sha256": hashlib.sha256(raw).hexdigest()})
    for pr in problems:
        print("PROBLEM:", pr)
    if problems:
        return 1
    out = {"meta": {
        "title": "Correspondence of the old and new criminal codes (IPC-BNS, CrPC-BNSS, Indian Evidence Act-BSA)",
        "publisher": "National Crime Records Bureau, Ministry of Home Affairs (New Criminal Laws portal, "
                     "'Corresponding Section Table' for each code)",
        "refinements": "Sub-section detail and four rows NCRB leaves blank from the Bureau of Police Research & "
                       "Development (MHA) 'Correspondence Table and Comparison Summary' (see refinements.json).",
        "bprd_sources": refinements.get("bprd_sources", {}),
        "retrieved": RETRIEVED,
        "format": "Each entry maps the provisions in 'new' to those in 'old'. An empty 'old' is a new provision; an "
                  "empty 'new' is an old provision the new code omits. A reference is a section number with any "
                  "sub-section, clause or 'Explanation', e.g. 103(1), 498A Explanation, 35(3).",
    }, **out}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", "utf-8")
    for code, t in out["tables"].items():
        print(code, len(t["entries"]), "rows")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
