from typing import Literal
from pydantic import BaseModel, Field, field_validator

ACL = r"^(role:[^\s]{1,64}|user:[0-9a-f-]{1,40}|mail:[^\s@]+@[^\s@]+|tenant:\*)$"
HOST = r"^[A-Za-z0-9.\-_\[\]:]+$"


def _acl(v: list[str]) -> list[str]:
    import re
    bad = [p for p in v if not re.match(ACL, p)]
    if bad:
        raise ValueError(f"principal invalide : {bad[0]} (role:<nom>, user:<id>, mail:<adresse> ou tenant:*)")
    return v


class SmbIn(BaseModel):
    server: str = Field(min_length=1, max_length=255, pattern=HOST)
    share: str = Field(min_length=1, max_length=80)
    path: str = Field("", max_length=500)
    username: str = Field("", max_length=128)
    domain: str = Field("", max_length=64)
    password: str = Field("", max_length=256)
    port: int = Field(445, ge=1, le=65535)
    encrypt: bool = True  # SMB 3 chiffré (désactiver seulement pour un ancien NAS)


class SmbSourceIn(SmbIn):
    name: str = Field(min_length=1, max_length=200)
    acl: list[str] = Field(min_length=1, max_length=50)
    _v = field_validator("acl")(classmethod(lambda cls, v: _acl(v)))


class EwsIn(BaseModel):
    url: str = Field(min_length=8, max_length=300, pattern=r"^https://[^\s/]+/.*$")  # https://mail.entreprise.local/EWS/Exchange.asmx
    username: str = Field(min_length=1, max_length=128)  # DOMAINE\\compte ou compte@domaine
    password: str = Field(min_length=1, max_length=256)
    auth: Literal["NTLM", "basic"] = "NTLM"
    access: Literal["delegate", "impersonation"] = "delegate"


MAIL = r"^[^\s@]{1,64}@[^\s@]{1,190}\.[^\s@]{2,}$"


class EwsTestIn(EwsIn):
    mailbox: str = Field(pattern=MAIL, max_length=254)


class EwsSourceIn(EwsIn):
    name: str = Field(min_length=1, max_length=200)
    mailboxes: list[str] = Field(min_length=1, max_length=500)
    days: int = Field(90, ge=1, le=3650)
    extra_acl: list[str] = Field(default_factory=list, max_length=50)
    _v = field_validator("extra_acl")(classmethod(lambda cls, v: _acl(v)))

    @field_validator("mailboxes")
    @classmethod
    def _mb(cls, v):
        import re
        bad = [m for m in v if not re.match(MAIL, m)]
        if bad:
            raise ValueError(f"adresse invalide : {bad[0]}")
        return sorted({m.strip().lower() for m in v})
