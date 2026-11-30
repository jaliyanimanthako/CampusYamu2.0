"""AI second reader for a converted handbook (paid; run by the owner, never automatically).

The converter's own checks (totals, cross-references, the answer key) come first. This adds a language
model that looks at the PDF page as an IMAGE (independent of the PDF text layer the converter read) next
to what was extracted from that page, and lists differences. It never approves and never edits:

* tables      every table page: the staged rows of that page vs the page image;
* body        the course sections that changed since last year, the new ones and the ones flagged for
              review (all of them with --scope all), one check per PDF page of the section;
* cut-offs    a few district rows per cut-off page (every row with --scope all) are cut out in pieces of
              9 values and read blind, left to right; the reading is lined up with the staged CSV. Parser
              errors are systematic (a shifted column, a lost row), so a sample per page finds them.

Every claim must quote the page. A claim is dropped from the findings (and listed separately, with the
reason) when its quote is not in the page's text, when the staged data already holds the quoted text
(any staged row; the section, or a long quote under the neighbouring section on the same page), or when
the staged text it disputes is printed word for word on the page. The result is a list
to review in data/staging/<year>/verify.md; nothing is changed.

`calibrate` measures the reader on the live year, where the right answers are known: it plants errors in a
sample of checks and reports how many it caught and how many false alarms it raised.
"""

from __future__ import annotations

import base64
import csv
import difflib
import json
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import pymupdf

from campusyamu.core import paths
from campusyamu.prompts import handbook_verify as prompts

from . import compare
from .book import Book, HandbookError
from .cutoffs import DISTRICTS, VALUE_RE, _lines
from .tables import row_key

Caller = Callable[[dict[str, Any]], dict[str, Any]]            # Responses payload -> Responses-shaped body

TABLE_FILES = {"uni_codes": "uni_codes.csv", "ol": "ol_requirements.csv", "aptitude": "aptitude_tests.csv",
               "course_intake": "course_intake.csv", "offering_intake": "offering_intake.csv"}
TABLE_LABELS = {"uni_codes": "Uni-codes of each course of study and university",
                "ol": "G.C.E. (O/L) examination requirements per uni-code",
                "aptitude": "Courses that require a practical / aptitude test",
                "course_intake": "Annex (a): proposed intake per course of study",
                "offering_intake": "Annex (b): proposed intake per university / institute and course"}
CUTOFF_ROWS_PER_PAGE = 3              # district rows read per cut-off page (all 25 with --scope all)
SEGMENT_VALUES = 9                    # a district row is cut into pieces of this many values (reading 27 at
SEGMENTS_PER_CALL = 9                 #   once, the model skips some); pieces per request
TABLE_DPI, BODY_DPI = 130, 110
EST_PAGE_TOKENS, EST_SEGMENT_TOKENS = 1105, 425   # GPT-4o high-detail image tokens (for --dry-run only)
USER_AGENT = "CampusYamu-HandbookVerify/0.1"

FINDINGS_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["findings"],
    "properties": {"findings": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["kind", "item", "extracted", "pdf", "explanation"],
        "properties": {"kind": {"type": "string", "enum": ["wrong_value", "missing", "extra", "other"]},
                       "item": {"type": "string"}, "extracted": {"type": "string"}, "pdf": {"type": "string"},
                       "explanation": {"type": "string"}}}}}}
CUTOFF_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["rows"],
    "properties": {"rows": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["image", "district", "values"],
        "properties": {"image": {"type": "integer"}, "district": {"type": "string"},
                       "values": {"type": "array", "items": {"type": "string"}}}}}}}


class VerifyError(RuntimeError):
    pass


@dataclass
class Check:
    id: str
    kind: str                                             # table | body | cutoffs
    title: str
    page: int
    rows: dict[str, str] = field(default_factory=dict)    # table: row key -> "key: field=value; ..."
    text: str = ""                                        # body: the section's text on this page
    # what else the staged data holds, to reject "missing" claims: table -> every staged row of every
    # table; body -> the other sections printed on this page and the next (letters and digits only)
    context: list[str] = field(default_factory=list)
    section_text: str = ""                                # body: the whole section (all its pages)
    segments: list[tuple[str, int, int]] = field(default_factory=list)   # cutoffs: (district, start, end)
    columns: list[str] = field(default_factory=list)      # cutoffs: courses left to right on the page
    expected: dict[str, list[str]] = field(default_factory=dict)   # cutoffs: district -> staged values
    planted: list[dict[str, Any]] = field(default_factory=list)    # calibration only

    @property
    def extracted(self) -> str:
        return "\n".join(self.rows.values()) if self.kind == "table" else self.text


