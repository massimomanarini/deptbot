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
    - core_data: an order id appearing in ANY message is captured and
      merged into the session (the orchestrator updates session.core_data)
    - transfer: a message about a different topic is handed back to the
      orchestrator, which re-triages the SAME message

    Replace the mock data with your client's API (orders, CRM, tickets...).
    """

    ORDERS = {  # mock backend
        "12345": {"status": "spedito", "eta": "martedi 22 dicembre"},
    }

    # topics that belong to other departments: hand back to the orchestrator
    TRANSFER_TOPICS = ("cost", "prezzo", "orari", "paga")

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
        m = re.search(r"\d{4,}", q)
        core = {"order_id": m.group(0)} if m else {}

        # out-of-domain request: let the orchestrator re-triage this message
        if any(t in q for t in self.TRANSFER_TOPICS) and not core:
            return HandlerResult(reply="", transfer=True)

        order_id = session.core_data.get("order_id") or core.get("order_id")
        if order_id and order_id in self.ORDERS:
            o = self.ORDERS[order_id]
            return HandlerResult(
                reply=f"Il tuo ordine {order_id} risulta {o['status']}, "
                      f"con consegna prevista {o['eta']}.",
                core_data=core,
            )
        if order_id:
            return HandlerResult(
                reply=f"Non trovo l'ordine {order_id}, puoi ricontrollare il numero?",
                core_data=core,
            )
        return HandlerResult(
            reply="Dimmi il numero del tuo ordine e controllo subito lo stato.",
            core_data=core,
        )
