"""Track B: the UGC tables the knowledge graph reads — uni-codes, O/L + aptitude requirements, intakes.

Each table is found by its content (not by page number), read with PyMuPDF's table finder, and its cell
text rebuilt from the page words (book.cell_text). Names are printed in capitals in some tables and
lose their spaces in others, so every name is matched against last year's files (the template) to get
its usual spelling; a name not seen before keeps the book's wording in title case and is listed as new.

`render_files` writes the three Markdown files in the exact layout the table parser
(knowledge_graph.parse_tables) expects, by taking last year's files as templates and replacing their
tables and year strings. `write_csvs` keeps every table as a CSV too, exactly as printed (with `C*`).
"""

from __future__ import annotations

import csv
import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path

from .book import Book, HandbookError, clean_cell

UNI_CODE_RE = re.compile(r"^\d{3}[A-Z]$")
CODES_RE = re.compile(r"^\d{3}[A-Z](\s*/\s*\d{3}[A-Z])*$")
COURSE_CODE_RE = re.compile(r"^\d{3}$")
GRADE_RE = re.compile(r"^[ABCS]\*?$")
OL_COLUMNS = ("Sinhala Language & Literature", "English", "Mathematics", "Science",
              "Tamil Language & Literature")

UNI_FILE = "ugc_uni_codes_{key}.md"
OL_FILE = "ugc_ol_requirements_and_aptitude_tests_{key}.md"
ANNEX_FILE = "ugc_annex_a_b_intake_distribution_{key}.md"

SMALL_WORDS = {"of", "and", "the", "in", "for", "to", "&", "a"}


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def title_case(text: str) -> str:
    """'UNIVERSITY OF THE VISUAL & PERFORMING ARTS' -> 'University of the Visual & Performing Arts';
    acronyms in brackets ('(IT)', '(SEUSL)') stay as printed."""

    words = []
    for i, word in enumerate(text.split()):
        core = word.strip("()[],.-")
        if re.fullmatch(r"[A-Z]{2,6}", core) and word.startswith("("):
            words.append(word)
        elif i and word.casefold() in SMALL_WORDS:
            words.append(word.casefold())
        else:
            words.append(word[:1].upper() + word[1:].lower() if word.isupper() else word)
    return " ".join(words)


@dataclass
class Vocabulary:
    """Usual spelling of every course and institution name in last year's files."""

    names: dict[str, str] = field(default_factory=dict)
    # The same name is sometimes spelled differently in different tables ("Marine and Freshwater
    # Sciences" / "Marine and Fresh Water Sciences"); the parser keeps those as aliases, so each table
    # first uses the spelling its own table had last year.
    scoped: dict[str, dict[str, str]] = field(default_factory=dict)
    new: set[str] = field(default_factory=set)
    corrected: dict[str, str] = field(default_factory=dict)   # as printed -> last year's spelling

    @classmethod
    def from_files(cls, *paths: Path) -> "Vocabulary":
        vocab = cls()
        for path in paths:
            if not path.is_file():
                continue
            scope = "uni_codes" if "uni_codes" in path.name else "ol" if "ol_requirements" in path.name else "annex_a"
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.startswith("## Annex (b)"):
                    scope = "annex_b"
                elif line.startswith("### Practical / Aptitude"):
                    scope = "aptitude"
                if line.startswith("|") and not line.startswith("|---"):
                    for cell in line.strip("|").split("|"):
                        cell = cell.strip().replace("**", "")
                        if cell and re.search(r"[a-z]", cell):
                            vocab.names.setdefault(_key(cell), cell)
                            vocab.scoped.setdefault(scope, {}).setdefault(_key(cell), cell)
                elif line.startswith("### "):
                    vocab.names.setdefault(_key(line[4:]), line[4:].strip())
                    vocab.scoped.setdefault(scope, {}).setdefault(_key(line[4:]), line[4:].strip())
        return vocab

    def spell(self, text: str, scope: str | None = None) -> str:
        text = clean_cell(text)
        key = _key(text)
        known = self.scoped.get(scope or "", {}).get(key) or self.names.get(key)
        if known:
            return known
        close = difflib.get_close_matches(key, list(self.names), n=1, cutoff=0.94)
        if close and abs(len(close[0]) - len(key)) <= 2:
            self.corrected[text] = self.names[close[0]]
            return self.names[close[0]]
        if text:
            self.new.add(text)
        return title_case(text) if text.isupper() else text


