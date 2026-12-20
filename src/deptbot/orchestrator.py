"""The orchestrator: triage, routing and sticky department sessions.

Responsibilities:
- If session.department is None: classify the message against the tenant's
  departments (LLM, structured output), extract core data, hand off.
- If the session is sticky: do NOT reclassify. Just dispatch to the department.
- If a department signals exit (or is not sticky): regain control as needed.

Everything else (answering) belongs to departments, not here.
"""

from __future__ import annotations

from dataclasses import dataclass

from .config import DepartmentConfig, TenantConfig
from .ports import LLMProvider
from .registry import build, get
from .session import Session

CONFIDENCE_THRESHOLD = 0.5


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

        if session.department is None:
            return self._triage(text, session)

        dept = self.config.department(session.department)
        result = self.handler_for(dept).answer(text, session)
        session.add("assistant", result.reply)

        if result.exit:
            session.leave(keep_core_data=True)
            return result.reply + "\n\n(Torno al menu: dimmi pure su cosa posso aiutarti.)"
        return result.reply

    # -- triage ----------------------------------------------------------------

    def _triage(self, text: str, session: Session) -> str:
        decision = self._classify(text)
        if decision.department is None or decision.confidence < CONFIDENCE_THRESHOLD:
            reply = self.config.low_confidence_reply
            session.add("assistant", reply)
            return reply

        dept = self.config.department(decision.department)
        session.enter(dept.id, dept.sticky, decision.core_data or {})

        # let the department introduce itself with the original request
        result = self.handler_for(dept).answer(text, session)
        session.add("assistant", result.reply)
        if result.exit:
            session.leave()
        return result.reply

    def _classify(self, text: str) -> TriageDecision:
        catalog = "\n".join(
            f"- {d.id}: {d.description}" + (f" (es: {'; '.join(d.examples)})" if d.examples else "")
            for d in self.config.departments
        )
        prompt = (
            "Sei il router di un chatbot aziendale. Classifica il messaggio "
            f"dell'utente in uno di questi reparti:\n{catalog}\n\n"
            f"Messaggio: {text!r}\n\n"
            "Rispondi con: department (id esatto o null se nessuno), "
            "confidence (0-1), core_data (dati cardine estratti dal messaggio, "
            "es. order_id, email; dict vuoto se nessuno)."
        )
        out = self.llm.complete(prompt, schema=TriageSchema)
        return TriageDecision(
            department=out.department,
            confidence=float(out.confidence or 0),
            core_data=out.core_data or {},
        )


def build_orchestrator(config: TenantConfig, llm_port: str = "llm") -> Orchestrator:
    llm = build(llm_port, "default", config)
    return Orchestrator(config, llm)
