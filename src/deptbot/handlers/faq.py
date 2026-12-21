from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Literal

from pydantic import Field, field_validator

from deptbot.config import DepartmentConfig, HandlerOptions, TenantConfig
from deptbot.ports import ChatRequest, HandlerResult, Message
from deptbot.registry import build, register
from deptbot.session import Session

log = logging.getLogger("deptbot.handlers.faq")


@register("handler", "faq")
class FAQHandler:
    """Answers from a simple list of question/answer pairs.

    `match: keyword` (default) picks the entry sharing the most words with
    the message. `match: llm` asks the model which entry answers the
    message (structured output: an entry number or none). Either way the
    reply is the entry's answer, word for word: the model never writes
    prices or promises. If the model fails or gives no valid entry, keyword
    matching decides.
    """

    class Options(HandlerOptions):
        # each entry: ["question", "answer"] or {question: ..., answer: ...}
        faq: list[tuple[str, str]] = Field(default_factory=list)
        match: Literal["keyword", "llm"] = "keyword"

        @field_validator("faq", mode="before")
        @classmethod
        def _entries(cls, v):
            if not isinstance(v, list):
                return v
            out = []
            for entry in v:
                if isinstance(entry, dict):
                    unknown = set(entry) - {"question", "answer"}
                    if unknown or set(entry) != {"question", "answer"}:
                        raise ValueError("an FAQ entry needs exactly `question` and "
                                         f"`answer` (got {sorted(entry)})")
                    entry = (entry["question"], entry["answer"])
                out.append(entry)
            return out

    def __init__(self, dept: DepartmentConfig, config: TenantConfig):
        self.tenant, self.dept_id = config.tenant, dept.id
        self.faq: list[tuple[str, str]] = dept.options.get("faq", [])
        self.llm = (build("llm", config.components.get("llm", "default"), config)
                    if dept.options.get("match") == "llm" else None)

    def answer(self, query: str, session: Session) -> HandlerResult:
        if self.llm is not None:
            choice = self._llm_match(session)
            if choice == 0:
                return HandlerResult(reply="", transfer=True)
            if choice is not None:
                return HandlerResult(reply=self.faq[choice - 1][1])
        return self._keyword_match(query)

    def _llm_match(self, session: Session) -> int | None:
        """1-based entry number, 0 for "none applies", None if unusable."""
        entries = "\n".join(f"{i}. {q}" for i, (q, _) in enumerate(self.faq, 1))
        system = ("Pick the FAQ entry that answers the user's last message. "
                  "Entries (number. topic):\n" + entries + "\n\n"
                  "Return `entry`: the number, or 0 if none of them answers it.")
        try:
            out = self.llm.chat(ChatRequest(
                messages=[Message(role="system", content=system), *session.history[-4:]],
                schema=FAQChoice)).content
        except Exception as e:  # say so: the reply alone would hide the failure
            log.warning("faq: the model failed, using keywords: tenant=%s department=%s "
                        "error=%s", self.tenant, self.dept_id, e)
            return None
        entry = getattr(out, "entry", None)
        if isinstance(entry, int) and 0 <= entry <= len(self.faq):
            return entry
        return None

    def _keyword_match(self, query: str) -> HandlerResult:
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


@dataclass
class FAQChoice:
    entry: int | None = None
