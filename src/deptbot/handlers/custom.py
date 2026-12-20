from __future__ import annotations

from deptbot.config import DepartmentConfig, TenantConfig
from deptbot.ports import HandlerResult
from deptbot.registry import register
from deptbot.session import Session


@register("handler", "custom")
class CustomHandler:
    """Sticky department example: assistance with the user's order.

    This is the pattern for business departments: the session arrives already
    'logged in' (core_data extracted at triage), stays sticky, and only an
    explicit exit phrase hands control back to the orchestrator.

    Replace the mock data with your client's API (orders, CRM, tickets...).
    """

    ORDERS = {  # mock backend
        "12345": {"status": "spedito", "eta": "martedi 22 dicembre"},
    }

    EXIT_REPLIES = ("menu", "torna al menu", "altro", "esci")

    def __init__(self, dept: DepartmentConfig, config: TenantConfig):
        self.exit_phrases = tuple(
            p.lower() for p in (dept.exit_phrases or list(self.EXIT_REPLIES))
        )

    def answer(self, query: str, session: Session) -> HandlerResult:
        q = query.lower().strip()
        if any(p in q for p in self.exit_phrases):
            return HandlerResult(reply="Perfetto, ti riporto al menu principale.", exit=True)

        order_id = session.core_data.get("order_id")
        if order_id and order_id in self.ORDERS:
            o = self.ORDERS[order_id]
            return HandlerResult(
                reply=f"Il tuo ordine {order_id} risulta {o['status']}, "
                      f"con consegna prevista {o['eta']}."
            )
        if order_id:
            return HandlerResult(reply=f"Non trovo l'ordine {order_id}, puoi ricontrollare il numero?")
        return HandlerResult(reply="Dimmi il numero del tuo ordine e controllo subito lo stato.")