@dataclass
class Tables:
    year: str
    exam_year: str
    uni_codes: list[dict[str, str]] = field(default_factory=list)    # course, university, uni_code
    ol: list[dict[str, str]] = field(default_factory=list)           # uni_codes, course, 5 grade columns
    aptitude: list[dict[str, str]] = field(default_factory=list)     # course, university, uni_code
    course_intake: list[dict[str, str]] = field(default_factory=list)   # code, course, intake
    total_intake: str = ""
    offering_intake: list[dict[str, str]] = field(default_factory=list)  # institution, course, intake
    institution_totals: dict[str, str] = field(default_factory=dict)
    pages: dict[str, list[int]] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    review: list[str] = field(default_factory=list)
    # PDF page of every row, by the row's key (see row_key); the verifier shows the AI the right page
    row_pages: dict[str, dict[str, int]] = field(default_factory=dict)

    def place(self, kind: str, row: dict[str, str], page: int) -> None:
        self.row_pages.setdefault(kind, {})[row_key(kind, row)] = page


def row_key(kind: str, row: dict[str, str]) -> str:
    """One row's identity within its table (unique per table)."""

    if kind == "ol":
        return row["uni_codes"]
    if kind == "course_intake":
        return row["code"]
    if kind == "offering_intake":
        return f"{row['institution']} | {row['course']}"
    return row["uni_code"]                                   # uni_codes, aptitude


def _rows(book: Book, pages: list[int]) -> list[tuple[int, list[str]]]:
    out = []
    for number in pages:
        for table in book.tables(number):
            out.extend((number, [clean_cell(c) for c in row]) for row in table)
    return out


def _pages_between(book: Book, start_needle: str, stop_needle: str | None = None,
                   max_pages: int = 10) -> list[int]:
    starts = book.find_pages(start_needle)
    if not starts:
        return []
    pages = []
    for number in range(starts[-1], min(book.page_count, starts[-1] + max_pages) + 1):
        if stop_needle and number != starts[-1] and book.find_pages(stop_needle).count(number):
            break
        pages.append(number)
    return pages


