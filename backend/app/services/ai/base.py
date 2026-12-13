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


def stream_chat(ai, messages: list[ChatMessage]):
    """Morceaux de texte au fil de l'eau ; repli sur une réponse en un bloc si le fournisseur ne diffuse pas."""
    if hasattr(ai, "stream"):
        yield from ai.stream(messages)
    else:
        yield ai.chat(messages)
