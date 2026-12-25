"""Stage 1 of stopping account sharing (one account searching for many students): measure only, block nothing.

Every saved search leaves two short fingerprints of the results it was run with (search_prints table, through
MemoryStore.note_search_print). The admin API lists accounts that searched with several (GET /admin/v1/users/sharing):

    profile  stream + A/L subjects with their grades + Z-score + admission district. A new one each time anything
             changes, so one student trying "what if my Z-score were higher" also makes several.
    core     stream + the A/L subject names (no grades) + admission district. One student can't change these (short of
             fixing a typo), so several cores on one account is the strong sign of several students.

Only the hashes are kept, never the marks. The same student typing the same results in another order or case gets
the same prints. CGT, O/L, home town and interests are left out: they are fixed for typos or tried out freely.
"""

from __future__ import annotations

import hashlib
from typing import Any

VERSION = "v1"            # change it if the recipe changes, so old and new prints never look like different students


def _text(value: Any) -> str:
    return " ".join(str(value or "").split()).casefold()


def _digest(*parts: str) -> str:
    return hashlib.sha256("|".join((VERSION, *parts)).encode("utf-8")).hexdigest()[:16]


def prints(form: dict[str, Any]) -> tuple[str, str] | None:
    """(profile, core) of the results in a search form, or None when the form has no A/L subjects to go by."""

    subjects = sorted((_text(row.get("subject")), _text(row.get("grade")).upper())
                      for row in form.get("al") or [] if isinstance(row, dict) and _text(row.get("subject")))
    if not subjects:
        return None
    stream, district = _text(form.get("stream")), _text(form.get("admission_district"))
    try:
        z = f"{float(form['z_score']):.4f}" if form.get("z_score") not in (None, "") else ""
    except (TypeError, ValueError):
        z = ""
    names = ",".join(name for name, _ in subjects)
    graded = ",".join(f"{name}:{grade}" for name, grade in subjects)
    return _digest("profile", stream, graded, z, district), _digest("core", stream, names, district)