def extract_tables(book: Book, vocab: Vocabulary) -> Tables:
    year = book.academic_year
    tables = Tables(year=year, exam_year=str(int(year.split("/")[0])))

    # Uni-codes: every table row ending in a uni-code, on the pages after the list's heading.
    pages = [n for n in _pages_between(book, "Assigned for each Course of Study of University", max_pages=12)
             if not book.find_pages("REQUIREMENT TO PASS THE PRACTICAL").count(n)
             and not book.find_pages("EXAMINATION REQUIREMENTS").count(n)]
    tables.pages["uni_codes"] = pages
    for page, row in _rows(book, pages):
        cells = [c for c in row if c]
        if len(cells) >= 3 and UNI_CODE_RE.match(cells[-1]):
            tables.uni_codes.append({"course": vocab.spell(cells[-3], "uni_codes"), "university": vocab.spell(cells[-2], "uni_codes"),
                                     "uni_code": cells[-1]})
            tables.place("uni_codes", tables.uni_codes[-1], page)

    # O/L requirements: uni-code list, course, five grade columns.
    pages = book.find_pages("ORDINARY LEVEL) EXAMINATION REQUIREMENTS", "Uni-Codes")
    pages = [n for n in pages if n > 20]
    if pages:
        pages = sorted(set(pages) | {pages[-1] + 1})
    tables.pages["ol"] = pages
    for page, row in _rows(book, pages):
        if row and CODES_RE.match(row[0].replace(" ", "")) and len(row) >= 7:
            codes = " / ".join(re.findall(r"\d{3}[A-Z]", row[0]))
            grades = [g.replace(" ", "") for g in row[2:7]]
            bad = [g for g in grades if g and not GRADE_RE.match(g)]
            if bad:
                tables.problems.append(f"O/L row {codes}: unreadable grade(s) {bad}")
            tables.ol.append({"uni_codes": codes, "course": vocab.spell(row[1], "ol"),
                              **dict(zip(OL_COLUMNS, grades))})
            tables.place("ol", tables.ol[-1], page)

    # Practical / aptitude tests.
    pages = [n for n in book.find_pages("REQUIREMENT TO PASS THE PRACTICAL") if n > 20]
    tables.pages["aptitude"] = pages
    for page, row in _rows(book, pages):
        cells = [c for c in row if c]
        if len(cells) >= 3 and UNI_CODE_RE.match(cells[-1]):
            tables.aptitude.append({"course": vocab.spell(cells[-3], "aptitude"), "university": vocab.spell(cells[-2], "aptitude"),
                                    "uni_code": cells[-1]})
            tables.place("aptitude", tables.aptitude[-1], page)

    # Annex (a): intake per course of study.
    pages = _pages_between(book, "PLACES AVAILABLE FOR ADMISSION", "Distribution of the total number of places",
                           max_pages=6)
    tables.pages["course_intake"] = pages
    for page, row in _rows(book, pages):
        cells = [c for c in row if c and c != "-"]
        if len(cells) >= 3 and COURSE_CODE_RE.match(cells[0]) and cells[-1].replace(",", "").isdigit():
            tables.course_intake.append({"code": cells[0], "course": vocab.spell(" ".join(cells[1:-1]), "annex_a"),
                                         "intake": cells[-1].replace(",", "")})
            tables.place("course_intake", tables.course_intake[-1], page)
        elif cells and cells[0].startswith("Total") and cells[-1].replace(",", "").isdigit():
            tables.total_intake = cells[-1].replace(",", "")

    # Annex (b): intake per institution; two columns of institution tables on each page, read by line.
    pages = _pages_between(book, "Distribution of the total number of places proposed",
                           "ADDRESSES OF UNIVERSITIES", max_pages=8)
    tables.pages["offering_intake"] = pages
    rows: list[dict] = []
    for number in pages:
        _read_annex_b_page(book.page(number), number, tables, rows)
    tables.offering_intake = [{"institution": vocab.spell(r["institution"], "annex_b"), "course": vocab.spell(r["name"], "annex_b"),
                               "intake": r["intake"]} for r in rows]
    for r, row in zip(rows, tables.offering_intake):
        tables.place("offering_intake", row, r["page"])
    tables.institution_totals = {vocab.spell(k, "annex_b"): v for k, v in tables.institution_totals.items()}

    _check(tables)
    return tables


def _page_lines(page) -> list[dict]:
    """Text lines with their box, font size and boldness; superscript marks (tiny spans) dropped."""

    out = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            spans = [s for s in line["spans"] if s["text"].strip()]
            if not spans:
                continue
            size = max(s["size"] for s in spans)
            text = " ".join(s["text"].strip() for s in spans if s["size"] >= size - 3)
            out.append({"text": clean_cell(text), "bbox": line["bbox"], "size": size,
                        "bold": any("Bold" in s["font"] or s["flags"] & 16 for s in spans)})
    return out


