"""Track A: the handbook body as structured Markdown (what student_handbook_english_structured.md is).

Starts from pymupdf4llm's per-page Markdown and applies the same clean-up that was done by hand:

* `<!-- PDF page N -->` before every page; running headers/footers and page numbers dropped;
* every table replaced by `<!-- Table intentionally left empty; see original PDF page N -->` (the tables
  live in the UGC table files, track B); picture text replaced by a figure note;
* numbered section lines ("- **2.2.4.11 Artificial Intelligence**") become headings whose level follows
  the numbering depth: `## Section N — Title`, `### 1.1`, `#### 2.2.1`, `##### 2.2.4.11`;
  contents pages and section summary boxes (the same numbers listed before the real section) stay as
  plain lines, so each section number is a heading exactly once;
* other `######` headings become `#####`, except "Minimum eligibility requirements" (a bold line);
* list indentation and blank lines normalised.

No language model and no rewording: every word comes from the PDF.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .book import Book

NUMBERED_RE = re.compile(r"^(\d+(?:\.\d+)+)\s+(\S.*)$")
TRAILING_PAGE_RE = re.compile(r"\s(\d{1,3})$")
SECTION_RE = re.compile(r"^SECTION\s+(\d+)$", re.I)
FOOTER_RE = re.compile(r"^(?:_*ACADEMIC YEAR \d{4}\s*/\s*\d{4}_*|_*UNIVERSITY GRANTS COMMISSION_*|-\s*[\divx]+\s*-"
                       r"|-?\s*[\divx]+\s*-\s*_*UNIVERSITY GRANTS COMMISSION_*)$", re.I)   # "- 110 - UGC" too
TABLE_LINE_RE = re.compile(r"^\s*(?:[-*]\s+)?(?:\|.*|[^|]+\|.*\|\s*)$")   # "|a|b|", "- |a|", "- a|:|b|"
PICTURE_START, PICTURE_END = "<!-- Start of picture text -->", "<!-- End of picture text -->"
GLYPH_BULLET, GLYPH_PHONE, GLYPH_TICK = "\uf0a7", "\uf028", "\uf050"     # symbol-font characters
TITLE = "# Admission to Undergraduate Courses of the Universities in Sri Lanka"


def page_markdown(book: Book, cache: Path | None = None) -> list[str]:
    """pymupdf4llm Markdown per page (cached: it takes a minute)."""

    if cache and cache.is_file():
        data = json.loads(cache.read_text(encoding="utf-8"))
        if data.get("source") == book.path.name and data.get("pages") == book.page_count:
            return data["text"]
    import pymupdf4llm

    chunks = pymupdf4llm.to_markdown(book.doc, page_chunks=True, show_progress=False)
    texts = [chunk["text"] for chunk in chunks]
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"source": book.path.name, "pages": book.page_count, "text": texts},
                                    ensure_ascii=False), encoding="utf-8")
    return texts


def _plain(line: str) -> str:
    """The words of a Markdown line without heading, list, bold or italic marks."""

    text = re.sub(r"^\s*(?:#+\s*)?(?:[-*•▪]\s+)?", "", line)
    text = text.replace("**", "").replace("__", "")
    text = re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"\1", text)
    return " ".join(text.split()).strip()


def _is_heading_like(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith("#") or "**" in stripped


def _numbered(line: str) -> tuple[str, str] | None:
    if not _is_heading_like(line):
        return None
    match = NUMBERED_RE.match(_plain(line))
    if not match:
        return None
    return match.group(1), match.group(2).strip()


def _page_lines(text: str, number: int) -> list[str]:
    """One page cleaned: footers dropped, tables and picture text replaced by notes."""

    out: list[str] = []
    in_picture = in_table = False
    text = text.replace(GLYPH_PHONE, "Tel:").replace(GLYPH_TICK, "\u2713")
    # look-alike quote marks (U+A78C "saltillo") the book uses for feet/inches: 4ꞌ10ꞌꞌ -> 4’10”
    text = text.replace("\ua78c\ua78c", "\u201d").replace("\ua78c", "\u2019")
    expanded: list[str] = []
    for raw in text.splitlines():                     # "A \uf0a7 B \uf0a7 C": several bullets on one line
        if GLYPH_BULLET in raw:
            head, *items = raw.split(GLYPH_BULLET)
            if head.strip(" -*"):
                expanded.append(head.rstrip())
            expanded += [f"- {item.strip()}" for item in items if item.strip()]
        else:
            expanded.append(raw)
    for raw in expanded:
        line = raw.rstrip()
        stripped = line.strip()
        if stripped.startswith(PICTURE_START):
            in_picture = True
            stripped = stripped[len(PICTURE_START):].strip()
        if PICTURE_END in stripped:                       # may follow picture text on the same line
            in_picture = False
            out.append(f"<!-- Figure or screenshot in PDF page {number}; original image not embedded -->")
            continue
        if in_picture:
            continue
        if TABLE_LINE_RE.match(line):
            if not in_table:
                out.append(f"<!-- Table intentionally left empty; see original PDF page {number} -->")
            in_table = True
            continue
        in_table = False
        if FOOTER_RE.match(stripped) or FOOTER_RE.match(_plain(line)) or (not _plain(line) and stripped and not stripped.startswith("<!--")):
            continue
        out.append(line)
    return out


def _heading_candidates(pages: list[list[str]]) -> dict[str, tuple[int, int]]:
    """Section number -> (page index, line index) of the occurrence that is the real section.

    Contents pages list numbers with a trailing page number; section summary boxes list the same numbers
    a page or two before the section itself. The real section is the last heading-like occurrence."""

    found: dict[str, tuple[int, int]] = {}
    for p, lines in enumerate(pages):
        numbered = [i for i, line in enumerate(lines) if _numbered(line)]
        with_pages = [i for i in numbered if TRAILING_PAGE_RE.search(_plain(lines[i]))]
        if len(numbered) >= 4 and len(with_pages) >= len(numbered) / 2:
            continue                                                  # a contents page
        for i in numbered:
            number, _ = _numbered(lines[i])
            found[number] = (p, i)
    return found


def _section_titles(pages: list[list[str]]) -> dict[tuple[int, int], str]:
    """'SECTION 1' lines followed by their title line -> '## Section 1 — <title>' (first page only)."""

    titles: dict[tuple[int, int], str] = {}
    seen: set[str] = set()
    for p, lines in enumerate(pages):
        for i, line in enumerate(lines):
            match = SECTION_RE.match(_plain(line))
            if not match or match.group(1) in seen:
                continue
            title_parts = []
            for nxt in lines[i + 1:]:
                if not _plain(nxt):
                    if title_parts:
                        break
                    continue
                if _numbered(nxt) or SECTION_RE.match(_plain(nxt)):
                    break
                title_parts.append(_plain(nxt))
                if not _is_heading_like(nxt):
                    break
            if title_parts:
                seen.add(match.group(1))
                titles[(p, i)] = f"## Section {match.group(1)} — {' '.join(title_parts)}"
    return titles


CONNECTORS = {"or", "and"}
# Front-matter headings get the top level, as in the hand-made file (the search index makes each a section).
FRONT_HEADINGS = {"contents": "## Contents",
                  "message from the chairman of the university grants commission":
                      "## Message from the Chairman of the University Grants Commission",
                  "abbreviations": "## Abbreviations"}
ANNEX_HEADING_RE = re.compile(r"^Annex\s*\(([a-z])\)$", re.I)
BOLD_LINE_RE = re.compile(r"^\*\*[^*]+\*\*$")


def _alnum(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def restore_connectors(book: Book, pages: list[list[str]]) -> list[str]:
    """Put back "or" / "and" lines that pymupdf4llm drops (it skips some short lines standing alone between
    two requirement options, which turns alternatives into a list). The PDF text says where each belongs:
    between the line before it and the line after it. Returns what was restored, for the report."""

    restored = []
    for n, lines in enumerate(pages, 1):
        raw = [line.strip() for line in book.text(n).splitlines() if line.strip()]
        for k, word in enumerate(raw):
            if word.casefold() not in CONNECTORS or k == 0 or k + 1 == len(raw):
                continue
            before, after = _alnum(raw[k - 1])[-25:], _alnum(raw[k + 1])[:25]
            if not before or not after:
                continue
            filled = [i for i, line in enumerate(lines) if _plain(line)]
            for a, b in zip(filled, filled[1:]):
                if _alnum(_plain(lines[a])).endswith(before) and _alnum(_plain(lines[b])).startswith(after):
                    lines.insert(b, word)
                    restored.append(f"page {n}: “{word}” put back between “{raw[k - 1][:60]}” and “{raw[k + 1][:60]}”")
                    break
    return restored


def _garbled(line: str) -> bool:
    """Text in a legacy Sinhala / Tamil font comes out as Latin-1 letters or as words full of ';'."""

    chars = re.sub(r"\s", "", line)
    if len(chars) < 8:
        return False
    latin1 = sum(1 for c in chars if "\u00a1" <= c <= "\u00ff")
    return latin1 / len(chars) >= 0.08 or len(re.findall(r"[A-Za-z];[A-Za-z]", line)) >= 3


def _english_vocabulary(pages: list[list[str]]) -> set[str]:
    words: dict[str, int] = {}
    for lines in pages:
        if sum(_garbled(line) for line in lines) >= 2:
            continue
        for line in lines:
            for word in re.findall(r"[A-Za-z]{3,}", _plain(line)):
                words[word.casefold()] = words.get(word.casefold(), 0) + 1
    return {w for w, n in words.items() if n >= 3}


def drop_unreadable_script(pages: list[list[str]]) -> list[int]:
    """Pages printed in three languages (Section 10's specimen forms): keep the English parts of each line
    ("Sinhala / Tamil / English"), drop the legacy-font parts, and leave one note per page instead (as the
    hand-made file did). Returns the pages changed."""

    vocab = _english_vocabulary(pages)

    def english(part: str) -> bool:
        text = _plain(part)
        words = [w.casefold() for w in re.findall(r"[A-Za-z]{3,}", text)]
        if any("\u00a1" <= c <= "\u00ff" for c in text) or _garbled(part) or re.search(r"[A-Za-z];|,[a-z]", text):
            return False
        return bool(words) and sum(w in vocab for w in words) / len(words) >= 0.6

    changed = []
    for n, lines in enumerate(pages, 1):
        if sum(_garbled(line) for line in lines) < 2:
            continue
        kept = []
        for line in lines:
            if line.strip().startswith("<!--") or not _plain(line):
                kept.append(line)
                continue
            prefix = re.match(r"^\s*(?:#+\s*|[-*]\s+)?", line).group(0)
            languages = re.split(r"\s*\*{0,2}\s/\s?\*{0,2}\s*|\s\*{0,2}/\*{0,2}\s", line[len(prefix):])
            good = []
            for language in languages:                         # "Sinhala / Tamil / English"
                pieces = [x for x in re.split(r"\s{3,}", language) if x.strip()]
                english_pieces = [x.strip() for x in pieces if english(x)]
                if english_pieces:
                    good.append(" ".join(english_pieces))
            if good:
                line = prefix + " / ".join(good)
                kept.append(line.replace("**", "") if line.count("**") % 2 else line)   # a half-cut bold mark
        kept.append(f"<!-- Non-English-script text is not transcribed; see original PDF page {n}. -->")
        lines[:] = kept
        changed.append(n)
    return changed


def build_markdown(book: Book, page_texts: list[str], restored: list[str] | None = None) -> str:
    pages = [_page_lines(text, n) for n, text in enumerate(page_texts, 1)]
    drop_unreadable_script(pages)
    if hasattr(book, "text"):                                     # a real PDF (tests pass a stand-in)
        found = restore_connectors(book, pages)
        if restored is not None:
            restored.extend(found)
    headings = {where: number for number, where in _heading_candidates(pages).items()}
    sections = _section_titles(pages)
    year = book.academic_year
    exam = int(year.split("/")[0])
    out = [TITLE, "", f"**Academic Year:** {year}  ", f"**Based on:** G.C.E. (A/L) Examination {exam}  ",
           "**Publisher:** University Grants Commission, Sri Lanka", "",
           f"<!-- Source: University Grants Commission student handbook PDF, {book.page_count} pages. "
           "Converted by campusyamu.admin_panel.handbook (no rewording). PDF page markers are preserved "
           "for traceability. Original tables are intentionally empty. -->", ""]
    skip_title_lines: set[tuple[int, int]] = set()
    for (p, i), title in sections.items():
        lines = pages[p]
        for j in range(i + 1, len(lines)):                            # the title lines merged above
            if not _plain(lines[j]):
                continue
            if title.endswith(_plain(lines[j])) or _plain(lines[j]) in title:
                skip_title_lines.add((p, j))
            else:
                break
    titles_by_number = {re.match(r"## Section (\d+)", t).group(1): t for t in sections.values()}
    first_section = min((p for p, _ in sections), default=len(pages))
    last_section = max((p for p, _ in sections), default=0)
    annexes_started = False
    for p, lines in enumerate(pages):
        out += [f"<!-- PDF page {p + 1} -->", ""]
        repeated_title = ""
        filled = [_plain(line) for line in lines if _plain(line)]
        if p == 1 and filled and filled[0].startswith("It is your responsibility"):
            out += ["## Important admission instructions", ""]        # (as in the hand-made file)
        if (p < first_section and hasattr(book, "text")
                and any(line.strip() == "ABBREVIATIONS" for line in book.text(p + 1).splitlines())
                and not any(x.casefold() == "abbreviations" for x in filled)):
            out += [FRONT_HEADINGS["abbreviations"], ""]              # the heading sits inside the table
        for i, line in enumerate(lines):
            if (p, i) in skip_title_lines:
                continue
            if (p, i) in sections:
                out += [sections[(p, i)], ""]
                continue
            banner = SECTION_RE.match(_plain(line))
            if banner:                                                # repeated section banner and its title
                repeated_title = titles_by_number.get(banner.group(1), "")
                continue
            if repeated_title and _plain(line):
                if _plain(line) in repeated_title:
                    continue
                repeated_title = ""
            if (p, i) in headings:
                number, title = _numbered(line)
                depth = number.count(".") + 1
                intake = re.search(r"\s*(\(Proposed Intake\s*[-–]\s*[\d,]+\))\s*$", title)
                if intake:                                            # on its own line, as in the hand-made file
                    title = title[:intake.start()].rstrip()
                out += [f"{'#' * min(depth + 1, 6)} {number} {title}", ""]
                if intake:
                    out += [f"**{intake.group(1)}**", ""]
                continue
            stripped = line.strip()
            heading_like = stripped.startswith("#") or BOLD_LINE_RE.match(stripped)
            if heading_like and p < first_section and _plain(line).casefold() in FRONT_HEADINGS:
                out += [FRONT_HEADINGS[_plain(line).casefold()], ""]
                continue
            annex = ANNEX_HEADING_RE.match(_plain(line)) if heading_like and p > last_section else None
            if annex:
                if not annexes_started:
                    out += ["## Annexes", ""]
                    annexes_started = True
                out += [f"### Annex ({annex.group(1).lower()})", ""]
                continue
            if stripped.startswith("#"):
                text = _plain(line)
                if re.match(r"Minimum eligibility requirements", text, re.I):
                    out += [f"**{text}**", ""]
                elif re.match(r"\d+\.\s+Courses? of Study\b", text, re.I):
                    out += [f"**{text}**", ""]                        # Arts special course blocks
                else:
                    out += [f"##### {text}", ""]
                continue
            if re.match(r"^\s*[-*•▪]\s+", line):
                item = re.sub(r"^\s*[-*•▪]\s+", "", line).strip()
                out += [f"- {item}", ""]
                continue
            if stripped:
                out += [stripped, ""]
    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.rstrip() + "\n"


def course_codes(markdown: str) -> set[str]:
    codes: set[str] = set()
    for line in markdown.splitlines():
        marker = line.casefold().find("course code")
        if marker >= 0:
            segment = line[marker:].split("Proposed")[0]
            codes.update(re.findall(r"\b(\d{3})\b", segment))
    return codes


def known_subjects(reference: Path) -> set[str]:
    """Every A/L subject spelling in data/reference/doe_al_subjects.json (names, rule names, aliases)."""

    data = json.loads(reference.read_text(encoding="utf-8"))
    names: set[str] = set()

    def add(value: object) -> None:
        if isinstance(value, str):
            names.add(" ".join(value.casefold().split()))
        elif isinstance(value, dict):
            for v in value.values():
                add(v)
        elif isinstance(value, list):
            for v in value:
                add(v)

    for key in ("subjects", "old_syllabus_aliases", "handbook_only_subjects"):
        add(data.get(key))
    return names


def subject_list_suspects(markdown: str, subjects: set[str]) -> list[str]:
    """Subject names split across two list items by a two-column page layout, e.g.
    "Information & Communication" … "Christian Civilization Technology". For review."""

    multi = [name for name in subjects if " " in name]
    out: list[str] = []
    section = ""
    for line in markdown.splitlines():
        heading = re.match(r"^#####\s+(2\.2\.\d+\.\d+\s.*)$", line)
        if heading:
            section = heading.group(1)
            continue
        if not section or not line.startswith("- "):
            continue
        item = " ".join(_plain(line).casefold().split()).strip(" ;,.")
        if not item or item in subjects or all(part in subjects for part in re.split(r"\s+or\s+|\s*/\s*", item)):
            continue
        broken = (any(name.startswith(item + " ") for name in multi)                     # first half
                  or any(item.startswith(name + " ") and len(item.split()) - len(name.split()) <= 2
                         for name in subjects)                                          # name + stray words
                  or (len(item.split()) == 1 and any(name.endswith(" " + item) for name in multi)))
        if broken:
            out.append(f"{section}: list item “{_plain(line)}” looks like a subject name split by the page "
                       "layout — check it against the PDF")
    return out
