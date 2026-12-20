from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from .ports import Message


@dataclass
class Session:
    """Per-conversation state. One session lives in exactly one of:
    - triage (department is None)
    - a sticky department (department set, sticky=True)
    """

    session_id: str
    tenant: str
    department: Optional[str] = None
    sticky: bool = False
    core_data: dict[str, Any] = field(default_factory=dict)  # order_id, email, ...
    history: list[Message] = field(default_factory=list)

    def enter(self, department: str, sticky: bool, core_data: dict[str, Any]) -> None:
        self.department = department
        self.sticky = sticky
        self.core_data.update(core_data)

    def leave(self, keep_core_data: bool = True) -> None:
        self.department = None
        self.sticky = False
        if not keep_core_data:
            self.core_data = {}

    def add(self, role: str, content: str) -> None:
        self.history.append(Message(role=role, content=content))
