from __future__ import annotations

from deptbot.config import DepartmentConfig, HandlerOptions, TenantConfig
from deptbot.ports import ChatRequest, HandlerResult, Message
from deptbot.registry import build, register
from deptbot.session import Session


@register("handler", "rag")
class RAGHandler:
    """RAG department: retrieval over a vector store + LLM synthesis.

    Requires the `vector_store` and `embedding` components in the tenant
    config (e.g. in_memory, qdrant, pgvector, or an external SaaS). The store
    is not imported here: it is resolved from the registry, so each tenant
    can pick its own implementation without touching the core.
    """

    class Options(HandlerOptions):
        collection: str | None = None  # default: the tenant id

    def __init__(self, dept: DepartmentConfig, config: TenantConfig):
        self.collection = dept.options.get("collection") or config.tenant
        self.store = build("vector_store", config.components["vector_store"], config)
        self.llm = build("llm", config.components.get("llm", "default"), config)

    def answer(self, query: str, session: Session) -> HandlerResult:
        docs = self.store.search(self.collection, query, k=4)
        if not docs:
            # nothing retrieved: "not mine", the orchestrator tries elsewhere
            return HandlerResult(reply="", transfer=True)
        context = "\n---\n".join(d.text for d in docs)
        response = self.llm.chat(ChatRequest(messages=[
            Message(role="system", content=(
                "Rispondi alla domanda dell'utente usando SOLO il contesto."
            )),
            Message(role="user", content=f"Contesto:\n{context}\n\nDomanda: {query}"),
        ]))
        return HandlerResult(reply=response.content)
