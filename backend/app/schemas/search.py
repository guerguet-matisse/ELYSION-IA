from pydantic import BaseModel


class SearchHit(BaseModel):
    document_id: str
    title: str
    path: str
    position: int
    excerpt: str
    cos: float | None
    lex: float | None
    score: float
    rerank: float | None = None


class SearchOut(BaseModel):
    degraded: bool
    hits: list[SearchHit]
