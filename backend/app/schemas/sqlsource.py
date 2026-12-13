from typing import Literal
from pydantic import BaseModel, Field, field_validator

PRINCIPAL = r"^(role:[^\s]{1,64}|user:[0-9a-f-]{1,40}|mail:[^\s@]+@[^\s@]+|tenant:\*)$"


class SqlConnIn(BaseModel):
    dialect: Literal["mssql", "mysql", "postgresql"]
    host: str = Field(min_length=1, max_length=255, pattern=r"^[A-Za-z0-9.\-_:\[\]\\]+$")
    port: int | None = Field(None, ge=1, le=65535)
    database: str = Field(min_length=1, max_length=128)
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=512)
    ssl: bool = False


class SqlTableIn(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    label: str = Field(min_length=1, max_length=60)
    description: str = Field("", max_length=300)
    columns: list[str] = Field(min_length=1, max_length=200)
    key: str | None = None  # identifiant de ligne, requis pour les fiches
    title_column: str | None = None
    acl: list[str] = Field(min_length=1, max_length=50)
    index: bool = True  # fiches consultables par la recherche
    analytics: bool = True  # questions chiffrées (requêtes générées)

    @field_validator("acl")
    @classmethod
    def _acl(cls, v):
        import re
        bad = [p for p in v if not re.match(PRINCIPAL, p)]
        if bad:
            raise ValueError(f"principal invalide : {bad[0]} (role:<nom>, user:<id>, mail:<adresse> ou tenant:*)")
        return v


class SqlSourceIn(SqlConnIn):
    name: str = Field(min_length=1, max_length=200)
    tables: list[SqlTableIn] = Field(min_length=1, max_length=100)
    max_rows: int = Field(20000, ge=1, le=200000)
    allow_external: bool = False