# --- the staging folder --------------------------------------------------------------------------------
def _csv(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def load_stage(stage: Path) -> dict[str, Any]:
    stage = Path(stage)
    sources = stage / "sources.json"
    if not (stage / "report.json").is_file():
        raise VerifyError(f"{stage} has no report.json: run make handbook-convert first")
    if not sources.is_file():
        raise VerifyError(f"{stage} has no sources.json (made by an older converter): run make handbook-convert again")
    report = json.loads((stage / "report.json").read_text(encoding="utf-8"))
    src = json.loads(sources.read_text(encoding="utf-8"))
    cut = sorted((stage / "cutoffs").glob("COP_*_ZScores.csv"))
    return {"stage": stage, "report": report, "sources": src,
            "tables": {kind: _csv(stage / "tables" / name) for kind, name in TABLE_FILES.items()},
            "cutoffs": _csv(cut[0]) if cut else [],
            "markdown": (stage / "handbook/student_handbook_english_structured.md").read_text(encoding="utf-8")}


def _row_line(kind: str, row: dict[str, str]) -> str:
    key = row_key(kind, row)
    return f"{key}: " + "; ".join(f"{k}={v}" for k, v in row.items() if v)


def table_checks(data: dict[str, Any]) -> tuple[list[Check], list[str]]:
    checks: dict[tuple[str, int], Check] = {}
    unplaced: list[str] = []
    for kind, rows in data["tables"].items():
        pages = data["sources"]["tables"].get(kind, {})
        for row in rows:
            key = row_key(kind, row)
            page = pages.get(key)
            if page is None:
                unplaced.append(f"{TABLE_LABELS[kind]}: {key}")
                continue
            check = checks.setdefault((kind, page), Check(id=f"table:{kind}:p{page}", kind="table",
                                                         title=TABLE_LABELS[kind], page=page))
            check.rows[key] = _row_line(kind, row)
    every_row = [line for c in checks.values() for line in c.rows.values()]
    for check in checks.values():
        check.context = every_row
    return sorted(checks.values(), key=lambda c: (c.page, c.id)), unplaced


PAGE_MARK_RE = re.compile(r"<!-- PDF page (\d+) -->")


def _readable(text: str) -> str:
    text = re.sub(r"<!-- Table intentionally left empty[^>]*-->", "[a table is here; tables are checked separately]", text)
    text = re.sub(r"<!-- Figure or screenshot[^>]*-->", "[figure]", text)
    text = re.sub(r"<!--.*?-->", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def section_pages(markdown: str) -> dict[str, dict[str, Any]]:
    """Course sections (keyed like compare._sections) with their text split by PDF page."""

    out = {}
    for key, sec in compare._sections(markdown).items():
        start = markdown.find(sec["text"])
        marks = list(PAGE_MARK_RE.finditer(markdown, 0, max(start, 0)))
        page = int(marks[-1].group(1)) if marks else 1
        pieces: list[tuple[int, str]] = []
        last = 0
        for mark in PAGE_MARK_RE.finditer(sec["text"]):
            pieces.append((page, sec["text"][last:mark.start()]))
            page, last = int(mark.group(1)), mark.end()
        pieces.append((page, sec["text"][last:]))
        out[key] = {**sec, "pages": [(p, _readable(t)) for p, t in pieces if _readable(t)]}
    return out


def page_texts(markdown: str) -> dict[int, str]:
    """The staged Markdown of each PDF page (readable)."""

    marks = list(PAGE_MARK_RE.finditer(markdown))
    return {int(m.group(1)): _readable(markdown[m.end():marks[i + 1].start() if i + 1 < len(marks) else len(markdown)])
            for i, m in enumerate(marks)}


def body_checks(data: dict[str, Any], scope: str) -> list[Check]:
    sections = section_pages(data["markdown"])
    pages = page_texts(data["markdown"])
    if scope == "all":
        keys = list(sections)
    else:
        changes = data["report"].get("changes", {}).get("body", {})
        keys = [x["course_codes"] for x in changes.get("changed", []) + changes.get("added", [])]
        flagged = {m.group(1) for item in data["report"]["body"].get("review", [])
                   if (m := re.match(r"(\d+(?:\.\d+)+)\s", item))}
        keys += [k for k, s in sections.items() if s["section"] in flagged]
    checks = []
    for key in dict.fromkeys(keys):
        sec = sections.get(key)
        if not sec:
            continue
        for page, text in sec["pages"]:
            checks.append(Check(id=f"body:{sec['section']}:p{page}", kind="body",
                                title=f"{sec['section']} {sec['title']}", page=page, text=text,
                                section_text="\n".join(t for _, t in sec["pages"]),
                                context=[_alnum(pages.get(n, "")).replace(_alnum(text), "") for n in (page, page + 1)]))
    return checks


def cutoff_checks(data: dict[str, Any], scope: str) -> list[Check]:
    pages = data["sources"].get("cutoffs", {}).get("rows", {})
    by_page: dict[int, list[dict[str, str]]] = {}
    for row in data["cutoffs"]:
        page = pages.get(row["Course of Study"])
        if page is not None:
            by_page.setdefault(page, []).append(row)
    checks = []
    for page, rows in sorted(by_page.items()):
        districts = list(DISTRICTS) if scope == "all" else random.Random(page).sample(DISTRICTS, CUTOFF_ROWS_PER_PAGE)
        segments = [(d, start, min(start + SEGMENT_VALUES, len(rows)))
                    for d in districts for start in range(0, len(rows), SEGMENT_VALUES)]
        for i in range(0, len(segments), SEGMENTS_PER_CALL):
            chosen = segments[i:i + SEGMENTS_PER_CALL]
            names = list(dict.fromkeys(d for d, _, _ in chosen))
            checks.append(Check(id=f"cutoffs:p{page}:{i // SEGMENTS_PER_CALL + 1}", kind="cutoffs",
                                title="Minimum Z-scores (" + ", ".join(names) + ")", page=page, segments=chosen,
                                columns=[r["Course of Study"] for r in rows],
                                expected={d: [r.get(d, "") for r in rows] for d in names}))
    return checks


def build_checks(data: dict[str, Any], scope: str = "changes") -> tuple[list[Check], list[str]]:
    tables, unplaced = table_checks(data)
    return tables + body_checks(data, scope) + cutoff_checks(data, scope), unplaced


# --- images and requests -------------------------------------------------------------------------------
def _data_url(pix: Any) -> str:
    return "data:image/png;base64," + base64.b64encode(pix.tobytes("png")).decode("ascii")


def page_image(book: Book, number: int, dpi: int) -> str:
    return _data_url(book.page(number).get_pixmap(dpi=dpi))


def value_boxes(page: Any, district: str) -> list[tuple[float, float, float, float]]:
    """The boxes of one district's values on a (rotated) cut-off page, left to right as printed."""

    lines = _lines(page)
    label = next((bb for text, d, bb in lines if d == (0, -1) and text == district), None)
    if label is None:
        return []
    xc = (label[0] + label[2]) / 2
    boxes = [bb for text, d, bb in lines if d == (0, -1) and VALUE_RE.match(text) and abs((bb[0] + bb[2]) / 2 - xc) <= 5]
    return sorted(boxes, key=lambda bb: -bb[1])                     # upside-down text: higher y = further left


def segment_image(book: Book, number: int, district: str, start: int, end: int, expected: int) -> str:
    """Values start..end of one district's row, cut out upright at high resolution."""

    page = book.page(number)
    boxes = value_boxes(page, district)
    if len(boxes) != expected:
        raise VerifyError(f"page {number}: {district} has {len(boxes)} values on the page, the staged CSV {expected}")
    part = boxes[start:end]
    clip = pymupdf.Rect(min(b[0] for b in part) - 3, min(b[1] for b in part) - 4,
                        max(b[2] for b in part) + 3, max(b[3] for b in part) + 4)
    return _data_url(page.get_pixmap(matrix=pymupdf.Matrix(4, 4).prerotate(90), clip=clip))


def request_text(check: Check) -> str:
    if check.kind == "table":
        return (f"Table: {check.title}\nPDF page {check.page}\n\nExtracted rows from this page "
                f"({len(check.rows)}):\n{check.extracted}")
    if check.kind == "body":
        return (f"Course section: {check.title}\nPDF page {check.page} (the page may also show other sections; "
                f"the section may continue on other pages: check only this section's text on this page)\n\n"
                f"Extracted text of this section on this page:\n{check.text}")
    return (f"{len(check.segments)} images, in order: "
            + "; ".join(f"image {i + 1}: {d}, {e - s} values" for i, (d, s, e) in enumerate(check.segments)) + ".")


def _payload(check: Check, images: list[str], model: str) -> dict[str, Any]:
    system = {"table": prompts.TABLE_CHECK, "body": prompts.BODY_CHECK, "cutoffs": prompts.CUTOFF_READ}[check.kind]
    schema = CUTOFF_SCHEMA if check.kind == "cutoffs" else FINDINGS_SCHEMA
    name = "handbook_cutoff_read" if check.kind == "cutoffs" else f"handbook_{check.kind}_check"
    content = [{"type": "input_text", "text": request_text(check)}]
    content += [{"type": "input_image", "image_url": url, "detail": "high"} for url in images]
    return {"model": model, "store": False, "max_output_tokens": 4000,
            "input": [{"role": "system", "content": system}, {"role": "user", "content": content}],
            "text": {"format": {"type": "json_schema", "name": name, "strict": True, "schema": schema}}}


def _images(book: Book, check: Check) -> list[str]:
    if check.kind == "cutoffs":
        return [segment_image(book, check.page, d, s, e, len(check.columns)) for d, s, e in check.segments]
    return [page_image(book, check.page, TABLE_DPI if check.kind == "table" else BODY_DPI)]


# --- checking the model's claims -----------------------------------------------------------------------
def _alnum(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").casefold())


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (text or "").casefold()))


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").casefold())


def _values(text: str) -> str:
    """A staged row line ("001U: course=Medicine; university=...") -> its values only; other text as is."""

    if "=" not in text:
        return text
    body = text.split(": ", 1)[1] if re.match(r"^[^=;]+: ", text) else text
    return " ".join(part.split("=", 1)[-1] for part in body.split("; "))


def _in_order(needle: list[str], hay: list[str], slack: float = 1.5) -> bool:
    """Do the needle's words appear in this order in the haystack, within a window not much longer?"""

    if not needle:
        return False
    for start, word in enumerate(hay):
        if word != needle[0]:
            continue
        i, limit = 1, start + int(len(needle) * slack) + 2
        for other in hay[start + 1:limit]:
            if i < len(needle) and other == needle[i]:
                i += 1
        if i == len(needle):
            return True
    return False


def _in_data(check: Check, quote: str) -> bool:
    """Does the staged data already hold what the AI says is missing or different?"""

    if check.kind == "table":                              # the quote's words, in order, within one staged row
        words = _tokens(quote)
        return any(_in_order(words, _tokens(_values(row)), slack=3) for row in check.context)
    quote_alnum = _alnum(quote)
    if len(_tokens(quote)) < 3:                            # a number or a word repeats anywhere: no evidence
        return False
    if quote_alnum in _alnum(check.text + "\n" + check.section_text):   # (or filed under another page marker)
        return True
    # printed under the neighbouring section on the same page; only long quotes (short ones such as a
    # subject name repeat across sections)
    return len(_tokens(quote)) >= 6 and any(quote_alnum in other for other in check.context)


SECTION_NO_RE = r"(?<![\d.])2\.2\.\d+\.\d+(?![\d.])"


def _outside_section(check: Check, quote: str, page_text: str) -> bool:
    """Is every place the quote is printed on this page outside this section (above its heading, or after
    the next section's heading)?"""

    number = check.title.split()[0]
    starts = [m.start() for m in re.finditer(rf"(?<![\d.]){re.escape(number)}(?![\d.])", page_text)]
    start = starts[0] if starts else 0
    end = next((m.start() for m in re.finditer(SECTION_NO_RE, page_text)
                if m.start() > start and m.group() != number), len(page_text))
    a, b = len(_alnum(page_text[:start])), len(_alnum(page_text[:end]))
    page, needle = _alnum(page_text), _alnum(quote)
    hits = [m.start() for m in re.finditer(re.escape(needle), page)] if needle else []
    return bool(hits) and all(not a <= h < b for h in hits)


def _our_line_printed(check: Check, ours: str, page_text: str) -> bool:
    """Is a line of the section that holds the disputed value printed word for word on the page? Then the
    data agrees with the page there, whatever the AI says."""

    words = _tokens(ours)
    if not words:
        return False
    page = _alnum(page_text)
    for line in check.text.splitlines():
        tokens = _tokens(line)
        if len(tokens) >= 3 and _in_order(words, tokens, slack=1) and _alnum(line) in page:
            return True
    return False


def _table_lines_in_data(check: Check, quote: str) -> bool:
    """A quote of several printed rows: is every row (apart from totals) in the staged data?"""

    lines = [line for line in quote.splitlines() if _tokens(line) and not re.match(r"\W*total\b", line, re.I)]
    return len(lines) > 1 and all(_in_data(check, line) for line in lines)


def supported(check: Check, finding: dict[str, Any], page_text: str) -> tuple[bool, str]:
    """Keep a claim only if its quote is on the page and the staged data does not already agree with the page.
    Returns (keep, reason it was dropped)."""

    quote, ours = finding.get("pdf", ""), _values(finding.get("extracted", ""))
    page = _alnum(page_text)
    kind = finding.get("kind")
    if check.kind == "table" and re.match(r"\W*total\b", quote, re.I) and kind == "missing":
        return False, "a total, not a row (the converter checks that the rows add up to it)"
    if kind == "extra":
        if not _alnum(ours):
            return False, "no text given"
        if _alnum(ours) in page or _in_order(_tokens(ours), _tokens(page_text)):
            return False, "the data's text is printed on the page"
        return True, ""
    if _alnum(quote) and _alnum(quote) == _alnum(ours):
        return False, "the quote and the data are the same"
    if check.kind == "table" and _table_lines_in_data(check, quote):
        return False, "every row quoted is in the data (totals are checked by the converter)"
    if not _alnum(quote) or not (_alnum(quote) in page or _in_order(_tokens(quote), _tokens(page_text))):
        return False, "the quote is not on the page"
    if _in_data(check, quote):
        return False, "the data already has this"
    if check.kind == "body" and len(_tokens(quote)) >= 3 and _outside_section(check, quote, page_text):
        return False, "printed under another section on this page"
    if kind != "missing" and len(_tokens(ours)) >= 3 and _alnum(ours) in page:
        return False, "the data's text is printed on the page"
    if kind != "missing" and check.kind == "body" and _our_line_printed(check, ours, page_text):
        return False, "the data's line is printed on the page"
    return True, ""


def score_cutoffs(check: Check, out: dict[str, Any], page_text: str) -> tuple[list[dict], list[dict], dict[str, int]]:
    """Line the AI's reading up with the staged values (a skipped or doubled value is "not read", not a
    shift of everything after it); a different value is a finding when it is printed on the page."""

    printed = set(re.findall(r"-?\d\.\d{4}|NQC", page_text))
    findings, unsupported = [], []
    stats = {"cells": 0, "agreed": 0, "unreadable": 0}
    seen: set[int] = set()
    for row in out.get("rows", []):
        index = int(row.get("image", 0)) - 1
        if not 0 <= index < len(check.segments) or index in seen:
            continue
        seen.add(index)
        district, start, end = check.segments[index]
        want = check.expected[district][start:end]
        got = ["NQC" if str(v).strip().upper() == "NQC" else str(v).strip() for v in row.get("values", [])]
        stats["cells"] += len(want)
        matcher = difflib.SequenceMatcher(None, want, got, autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                stats["agreed"] += i2 - i1
            elif tag == "replace" and i2 - i1 == j2 - j1:
                for offset, (a, b) in enumerate(zip(want[i1:i2], got[j1:j2])):
                    if b == "?":
                        stats["unreadable"] += 1
                        continue
                    claim = {"kind": "wrong_value", "item": f"{check.columns[start + i1 + offset]} / {district}",
                             "extracted": a, "pdf": b, "explanation": "the AI read a different value in this cell"}
                    (findings if VALUE_RE.match(b) and b in printed else unsupported).append(claim)
            else:
                stats["unreadable"] += i2 - i1                     # skipped (or extra) values: not read
    stats["unreadable"] += sum(e - s for i, (_, s, e) in enumerate(check.segments) if i not in seen)
    stats["cells"] += sum(e - s for i, (_, s, e) in enumerate(check.segments) if i not in seen)
    return findings, unsupported, stats


# --- running -------------------------------------------------------------------------------------------
def _caller(provider: str | None) -> tuple[Caller, str, str]:
    from campusyamu.core import llm, settings

    name = provider or llm.provider()
    if name == "groq":
        raise VerifyError("the Groq models here read no images: use PROVIDER=openai, gemini or openrouter")
    model = settings.model("handbook_verify", provider=name)
    llm.require_key(name)
    return (lambda payload: llm.post_responses(payload, timeout=180, user_agent=USER_AGENT, name=name)), model, name


def _progress(done: int, total: int, result: dict[str, Any]) -> None:
    status = f"failed: {result['error'][:80]}" if result["error"] else f"{len(result['findings'])} findings"
    print(f"  [{done}/{total}] {result['id']}: {status}", flush=True)


def run_checks(checks: list[Check], book: Book, call: Caller, model: str, workers: int = 4,
               progress: Callable[[int, int, dict[str, Any]], None] | None = None) -> list[dict[str, Any]]:
    from campusyamu.core import llm, tracing

    prepared = []
    for check in checks:                          # PyMuPDF is not thread-safe: render here, call in threads
        try:
            prepared.append((check, _payload(check, _images(book, check), model), book.text(check.page), None))
        except Exception as exc:                  # noqa: BLE001
            prepared.append((check, None, "", str(exc)))

    def one(item: tuple[Check, dict | None, str, str | None]) -> dict[str, Any]:
        check, payload, page_text, error = item
        result: dict[str, Any] = {"id": check.id, "kind": check.kind, "title": check.title, "page": check.page,
                                  "findings": [], "unsupported": [], "usage": {}, "error": error}
        if payload is None:
            return result
        for _attempt in (1, 2):                   # one retry: a refusal or a timeout is usually not repeated
            try:
                body = call(payload)
                result["usage"] = tracing.usage(body)
                out = llm.structured_output(body)
                result["error"] = None
                break
            except Exception as exc:              # noqa: BLE001  one failed call must not stop the run
                result["error"] = str(exc)[:300]
        if result["error"]:
            return result
        if check.kind == "cutoffs":
            result["findings"], result["unsupported"], result["stats"] = score_cutoffs(check, out, page_text)
        else:
            for finding in out.get("findings", []):
                keep, reason = supported(check, finding, page_text)
                if keep:
                    result["findings"].append(finding)
                else:
                    result["unsupported"].append({**finding, "dropped_because": reason})
        return result

    results: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max(1, workers)) as pool:
        for result in pool.map(one, prepared):                    # in order; printed as each one is ready
            results.append(result)
            if progress:
                progress(len(results), len(prepared), result)
    return results


def estimate(checks: list[Check]) -> dict[str, int]:
    images = sum(len(c.segments) if c.kind == "cutoffs" else 1 for c in checks)
    system = {"table": len(prompts.TABLE_CHECK), "body": len(prompts.BODY_CHECK), "cutoffs": len(prompts.CUTOFF_READ)}
    text = sum(system[c.kind] + len(request_text(c)) for c in checks)
    image_tokens = sum(len(c.segments) * EST_SEGMENT_TOKENS if c.kind == "cutoffs" else EST_PAGE_TOKENS for c in checks)
    return {"calls": len(checks), "images": images, "input_tokens_about": text // 4 + image_tokens,
            "output_tokens_about": 300 * len(checks)}


def _stage(year: str, out_root: Path | None) -> Path:
    return Path(out_root or paths.STAGING_DIR) / year.replace("/", "_")


def verify(year: str, *, scope: str = "changes", out_root: Path | None = None, call: Caller | None = None,
           model: str | None = None, provider: str | None = None, workers: int = 4, limit: int | None = None,
           dry_run: bool = False, progress: Callable[[int, int, dict[str, Any]], None] | None = None) -> dict[str, Any]:
    data = load_stage(_stage(year, out_root))
    checks, unplaced = build_checks(data, scope)
    checks = checks[:limit] if limit else checks
    summary: dict[str, Any] = {"academic_year": data["report"]["academic_year"], "scope": scope,
                               "estimate": estimate(checks),
                               "checks_by_kind": {k: sum(c.kind == k for c in checks) for k in ("table", "body", "cutoffs")},
                               "unplaced_rows": unplaced}
    if dry_run:
        return summary
    if call is None:
        call, model, provider = _caller(provider)
    started = time.monotonic()
    book = Book.open(data["sources"]["book"])
    results = run_checks(checks, book, call, model or "", workers, progress)
    summary.update({"model": model, "provider": provider, "seconds": round(time.monotonic() - started, 1),
                    "usage": _usage_total(results), "results": results})
    stage = data["stage"]
    (stage / "verify.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    (stage / "verify.md").write_text(render_verify(summary), encoding="utf-8")
    summary["file"] = str(stage / "verify.md")
    return summary


def rescore(year: str, *, out_root: Path | None = None) -> dict[str, Any]:
    """Apply the current checks to the AI answers saved in verify.json (no API calls) and rewrite verify.md.
    Cut-off results are kept as they are (they were scored against the staged CSV when read)."""

    data = load_stage(_stage(year, out_root))
    path = data["stage"] / "verify.json"
    if not path.is_file():
        raise VerifyError(f"no {path}: run the verify command first")
    summary = json.loads(path.read_text(encoding="utf-8"))
    checks = {c.id: c for c in build_checks(data, "all")[0]}
    book = Book.open(data["sources"]["book"])
    for result in summary["results"]:
        check = checks.get(result["id"])
        if check is None or check.kind == "cutoffs" or result["error"]:
            continue
        claims = result["findings"] + result["unsupported"]
        result["findings"], result["unsupported"] = [], []
        for claim in claims:
            claim = {k: v for k, v in claim.items() if k != "dropped_because"}
            keep, reason = supported(check, claim, book.text(check.page))
            if keep:
                result["findings"].append(claim)
            else:
                result["unsupported"].append({**claim, "dropped_because": reason})
    summary["rescored"] = True
    path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    (data["stage"] / "verify.md").write_text(render_verify(summary), encoding="utf-8")
    summary["file"] = str(data["stage"] / "verify.md")
    return summary


def _usage_total(results: list[dict[str, Any]]) -> dict[str, int]:
    total: dict[str, int] = {}
    for r in results:
        for k, v in (r.get("usage") or {}).items():
            total[k] = total.get(k, 0) + int(v or 0)
    return total


def render_verify(s: dict[str, Any]) -> str:
    results = s["results"]
    found = [(r, f) for r in results for f in r["findings"]]
    dropped = [(r, f) for r in results for f in r["unsupported"]]
    failed = [r for r in results if r["error"]]
    cells = {k: sum(r.get("stats", {}).get(k, 0) for r in results) for k in ("cells", "agreed", "unreadable")}
    use = s.get("usage", {})
    L = [f"# Handbook verification (AI second reader) — {s['academic_year']}", "",
         f"- Model: {s.get('model')} ({s.get('provider')}); scope: {s['scope']}; {len(results)} checks "
         f"({', '.join(f'{v} {k}' for k, v in s['checks_by_kind'].items())}) in {s.get('seconds')} s",
         f"- Tokens: {use.get('input', 0):,} in, {use.get('output', 0):,} out (the cost is in Langfuse)",
         f"- **{len(found)} findings to review**; {len(dropped)} AI claims dropped (quote not on the page, or the "
         f"data already agrees with the page); "
         f"{len(failed)} checks failed",
         "- The AI is a second reader: check each finding against the PDF page before changing anything.", ""]
    if s.get("unplaced_rows"):
        L += [f"- Not checked (no source page, e.g. added by hand): {', '.join(s['unplaced_rows'])}", ""]
    for kind, heading in (("table", "Tables"), ("body", "Course sections"), ("cutoffs", "Cut-offs")):
        rows = [(r, f) for r, f in found if r["kind"] == kind]
        L += [f"## {heading}", ""]
        if kind == "cutoffs" and cells["cells"]:
            L += [f"- Values read blind: {cells['cells']:,}; agree with the staged CSV: {cells['agreed']:,}; "
                  f"unreadable: {cells['unreadable']}", ""]
        L += [f"- p.{r['page']} {r['title']} — **{f['item']}** ({f['kind'].replace('_', ' ')}): "
              f"data “{f['extracted']}” / PDF “{f['pdf']}” — {f['explanation']}" for r, f in rows] or ["- nothing found"]
        L += [""]
    if failed:
        L += ["## Checks that failed (run again, or check these pages by hand)", ""]
        L += [f"- {r['id']}: {r['error']}" for r in failed] + [""]
    if dropped:
        L += ["## AI claims dropped by the checks (for completeness)", ""]
        L += [f"- p.{r['page']} {r['title']} — {f['item']}: data “{f['extracted']}” / AI “{f['pdf']}” "
              f"— dropped: {f.get('dropped_because', 'not printed on the page')}" for r, f in dropped] + [""]
    return "\n".join(L)


# --- calibration ---------------------------------------------------------------------------------------
def _plant_table(check: Check, rng: random.Random) -> dict[str, Any] | None:
    key = rng.choice(list(check.rows))
    line = check.rows[key]
    intake = re.search(r"intake=(\d+)", line)
    grade = re.search(r"=(A|B|C|S)(?=;|$)", line)
    options = ["drop"] + (["number"] if intake else []) + (["grade"] if grade else [])
    how = rng.choice(options)
    def replace(new_line: str | None) -> None:                   # the row and its copy in the staged-data list
        if new_line is None:
            del check.rows[key]
        else:
            check.rows[key] = new_line
        check.context = [x for x in (new_line if x == line else x for x in check.context) if x is not None]

    if how == "number":
        new = str(int(intake.group(1)) + rng.choice([10, 25, 50]))
        replace(line.replace(f"intake={intake.group(1)}", f"intake={new}"))
        return {"what": f"{key}: intake {intake.group(1)} → {new}", "needles": [new], "match": "number"}
    if how == "grade":
        new = rng.choice([g for g in "ABCS" if g != grade.group(1)])
        replace(line[:grade.start(1)] + new + line[grade.end(1):])
        return {"what": f"{key}: grade {grade.group(1)} → {new}", "needles": [key], "match": "any"}
    replace(None)
    return {"what": f"row {key} removed", "needles": [key], "match": "any"}


def _plant_body(check: Check, rng: random.Random) -> dict[str, Any] | None:
    lines = check.text.splitlines()
    numbers = [(i, m) for i, l in enumerate(lines) for m in re.finditer(r"(?<![\d.])\d{2,4}(?![\d.])", l)
               if not l.startswith("#")]
    items = [i for i, l in enumerate(lines) if l.startswith("- ") and len(l) > 8]
    ors = [i for i, l in enumerate(lines) if re.search(r"\bor\b", l) and not l.startswith("#")]
    options = (["number"] if numbers else []) + (["drop"] if items else []) + (["or"] if ors else [])
    if not options:
        return None
    how = rng.choice(options)
    if how == "number":
        i, m = rng.choice(numbers)
        new = str(int(m.group()) + rng.choice([5, 10, 20])).zfill(len(m.group()))   # "04" -> "09"
        lines[i] = lines[i][:m.start()] + new + lines[i][m.end():]
        planted = {"what": f"number {m.group()} → {new}", "needles": [new], "match": "number"}
    elif how == "drop":
        i = rng.choice(items)
        planted = {"what": f"list item removed: {lines[i][2:]}", "needles": [lines[i][2:]], "match": "any"}
        del lines[i]
    else:
        i = rng.choice(ors)
        planted = {"what": f"“or” → “and” in: {lines[i]}", "needles": [lines[i]], "match": "overlap"}
        lines[i] = re.sub(r"\bor\b", "and", lines[i], count=1)
    new_text = "\n".join(lines)
    check.section_text = check.section_text.replace(check.text, new_text)   # keep the whole-section copy in step
    check.text = new_text
    return planted


def _plant_cutoffs(check: Check, rng: random.Random) -> dict[str, Any] | None:
    district, start, end = rng.choice(check.segments)
    values = check.expected[district]
    numeric = [i for i in range(start, end) if VALUE_RE.match(values[i]) and values[i] != "NQC"]
    if not numeric:
        return None
    i = rng.choice(numeric)
    old = values[i]
    new = old[:-2] + old[-1] + old[-2] if old[-1] != old[-2] else old[:-1] + str((int(old[-1]) + 3) % 10)
    values[i] = new
    return {"what": f"{check.columns[i]} / {district}: {old} → {new}",
            "needles": [f"{check.columns[i]} / {district}"], "match": "item"}


def detected(planted: dict[str, Any], findings: list[dict[str, Any]]) -> bool:
    for f in findings:
        blob = _alnum(" ".join(str(f.get(k, "")) for k in ("item", "extracted", "pdf", "explanation")))
        needles = [_alnum(n) for n in planted["needles"] if _alnum(n)]
        if planted["match"] == "item":
            if any(n == _alnum(f.get("item", "")) for n in needles):
                return True
        elif planted["match"] == "number":                 # the planted number, as a whole number
            said = " ".join(str(f.get(k, "")) for k in ("item", "extracted", "explanation"))
            if planted["needles"][0] in re.findall(r"\d+", said):
                return True
        elif planted["match"] == "overlap":
            words = _words(planted["needles"][0])
            if words and len(words & _words(" ".join(str(f.get(k, "")) for k in ("extracted", "pdf")))) >= max(2, len(words) // 2):
                return True
        elif any(n in blob for n in needles):
            return True
    return False


def calibrate(year: str | None = None, *, out_root: Path | None = None, call: Caller | None = None,
              model: str | None = None, provider: str | None = None, sample: tuple[int, int, int] = (12, 8, 4),
              seed: int = 7, workers: int = 4, dry_run: bool = False,
              progress: Callable[[int, int, dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """Plant errors in half of a sample of checks on the live year (whose data is known to be right)."""

    from .convert import live_year

    year = year or live_year()
    data = load_stage(_stage(year, out_root))
    if data["report"]["mode"] != "answer_key":
        raise HandbookError(f"calibrate on the live year ({live_year()}): its hand-made files are the right answers")
    checks, _ = build_checks(data, "all")
    rng = random.Random(seed)
    chosen: list[Check] = []
    for kind, n in zip(("body", "table", "cutoffs"), sample):
        pool = [c for c in checks if c.kind == kind and (kind != "body" or len(c.text) > 200)]
        chosen += rng.sample(pool, min(n, len(pool)))
    planter = {"table": _plant_table, "body": _plant_body, "cutoffs": _plant_cutoffs}
    for kind in ("body", "table", "cutoffs"):
        group = [c for c in chosen if c.kind == kind]
        for check in rng.sample(group, len(group) // 2):
            planted = planter[kind](check, rng)
            if planted:
                check.planted.append(planted)
    summary: dict[str, Any] = {"academic_year": data["report"]["academic_year"], "seed": seed,
                               "estimate": estimate(chosen),
                               "planted": sum(len(c.planted) for c in chosen), "checks": len(chosen)}
    if dry_run:
        summary["plan"] = [{"id": c.id, "planted": [p["what"] for p in c.planted]} for c in chosen]
        return summary
    if call is None:
        call, model, provider = _caller(provider)
    started = time.monotonic()
    results = run_checks(chosen, Book.open(data["sources"]["book"]), call, model or "", workers, progress)
    rows = []
    for check, result in zip(chosen, results):
        caught = [detected(p, result["findings"]) for p in check.planted]
        rows.append({**{k: result[k] for k in ("id", "kind", "title", "page", "error")},
                     "planted": [{**p, "caught": c} for p, c in zip(check.planted, caught)],
                     "findings": result["findings"], "unsupported": result["unsupported"],
                     "stats": result.get("stats")})
    planted = [p for r in rows for p in r["planted"]]
    clean = [r for r in rows if not r["planted"] and not r["error"]]
    summary.update({
        "model": model, "provider": provider, "seconds": round(time.monotonic() - started, 1),
        "usage": _usage_total(results), "caught": sum(p["caught"] for p in planted), "planted": len(planted),
        "clean_checks": len(clean), "false_alarms": sum(len(r["findings"]) for r in clean),
        "dropped_claims": sum(len(r["unsupported"]) for r in rows), "failed": sum(bool(r["error"]) for r in rows),
        "rows": rows})
    stage = data["stage"]
    (stage / "calibration.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    (stage / "calibration.md").write_text(render_calibration(summary), encoding="utf-8")
    summary["file"] = str(stage / "calibration.md")
    return summary


def render_calibration(s: dict[str, Any]) -> str:
    use = s.get("usage", {})
    L = [f"# Verifier calibration — {s['academic_year']} (the live year: right answers known)", "",
         f"- Model: {s.get('model')} ({s.get('provider')}); {s['checks']} checks, seed {s['seed']}, {s.get('seconds')} s; "
         f"tokens {use.get('input', 0):,} in / {use.get('output', 0):,} out",
         f"- **Planted errors caught: {s['caught']} of {s['planted']}**",
         f"- **False alarms on {s['clean_checks']} clean checks: {s['false_alarms']}**",
         f"- AI claims dropped as unsupported: {s['dropped_claims']}; failed checks: {s['failed']}", "",
         "| Check | Planted | Caught | Findings |", "|---|---|---|---|"]
    for r in s["rows"]:
        planted = "; ".join(p["what"] for p in r["planted"]) or "—"
        caught = ", ".join("yes" if p["caught"] else "**no**" for p in r["planted"]) or "—"
        found = "; ".join(f"{f['item']}: “{f['extracted']}” / “{f['pdf']}”" for f in r["findings"]) or "—"
        if r["error"]:
            found = f"failed: {r['error']}"
        L.append(f"| {r['id']} | {planted.replace('|', '/')} | {caught} | {found.replace('|', '/')[:300]} |")
    return "\n".join(L) + "\n"


__all__ = ["Check", "VerifyError", "build_checks", "calibrate", "load_stage", "run_checks", "supported", "verify"]
