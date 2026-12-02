"""Past cut-offs per year for one course row, from the Z-score database (local SQLite, no LLM).

Reports made since the order check was added carry them in each row (``cutoff_history``); this
fills them in for reports saved before that, with the same lookup the pipeline uses.
"""

from __future__ import annotations

from typing import Any

from campusyamu.agents.zscore import ZScoreAgent


class CutoffHistory:
    def __init__(self, zscore: ZScoreAgent | None = None) -> None:
        self._zscore = zscore
        self._cache: dict[tuple, list[dict[str, Any]]] = {}

    @property
    def zscore(self) -> ZScoreAgent:
        if self._zscore is None:
            self._zscore = ZScoreAgent()
        return self._zscore

    def __call__(self, row: dict[str, Any], profile: dict[str, Any]) -> list[dict[str, Any]] | None:
        from campusyamu.pipeline.graph import match_reports

        course, z = row.get("zscore_course"), profile.get("z_score")
        district = profile.get("admission_district")
        if not course or z is None or not district:
            return None
        stream = profile.get("student_stream") or profile.get("stream")
        key = (district, course, stream)
        if key not in self._cache:
            self._cache[key] = self.zscore.analyze(district=district, course=course, z_score=float(z),
                                                   limit=200, stream=stream).get("reports", [])
        report, _ = match_reports(row.get("zscore_institution") or "", self._cache[key])
        return report.get("history") if report else None
