import re
from datetime import datetime
from pydantic import BaseModel, Field, field_validator

GUID = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
_PRINCIPAL = re.compile(r"^(user|role|mail):\S+$|^tenant:\*$")


class M365SourceIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    azure_tenant_id: str = Field(pattern=r"^([0-9a-fA-F-]{36}|[A-Za-z0-9][A-Za-z0-9.\-]{2,98})$")
    client_id: str = Field(pattern=GUID)
    client_secret: str = Field(min_length=8, max_length=100)
    mailboxes: list[str] = Field(min_length=1, max_length=50)
    days: int = Field(90, ge=1, le=3650)
    extra_acl: list[str] = []
    allow_external: bool = False

    @field_validator("mailboxes")
    @classmethod
    def _mb(cls, v):
        out = [m.strip().lower() for m in v]
        if any(not re.fullmatch(r"[^@\s|]+@[^@\s|]+\.[^@\s|]+", m) for m in out):
            raise ValueError("adresse de boîte invalide")
        return list(dict.fromkeys(out))

    @field_validator("extra_acl")
    @classmethod
    def _acl(cls, v):
        if any(not _PRINCIPAL.match(x) for x in v):
            raise ValueError("principal invalide (user:<id>, role:<nom>, mail:<adresse>, tenant:*)")
        return v


class SecretIn(BaseModel):
    client_secret: str = Field(min_length=8, max_length=100)


class EmailItem(BaseModel):
    id: str
    subject: str
    sender: str
    to: list[str]
    sent_at: datetime | None
    mailbox: str
    attachments: int


class PersonOut(BaseModel):
    address: str
    name: str = ""
    kind: str = "to"


class AttachmentOut(BaseModel):
    filename: str
    size: int
    mime_type: str
    searchable: bool


class ThreadItem(BaseModel):
    id: str
    subject: str
    sender: str
    sent_at: datetime | None


class EmailDetail(EmailItem):
    recipients: list[PersonOut]
    body: str
    document_id: str | None
    attachment_list: list[AttachmentOut]
    thread: list[ThreadItem]


class SummaryOut(BaseModel):
    summary: str
    used: list[ThreadItem]
