from __future__ import annotations

import re

from deptbot.config import DepartmentConfig, TenantConfig
from deptbot.ports import HandlerResult
from deptbot.registry import register
from deptbot.session import Session


def _norm(text: str) -> str:
    """Lowercase and strip punctuation so exit phrases match exactly."""
    return re.sub(r"[^\w\s]", "", text.lower()).strip()


@register("handler", "custom")
class CustomHandler:
    """Sticky department example: assistance with the user's order.

    Demonstrates the patterns of a business department:
    - sticky session: stays here until an EXACT exit phrase
    - core_data: an order id given in a later message is captured and
      merged into the session (the orchestrator updates session.core_data);
      the newest one wins over the stored one
    - transfer: a message about a different topic is handed back to the
      orchestrator, which re-triages the SAME message

    Replace the mock data with your client's API (orders, CRM, tickets...).
    """

    ORDERS = {  # mock backend
        "12345": {"status": "spedito", "eta": "martedi 22 dicembre"},
    }

    # topics that belong to other departments: hand back to the orchestrator
    TRANSFER_TOPICS = ("cost", "prezzo", "orari", "paga")

    # Stopgap until declared slots (ADR 0003): a number is an order id only
    # next to an order cue, or as a short answer right after the bot asked
    # for it. "abito a Milano, cap 20121" must not become order 20121.
    ORDER_ID = re.compile(r"\b\d{4,}\b")
    ORDER_CUE = re.compile(r"\b(ordin\w*|spedizion\w*)\b")
    MAX_WORDS_AFTER_PROMPT = 4  # "è il 12345", "il numero è 12345"

    ASK_ORDER = "Dimmi il numero del tuo ordine e controllo subito lo stato."
    NOT_FOUND = "Non trovo l'ordine {order_id}, puoi ricontrollare il numero?"

    def __init__(self, dept: DepartmentConfig, config: TenantConfig):
        self.exit_phrases = {_norm(p) for p in dept.exit_phrases} or {
            "menu", "torna al menu", "esci",
        }

    def answer(self, query: str, session: Session) -> HandlerResult:
        q = _norm(query)

        # exact match only: "ho un altro ordine" must NOT exit the department
        if q in self.exit_phrases:
            return HandlerResult(reply="Perfetto, ti riporto al menu principale.", exit=True)

        # capture an order id given at any point of the conversation
        new_id = self._order_id(q, session)
        core = {"order_id": new_id} if new_id else {}

        # out-of-domain request: let the orchestrator re-triage this message
        if any(t in q for t in self.TRANSFER_TOPICS) and not core:
            return HandlerResult(reply="", transfer=True)

        # the id in THIS message wins over the one stored in the session
        order_id = core.get("order_id") or session.core_data.get("order_id")
        if order_id and order_id in self.ORDERS:
            o = self.ORDERS[order_id]
            return HandlerResult(
                reply=f"Il tuo ordine {order_id} risulta {o['status']}, "
                      f"con consegna prevista {o['eta']}.",
                core_data=core,
            )
        if order_id:
            return HandlerResult(
                reply=self.NOT_FOUND.format(order_id=order_id),
                core_data=core,
            )
        return HandlerResult(
            reply=self.ASK_ORDER,
            core_data=core,
        )

    def _order_id(self, q: str, session: Session) -> str | None:
        m = self.ORDER_ID.search(q)
        if not m:
            return None
        if self.ORDER_CUE.search(q):
            return m.group(0)
        if self._just_asked_for_order(session) and len(q.split()) <= self.MAX_WORDS_AFTER_PROMPT:
            return m.group(0)
        return None

    def _just_asked_for_order(self, session: Session) -> bool:
        # history ends with the current user message; the bot turn before it
        # is the last assistant message
        previous = next((m.content for m in reversed(session.history)
                         if m.role == "assistant"), "")
        return previous in (self.ASK_ORDER,) or previous.startswith(
            self.NOT_FOUND.split("{")[0])