def _read_annex_b_page(page, number: int, tables: Tables, rows: list[dict]) -> None:
    """Institution headings are bold and larger; a course row has its number on its first line, and a
    long course name continues on the next line without a number."""

    middle = page.rect.width / 2
    lines = [l for l in _page_lines(page) if 35 < l["bbox"][1] < page.rect.height - 40]
    for right in (False, True):
        col = sorted((l for l in lines if (l["bbox"][0] >= middle) == right),
                     key=lambda l: (round(l["bbox"][1]), l["bbox"][0]))
        numbers = [l for l in col if l["text"].replace(",", "").isdigit()]
        institution, heading_y, last = None, None, None
        for line in col:
            text, y = line["text"], line["bbox"][1]
            if line in numbers:
                continue
            if line["size"] >= 12 and line["bold"]:
                if "Distribution of the total" in text or "Academic Year" in text:
                    continue
                if institution and heading_y is not None and y - heading_y < 18:
                    institution = f"{institution} {text}"               # heading printed on two lines
                else:
                    institution = text
                heading_y, last = y, None
                continue
            if _key(text) in {"courseofstudy", "no", "courseofstudyno"} or line["size"] < 9.5:
                continue
            value = next((n for n in numbers if abs(n["bbox"][1] - y) < 3), None)
            if value is None:
                if last is not None and y - last["y"] < 16:               # name continued on the next line
                    last["name"] += " " + text
                continue
            if institution is None:
                tables.problems.append(f"Annex (b) page {number}: row {text!r} before any institution")
                continue
            intake = value["text"].replace(",", "")
            if _key(text) == "total":
                tables.institution_totals[institution] = intake
                last = None
                continue
            last = {"institution": institution, "name": text, "intake": intake, "y": y, "page": number}
            rows.append(last)


def _check(tables: Tables) -> None:
    p = tables.problems
    for label, rows in (("uni-codes", tables.uni_codes), ("O/L requirements", tables.ol),
                        ("aptitude tests", tables.aptitude), ("course intakes", tables.course_intake),
                        ("institution intakes", tables.offering_intake)):
        if not rows:
            p.append(f"no {label} found")
    codes = [r["uni_code"] for r in tables.uni_codes]
    for code in sorted({c for c in codes if codes.count(c) > 1}):
        p.append(f"uni-code {code} listed twice")
    known = set(codes)
    for row in tables.aptitude:
        if row["uni_code"] not in known:
            p.append(f"aptitude test for {row['uni_code']}, which is not in the uni-code list")
    for row in tables.ol:
        for code in row["uni_codes"].split(" / "):
            if code not in known:
                p.append(f"O/L requirement for {code}, which is not in the uni-code list")
        for column in OL_COLUMNS:
            if row[column].endswith("*"):
                tables.review.append(
                    f"O/L {row['course']} ({row['uni_codes']}): {column} {row[column]} is an "
                    "either/or grade the table parser cannot express; left out of the Markdown")
    course_codes = {r["code"] for r in tables.course_intake}
    for code in sorted({c[:3] for c in codes} - course_codes):
        p.append(f"course code {code} has uni-codes but no Annex (a) intake")
    for code in sorted(course_codes - {c[:3] for c in codes}):
        tables.review.append(f"course code {code} has an Annex (a) intake but no uni-code")
    if tables.total_intake:
        total = sum(int(r["intake"]) for r in tables.course_intake)
        if total != int(tables.total_intake):
            p.append(f"Annex (a) rows add up to {total}, the printed total is {tables.total_intake}")
    sums: dict[str, int] = {}
    for row in tables.offering_intake:
        sums[row["institution"]] = sums.get(row["institution"], 0) + int(row["intake"])
    for institution, printed in tables.institution_totals.items():
        if sums.get(institution) != int(printed):
            p.append(f"Annex (b) {institution}: rows add up to {sums.get(institution)}, printed total {printed}")


