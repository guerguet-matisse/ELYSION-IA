from datetime import datetime
from pydantic import BaseModel, Field


class SourceIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: str = "filesystem"
    root: str
    acl: list[str] = ["role:admin"]
    allow_external: bool = False  # autorise l'envoi des extraits à un fournisseur IA externe


class SourceOut(BaseModel):
    id: str
    name: str
    kind: str
    config: dict
    is_active: bool


class JobOut(BaseModel):
    id: str
    data_source_id: str
    status: str
    stats: dict
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    trigger: str | None = "manual"
    created_at: datetime | None = None


class DocumentOut(BaseModel):
    id: str
    data_source_id: str
    path: str
    title: str
    mime_type: str
    index_state: str
    meta: dict
    source_modified_at: datetime | None


class ChunkOut(BaseModel):
    position: int
    content: str
