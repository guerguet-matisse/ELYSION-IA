from dataclasses import dataclass
from typing import Protocol


@dataclass
class ChatMessage:
    role: str  # system | user | assistant
    content: str


class AIError(Exception):
    """Erreur du fournisseur IA (indisponible, refus, réponse invalide)."""


class ChatProvider(Protocol):
    name: str
    is_external: bool

    def chat(self, messages: list[ChatMessage]) -> str: ...
