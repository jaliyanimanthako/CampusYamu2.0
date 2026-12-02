"""The order check: a student's own list of Uni-Codes, checked against how UGC selects, with a
suggestion per course (no suggested order).

    from campusyamu.agents.my_order import check_order
    result = check_order(report, ["117G", "005A", "006B"], use_llm=False)

``analysis.analyse_order`` finds the facts and the rules' suggestions (no LLM); ``feedback`` weighs them
(one LLM call, models.<provider>.my_order), or keeps the rules' suggestions with fixed wording. CLI: ``python -m campusyamu.agents.my_order --help``.
"""

from __future__ import annotations

from typing import Any

from .analysis import DEADLINE_NOTE, MAX_CHOICES, PROMOTION_NOTE, OrderError, analyse_order
from .feedback import OrderFeedbackWriter, TemplateOrderFeedback
from .history import CutoffHistory

__all__ = ["DEADLINE_NOTE", "MAX_CHOICES", "PROMOTION_NOTE", "CutoffHistory", "OrderError",
           "OrderFeedbackWriter", "TemplateOrderFeedback", "analyse_order", "check_order"]


def check_order(report: dict[str, Any], uni_codes: list[str], use_llm: bool = True,
                writer: OrderFeedbackWriter | None = None, history: CutoffHistory | None = None) -> dict[str, Any]:
    """The facts plus the judgement (``feedback``: a summary and a suggestion per course); raises OrderError
    when the list can't be checked. There is no suggested order: the student keeps their own."""

    analysis = analyse_order(report, uni_codes, history=history or CutoffHistory())
    writer = writer or OrderFeedbackWriter(use_llm=use_llm)
    return {**analysis, "feedback": writer.write(analysis)}
