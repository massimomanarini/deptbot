"""The orchestrator: triage, routing and sticky department sessions.

Semantics:
- In triage (department is None): classify the message against the tenant's
  departments (LLM, structured output), extract core data, hand off.
- In a sticky department: do NOT reclassify. Dispatch to the department.
  A handler may signal:
    exit=True     -> back to triage for the next message
    transfer=True -> the user changed topic: re-triage THIS message
- In a non-sticky department: every message goes through triage again
  (per-turn routing), keeping core data across turns.

Everything else (answering) belongs to departments, not here.
"""

from __future__ import annotations

from dataclasses import dataclass

from .config import DepartmentConfig, TenantConfig
from .ports import ChatRequest, LLMProvider, Message
from .registry import build, get
from .session import Session

CONFIDENCE_THRESHOLD = 0.5
EXIT_SUFFIX = "\n\n(Torno al menu: dimmi pure su cosa posso aiutarti.)"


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

    # -- main loop ------------------------------------------------------------

    def handle(self, text: str, session: Session) -> str:
        session.add("user", text)

        # non-sticky departments route per turn: back to triage with this msg
        if session.department is not None and not session.sticky:
            session.leave(keep_core_data=True)

        if session.department is None:
            return self._triage(text, session)

        return self._dispatch(text, session)

    # -- dispatch to a department ----------------------------------------------

    def _dispatch(self, text: str, session: Session) -> str:
        dept = self.config.department(session.department)
        result = self.handler_for(dept).answer(text, session)
        if result.core_data:
            session.core_data.update(result.core_data)

        if result.transfer:
            # user changed topic mid-conversation: re-triage this same message
            session.leave(keep_core_data=True)
            return self._triage(text, session, from_department=dept.id)

        if result.exit:
            session.leave(keep_core_data=True)
            reply = result.reply + EXIT_SUFFIX
            session.add("assistant", reply)
            return reply

        session.add("assistant", result.reply)
        return result.reply

    # -- triage ----------------------------------------------------------------

    def _triage(self, text: str, session: Session,
                from_department: str | None = None) -> str:
        decision = self._classify(text, session)
        dept = (self.config.department(decision.department)
                if decision.department else None)

        # unknown department, low confidence, or a transfer loop (the handler
        # of the department we just came from says "not mine" again)
        if (dept is None
                or decision.confidence < CONFIDENCE_THRESHOLD
                or dept.id == from_department):
            reply = self.config.low_confidence_reply
            session.add("assistant", reply)
            return reply

        session.enter(dept.id, dept.sticky, decision.core_data or {})
        result = self.handler_for(dept).answer(text, session)
        if result.core_data:
            session.core_data.update(result.core_data)

        if result.transfer:
            session.leave(keep_core_data=True)
            return self._triage(text, session, from_department=dept.id)

        if result.exit:
            session.leave()
        session.add("assistant", result.reply)
        return result.reply

    # -- classification ----------------------------------------------------------

    def _classify(self, text: str, session: Session) -> TriageDecision:
        catalog = "\n".join(
            f"- {d.id}: {d.description}" + (f" (es: {'; '.join(d.examples)})" if d.examples else "")
            for d in self.config.departments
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
            core_data=out.core_data or {},
        )


def build_orchestrator(config: TenantConfig, llm_port: str = "llm") -> Orchestrator:
    llm = build(llm_port, "default", config)
    return Orchestrator(config, llm)
