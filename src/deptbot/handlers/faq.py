from __future__ import annotations

import re

from pydantic import Field

from deptbot.config import DepartmentConfig, HandlerOptions, TenantConfig
from deptbot.ports import HandlerResult
from deptbot.registry import register
from deptbot.session import Session


@register("handler", "faq")
class FAQHandler:
    """Answers from a simple list of question/answer pairs.

    Matching is keyword-based for the demo. Settings come from the
    department's `options:` key, validated against `Options`.
    """

    class Options(HandlerOptions):
        faq: list[tuple[str, str]] = Field(default_factory=list)  # (question, answer)

    def __init__(self, dept: DepartmentConfig, config: TenantConfig):
        self.faq: list[tuple[str, str]] = dept.options.get("faq", [])

    def answer(self, query: str, session: Session) -> HandlerResult:
        q = query.lower()
        best, score = None, 0
        for question, reply in self.faq:
            s = sum(1 for w in re.findall(r"\w+", question.lower()) if w in q)
            if s > score:
                best, score = reply, s
        if best:
            return HandlerResult(reply=best)
        # no match: "not mine", the orchestrator tries another department
        return HandlerResult(reply="", transfer=True)
