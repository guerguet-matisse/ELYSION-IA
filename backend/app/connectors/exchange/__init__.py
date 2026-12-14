"""Exchange sur site (2013 → Subscription Edition) par EWS, en lecture seule.

Le client expose la même interface que le client Microsoft 365 (Graph) : l'indexeur d'e-mails, ses droits
(mail:<boîte>), ses pièces jointes et ses règles de suppression s'appliquent à l'identique."""
from datetime import datetime, timezone
from urllib.parse import urlparse
from app.connectors.microsoft365.graph import GraphAuthError, GraphError

CLOUD_HOSTS = {"outlook.office365.com", "outlook.office.com", "outlook.live.com"}


def iso(d) -> str | None:
    if d is None:
        return None
    if not isinstance(d, datetime):
        d = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _addr(m) -> dict:
    if m is None:
        return {"emailAddress": {}}
    return {"emailAddress": {"address": getattr(m, "email_address", "") or "", "name": getattr(m, "name", "") or ""}}


def is_cloud(url: str) -> bool:
    return (urlparse(url).hostname or "").lower() in CLOUD_HOSTS


class EwsClient:
    """`account_factory(mailbox)` : remplaçable en test ; par défaut exchangelib (NTLM ou basique, sans découverte auto)."""

    def __init__(self, url: str, username: str, password: str, auth: str = "NTLM", access: str = "delegate",
                 account_factory=None):
        self.url, self.username, self.password, self.auth, self.access = url, username, password, auth, access
        self._factory = account_factory or self._exchangelib
        self._accounts: dict = {}
        self._items: dict = {}  # (boîte, id) → message chargé (pièces jointes)

    def _exchangelib(self, mailbox: str):
        from exchangelib import DELEGATE, IMPERSONATION, NTLM, BASIC, Account, Configuration, Credentials
        cfg = Configuration(service_endpoint=self.url, credentials=Credentials(self.username, self.password),
                            auth_type=NTLM if self.auth.upper() == "NTLM" else BASIC, max_connections=4)
        return Account(primary_smtp_address=mailbox, config=cfg, autodiscover=False,
                       access_type=IMPERSONATION if self.access == "impersonation" else DELEGATE)

    def _wrap(self, e: Exception, mailbox: str = ""):
        name = type(e).__name__
        if name in ("UnauthorizedError",) or "401" in str(e):
            return GraphAuthError("Identifiants Exchange refusés (compte, mot de passe ou méthode d'authentification)", 401)
        if name in ("ErrorNonExistentMailbox", "ErrorMailboxNotFound"):
            return GraphError(f"Boîte introuvable : {mailbox}", 404)
        if name in ("ErrorAccessDenied", "ErrorImpersonateUserDenied", "ErrorItemNotFound"):
            return GraphError("Accès refusé à la boîte (délégation ou emprunt d'identité non accordé)", 403)
        return GraphError(f"Exchange injoignable ou en erreur ({name})", 503)

    def _account(self, mailbox: str):
        if mailbox not in self._accounts:
            try:
                self._accounts[mailbox] = self._factory(mailbox)
            except Exception as e:  # noqa: BLE001
                raise self._wrap(e, mailbox) from e
        return self._accounts[mailbox]

    def token(self) -> str:  # compatibilité avec le client Graph : vérification faite à la 1re boîte
        return "ews"

    def list_messages(self, mailbox: str, since: datetime, limit: int):
        acc = self._account(mailbox)
        n = 0
        try:
            for folder in (acc.inbox, acc.sent):
                qs = folder.filter(datetime_received__gte=since).order_by("-datetime_received")
                for it in qs.only("id", "changekey", "datetime_received", "last_modified_time", "is_draft"):
                    if n >= limit:
                        return
                    n += 1
                    yield {"id": it.id, "receivedDateTime": iso(it.datetime_received),
                           "lastModifiedDateTime": iso(it.last_modified_time or it.datetime_received), "isDraft": bool(it.is_draft),
                           "_ck": it.changekey}
        except (GraphError, GeneratorExit):
            raise
        except Exception as e:  # noqa: BLE001
            raise self._wrap(e, mailbox) from e

    def _item(self, mailbox: str, mid: str):
        key = (mailbox, mid)
        if key not in self._items:
            acc = self._account(mailbox)
            try:
                got = list(acc.fetch(ids=[(mid, None)]))
            except Exception as e:  # noqa: BLE001
                raise self._wrap(e, mailbox) from e
            if not got or isinstance(got[0], Exception):
                raise GraphError("Message introuvable", 404)
            if len(self._items) > 50:
                self._items.clear()
            self._items[key] = got[0]
        return self._items[key]

    def get_message(self, mailbox: str, mid: str) -> dict:
        it = self._item(mailbox, mid)
        text = getattr(it, "text_body", None)
        body = {"contentType": "text", "content": str(text)} if text else {"contentType": "html", "content": str(it.body or "")}
        conv = getattr(it, "conversation_id", None)
        return {"id": mid, "subject": it.subject or "", "from": _addr(getattr(it, "sender", None) or getattr(it, "author", None)),
                "toRecipients": [_addr(r) for r in (it.to_recipients or [])], "ccRecipients": [_addr(r) for r in (it.cc_recipients or [])],
                "receivedDateTime": iso(it.datetime_received), "lastModifiedDateTime": iso(it.last_modified_time or it.datetime_received),
                "conversationId": getattr(conv, "id", None), "hasAttachments": bool(it.attachments), "isDraft": bool(it.is_draft),
                "body": body}

    def list_attachments(self, mailbox: str, mid: str) -> list[dict]:
        out = []
        for a in self._item(mailbox, mid).attachments or []:
            file_att = type(a).__name__ == "FileAttachment"
            out.append({"@odata.type": "#microsoft.graph.fileAttachment" if file_att else "#microsoft.graph.itemAttachment",
                        "id": a.attachment_id.id, "name": a.name, "contentType": a.content_type or "",
                        "size": a.size or 0, "isInline": bool(getattr(a, "is_inline", False))})
        return out

    def get_attachment_bytes(self, mailbox: str, mid: str, aid: str) -> bytes:
        for a in self._item(mailbox, mid).attachments or []:
            if a.attachment_id.id == aid:
                try:
                    return a.content
                except Exception as e:  # noqa: BLE001
                    raise self._wrap(e, mailbox) from e
        raise GraphError("Pièce jointe introuvable", 404)

    def probe(self, mailbox: str) -> dict:
        acc = self._account(mailbox)
        try:
            return {"inbox_total": acc.inbox.total_count}
        except Exception as e:  # noqa: BLE001
            raise self._wrap(e, mailbox) from e