# --- writing --------------------------------------------------------------------------------------------
def write_csvs(tables: Tables, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name, rows in (("uni_codes", tables.uni_codes), ("ol_requirements", tables.ol),
                       ("aptitude_tests", tables.aptitude), ("course_intake", tables.course_intake),
                       ("offering_intake", tables.offering_intake)):
        path = out_dir / f"{name}.csv"
        with path.open("w", newline="", encoding="utf-8") as handle:
            if rows:
                writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
        written.append(path)
    return written


def _replace_table(lines: list[str], heading: str, new_rows: list[str]) -> list[str]:
    """Replace the body rows of the first Markdown table after `heading`."""

    start = next((i for i, line in enumerate(lines) if line.strip() == heading.strip()), None)
    if start is None:
        raise HandbookError(f"Template has no heading {heading!r}")
    sep = next(i for i in range(start, len(lines)) if lines[i].startswith("|---"))
    end = sep + 1
    while end < len(lines) and lines[end].startswith("|"):
        end += 1
    return lines[: sep + 1] + new_rows + lines[end:]


def _row(*cells: str) -> str:
    return "| " + " | ".join(cells) + " |"


def _retitle(text: str, old_year: str, new_year: str, old_exam: str, new_exam: str) -> str:
    return (text.replace(old_year, new_year)
            .replace(f"Examination {old_exam}", f"Examination {new_exam}"))


def render_files(tables: Tables, template_dir: Path, template_year: str, out_dir: Path) -> dict[str, Path]:
    """Write the three Markdown files for `tables.year`, using `template_year`'s files as templates."""

    out_dir.mkdir(parents=True, exist_ok=True)
    old_key, new_key = template_year.replace("/", "_"), tables.year.replace("/", "_")
    old_exam = str(int(template_year.split("/")[0]))
    written: dict[str, Path] = {}

    def load(name: str) -> list[str]:
        text = (template_dir / name.format(key=old_key)).read_text(encoding="utf-8")
        return _retitle(text, template_year, tables.year, old_exam, tables.exam_year).splitlines()

    lines = load(UNI_FILE)
    lines = _replace_table(lines, "## “Uni-Codes” Assigned for Each Course of Study of University",
                           [_row(r["course"], r["university"], r["uni_code"]) for r in tables.uni_codes])
    written["uni_codes"] = _write(out_dir / UNI_FILE.format(key=new_key), lines)

    lines = load(OL_FILE)
    lines = _replace_table(lines, "### O/L Requirement Mapping", [
        _row(r["uni_codes"], r["course"], *[("" if r[c].endswith("*") else r[c]) for c in OL_COLUMNS])
        for r in tables.ol])
    lines = _replace_table(lines, "### Practical / Aptitude Test Mapping",
                           [_row(r["course"], r["university"], r["uni_code"]) for r in tables.aptitude])
    written["ol_aptitude"] = _write(out_dir / OL_FILE.format(key=new_key), lines)

    lines = load(ANNEX_FILE)
    lines = _replace_table(lines, "## Annex (a) — Places Available for Admission",
                           [_row(r["code"], r["course"], r["intake"]) for r in tables.course_intake])
    lines = [re.sub(r"^\*\*Total proposed intake.*\*\*$",
                    f"**Total proposed intake for the A/L Examination {tables.exam_year}: "
                    f"{int(tables.total_intake or 0):,}**", line) for line in lines]
    cut = next(i for i, line in enumerate(lines) if line.startswith("## Annex (b)"))
    annex_b = [lines[cut], ""]
    by_institution: dict[str, list[dict[str, str]]] = {}
    for row in tables.offering_intake:
        by_institution.setdefault(row["institution"], []).append(row)
    for institution, rows in by_institution.items():
        annex_b += [f"### {institution}", "", "| Course of Study | No. |", "|---|---:|"]
        annex_b += [_row(r["course"], r["intake"]) for r in rows]
        total = tables.institution_totals.get(institution, str(sum(int(r["intake"]) for r in rows)))
        annex_b += [_row("**Total**", f"**{total}**"), ""]
    written["annex"] = _write(out_dir / ANNEX_FILE.format(key=new_key), lines[:cut] + annex_b)
    return written


def _write(path: Path, lines: list[str]) -> Path:
    path.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8")
    return path
