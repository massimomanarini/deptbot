"""The orchestrator: triage, routing and sticky department sessions.

Every message goes through one bounded pipeline (ADR 0002, steps 3 to 6):

0. Exit check: if the session is in a department and the normalized message
   equals one of its exit phrases (else the tenant's), the session returns
   to triage with the tenant's `exit_reply`. No handler is called.
1. Route: in a sticky department, dispatch to it; otherwise triage
   (non-sticky departments are triaged on every message, core data is kept).
2. Call the department's handler. It may signal:
     exit=True     -> "my task is finished": back to triage for the next
                      message, with the handler's reply
     transfer=True -> "not mine": triage THIS message again, with the
                      current department excluded
3. At most one transfer per message. If no other department takes the
   message, or that department transfers too, the transfer is declined: the
   session stays where it was and the reply is the tenant's
   `out_of_scope_reply`.
4. If the LLM provider fails (LLMError) the reply is the tenant's
   `error_reply` and the session stays where it was.
5. Commit department, sticky flag and core data to the session in one step.
   Handlers work on a draft of the session, so nothing is lost on the way.

Everything else (answering) belongs to departments, not here.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace

from .config import DepartmentConfig, TenantConfig
from .ports import ChatRequest, HandlerResult, LLMError, LLMProvider, Message
from .registry import build, get
from .session import Session
from .text import normalize  # exit phrases match exactly after this

CONFIDENCE_THRESHOLD = 0.5

log = logging.getLogger("deptbot.orchestrator")


@dataclass
class TriageDecision:
    department: str | None
    confidence: float
    core_data: dict


@dataclass
class TriageSchema:
    """Structured output contract for the classifier."""
    department: str | None = None
    confidence: float = 0.0
    core_data: dict | None = None


@dataclass
class _Outcome:
    """What a turn decided. Applied to the session only by _commit()."""
    reply: str
    department: str | None
    sticky: bool
    core_data: dict = field(default_factory=dict)


class Orchestrator:
    def __init__(self, config: TenantConfig, llm: LLMProvider):
        self.config = config
        self.llm = llm
        self._handlers: dict[str, object] = {}

    # -- handler resolution (lazy, one instance per department) ----------------

    def handler_for(self, dept: DepartmentConfig):
        if dept.id not in self._handlers:
            cls = get("handler", dept.handler)
            self._handlers[dept.id] = cls(dept, self.config)
        return self._handlers[dept.id]

    # -- main pipeline -----------------------------------------------------------

    def handle(self, text: str, session: Session) -> str:
        session.add("user", text)

        if self._is_exit(text, session):
            outcome = _Outcome(self.config.exit_reply, None, False)
            self._commit(session, outcome)
            return outcome.reply

        try:
            outcome = self._turn(text, session)
        except LLMError as e:
            # the provider failed: tell the user, leave the session as it was
            log.warning("llm error: tenant=%s department=%s error=%s",
                        self.config.tenant, session.department, e)
            outcome = _Outcome(self.config.error_reply, session.department, session.sticky)
        self._commit(session, outcome)
        return outcome.reply

    def exit(self, session: Session) -> str:
        """The widget's menu button: back to triage, as an exit phrase would."""
        outcome = _Outcome(self.config.exit_reply, None, False)
        self._commit(session, outcome)
        return outcome.reply

    def _turn(self, text: str, session: Session) -> _Outcome:
        current = (self.config.department(session.department)
                   if session.department and session.sticky else None)

        if current is not None:
            # sticky: never re-triage, unless the department says "not mine"
            result = self._answer(current, text, session, {})
            if result.transfer:
                outcome = (self._triage_and_answer(text, session, exclude=current.id)
                           or self._declined(session))
            else:
                outcome = self._outcome(current, result, {})
        else:
            outcome = self._route(text, session)
        return outcome

    def _route(self, text: str, session: Session) -> _Outcome:
        """Triage a message, allowing the chosen department one transfer."""
        decision = self._classify(session)
        dept = self._accept(decision)
        if dept is None:
            return _Outcome(self.config.low_confidence_reply,
                            session.department, session.sticky)
        result = self._answer(dept, text, session, decision.core_data)
        if result.transfer:
            return (self._triage_and_answer(text, session, exclude=dept.id)
                    or self._declined(session))
        return self._outcome(dept, result, decision.core_data)

    def _triage_and_answer(self, text: str, session: Session,
                           exclude: str) -> _Outcome | None:
        """The transfer: triage without `exclude`. None means declined."""
        decision = self._classify(session, exclude=exclude)
        dept = self._accept(decision, exclude=exclude)
        if dept is None:
            return None
        result = self._answer(dept, text, session, decision.core_data)
        if result.transfer:
            return None  # at most one transfer per message
        return self._outcome(dept, result, decision.core_data)

    def _declined(self, session: Session) -> _Outcome:
        return _Outcome(self.config.out_of_scope_reply,
                        session.department, session.sticky)

    # -- steps -------------------------------------------------------------------

    def _is_exit(self, text: str, session: Session) -> bool:
        dept = (self.config.department(session.department)
                if session.department else None)
        if dept is None:
            return False
        phrases = dept.exit_phrases or self.config.exit_phrases
        return normalize(text) in {normalize(p) for p in phrases}

    def _accept(self, decision: TriageDecision,
                exclude: str | None = None) -> DepartmentConfig | None:
        """The department the decision points to, if it may take the message."""
        if decision.confidence < CONFIDENCE_THRESHOLD or not decision.department:
            return None
        if decision.department == exclude:
            return None
        return self.config.department(decision.department)  # None if unknown

    def _answer(self, dept: DepartmentConfig, text: str, session: Session,
                triage_data: dict) -> HandlerResult:
        """Call a handler on a draft of the session (as if it had entered)."""
        draft = replace(session, department=dept.id, sticky=dept.sticky,
                        core_data={**session.core_data, **triage_data},
                        history=list(session.history))
        return self.handler_for(dept).answer(text, draft)

    def _outcome(self, dept: DepartmentConfig, result: HandlerResult,
                 triage_data: dict) -> _Outcome:
        core_data = {**triage_data, **(result.core_data or {})}
        if result.exit:
            return _Outcome(result.reply, None, False, core_data)
        return _Outcome(result.reply, dept.id, dept.sticky, core_data)

    def _commit(self, session: Session, outcome: _Outcome) -> None:
        session.department = outcome.department
        session.sticky = outcome.sticky
        session.core_data.update(outcome.core_data)
        session.add("assistant", outcome.reply)

    # -- classification ----------------------------------------------------------

    def _classify(self, session: Session, exclude: str | None = None) -> TriageDecision:
        catalog = "\n".join(
            f"- {d.id}: {d.description}" + (f" (es: {'; '.join(d.examples)})" if d.examples else "")
            for d in self.config.departments if d.id != exclude
        )
        messages = [
            Message(role="system", content=(
                "Sei il router di un chatbot aziendale. Classifica il messaggio "
                f"dell'utente in uno di questi reparti:\n{catalog}\n\n"
                "Rispondi con: department (id esatto o null se nessuno), "
                "confidence (0-1), core_data (dati cardine estratti dal messaggio, "
                "es. order_id, email; dict vuoto se nessuno)."
            )),
            *session.history,  # already ends with the current user message
        ]
        out = self.llm.chat(ChatRequest(messages=messages, schema=TriageSchema)).content
        return TriageDecision(
            department=out.department,
            confidence=float(out.confidence or 0),
            core_data=out.core_data if isinstance(out.core_data, dict) else {},
        )


def build_orchestrator(config: TenantConfig, llm_port: str = "llm") -> Orchestrator:
    llm = build(llm_port, "default", config)
    return Orchestrator(config, llm)
