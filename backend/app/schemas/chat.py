from datetime import datetime
from pydantic import BaseModel, Field


class ConversationOut(BaseModel):
    id: str
    title: str
    created_at: datetime


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=8000)
    use_documents: bool = True
    general_fallback: bool = False  # aucun document pertinent → réponse de culture générale, signalée comme telle


class MessageOut(BaseModel):
    id: str
    role: str
    content: str
    sources: list = []
    created_at: datetime


class FileOut(BaseModel):
    id: str
    filename: str
    size: int
    chunks: int
    ocr: bool = False
    created_at: datetime
