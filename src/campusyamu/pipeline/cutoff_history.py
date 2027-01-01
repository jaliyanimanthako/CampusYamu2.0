"""Past cut-offs per year for the courses of a saved report (the chart on the course page).

New reports carry them in each row (``cutoff_history``, pipeline.graph). Reports saved before that do not: they are
filled in when read, from the Z-score database (local SQLite, no AI), with the same lookup the pipeline uses.
"""

from __future__ import annotations

from typing import Any

from campusyamu.agents.zscore import ZScoreAgent

from .graph import match_reports


def add_cutoff_history(report: dict[str, Any], zscore: ZScoreAgent) -> dict[str, Any]:
    """Fills ``cutoff_history`` in the rows that have an estimate but no past years; changes and returns ``report``."""

    profile = report.get("profile") or {}
    z, district = profile.get("z_score"), profile.get("admission_district")
    stream = profile.get("student_stream") or profile.get("stream")
    if z is None or not district:
        return report
    found: dict[str, list[dict[str, Any]]] = {}
    for rows in (report.get("bands") or {}).values():
        for row in rows:
            course = row.get("zscore_course")
            if not course or row.get("predicted_cutoff") is None or row.get("cutoff_history"):
                continue
            if course not in found:
                found[course] = zscore.analyze(district=district, course=course, z_score=float(z), limit=200,
                                               stream=stream).get("reports", [])
            match, _ = match_reports(row.get("zscore_institution") or "", found[course])
            if match:       # an old report keeps its own estimate: no year after the ones it was made from
                last = str(row.get("latest_year") or "9")
                row["cutoff_history"] = [h for h in match["history"] if h["academic_year"] <= last]
    return report
