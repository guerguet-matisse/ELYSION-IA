from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


class ConversationOut(BaseModel):
    id: str
    title: str
    created_at: datetime


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=8000)
    use_documents: bool = True
    data: Literal["auto", "only", "off"] = "auto"
    local: bool = True  # fichiers personnels de l'utilisateur sur ses PC (agent ELYSION en ligne)  # bases SQL : auto (questions chiffrées), uniquement, jamais
    general_fallback: bool = False  # aucun document pertinent → réponse de culture générale, signalée comme telle


class MessageOut(BaseModel):
    id: str
    role: str
    content: str
    sources: list = []
    created_at: datetime
    feedback: int | None = None  # avis de l'utilisateur courant (+1 / -1)


class FeedbackIn(BaseModel):
    rating: Literal[-1, 0, 1]  # 0 : retire l'avis
    comment: str = Field("", max_length=500)


class FileOut(BaseModel):
    id: str
    filename: str
    size: int
    chunks: int
    ocr: bool = False
    created_at: datetime
