from datetime import datetime
from pydantic import BaseModel, Field


class PairingIn(BaseModel):
    name: str = Field("", max_length=100)


class AgentPairIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)
    name: str = Field(min_length=1, max_length=100)
    os: str = Field("", max_length=20)


class LocalHit(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    title: str = Field(min_length=1, max_length=200)
    excerpt: str = Field(min_length=1, max_length=1500)
    score: float = 0.0
    modified: str | None = Field(None, max_length=40)


class ResultsIn(BaseModel):
    results: list[LocalHit] = Field(default_factory=list, max_length=10)


class StatsIn(BaseModel):
    files: int = Field(0, ge=0)
    chunks: int = Field(0, ge=0)
    folders: int = Field(0, ge=0)
    unreadable: int = Field(0, ge=0)
    version: str = Field("", max_length=20)


class DeviceOut(BaseModel):
    id: str
    name: str
    os: str
    paired_at: datetime | None
    last_seen_at: datetime | None
    online: bool
    stats: dict
    owner: str | None = None
