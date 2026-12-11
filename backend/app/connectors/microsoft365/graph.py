"""Client Microsoft Graph en LECTURE SEULE (permission applicative Mail.Read). Seuls des GET sont émis (+ le jeton OAuth)."""
import time
from datetime import datetime, timezone
from typing import Callable, Iterator
from urllib.parse import quote
import httpx
from fastapi import Depends
from app.core.config import Settings, get_settings

MSG_FIELDS = "id,subject,from,toRecipients,ccRecipients,receivedDateTime,lastModifiedDateTime,conversationId,hasAttachments,isDraft,body"


class GraphError(Exception):
    def __init__(self, msg: str, status: int | None = None):
        super().__init__(msg)
        self.status = status


class GraphAuthError(GraphError):
    pass


class GraphClient:
    def __init__(self, azure_tenant: str, client_id: str, client_secret: str, base_url: str, login_url: str,
                 transport: httpx.BaseTransport | None = None, sleep: Callable[[float], None] = time.sleep,
                 timeout: float = 30.0):
        self._tenant, self._cid, self._secret = azure_tenant, client_id, client_secret
        self._base, self._login = base_url.rstrip("/"), login_url.rstrip("/")
        self._c = httpx.Client(timeout=timeout, transport=transport)
        self._sleep, self._tok, self._exp = sleep, None, 0.0

    def token(self, force: bool = False) -> str:
        if self._tok and not force and time.monotonic() < self._exp - 60:
            return self._tok
        try:
            r = self._c.post(f"{self._login}/{quote(self._tenant, safe='')}/oauth2/v2.0/token", data={
                "grant_type": "client_credentials", "client_id": self._cid, "client_secret": self._secret,
                "scope": "https://graph.microsoft.com/.default"})
        except httpx.HTTPError as e:
            raise GraphError(f"Azure injoignable: {type(e).__name__}") from e
        if r.status_code in (400, 401):
            raise GraphAuthError("Identifiants Azure refusés (tenant, client ou secret invalide / expiré)", r.status_code)
        if r.status_code != 200:
            raise GraphError(f"Authentification Azure impossible (HTTP {r.status_code})", r.status_code)
        d = r.json()
        self._tok, self._exp = d["access_token"], time.monotonic() + int(d.get("expires_in", 3600))
        return self._tok

    def _get(self, url: str, params: dict | None = None, headers: dict | None = None) -> httpx.Response:
        if not url.startswith(self._base + "/"):  # jamais d'URL externe (nextLink forgé) : le jeton ne doit pas fuiter
            raise GraphError("URL Graph inattendue")
        refreshed = False
        for attempt in range(4):
            try:
                r = self._c.get(url, params=params, headers={"Authorization": f"Bearer {self.token()}", **(headers or {})})
            except httpx.HTTPError as e:
                raise GraphError(f"Graph injoignable: {type(e).__name__}") from e
            if r.status_code == 401 and not refreshed:
                refreshed = True; self.token(force=True); continue
            if r.status_code in (429, 503, 504) and attempt < 3:
                try:
                    wait = min(float(r.headers.get("Retry-After", 2)), 30.0)
                except ValueError:
                    wait = 2.0
                self._sleep(wait); continue
            if r.status_code == 401:
                raise GraphAuthError("Graph a refusé le jeton", 401)
            if r.status_code == 403:
                raise GraphError("Accès refusé à la boîte (consentement administrateur ou stratégie d'accès manquants)", 403)
            if r.status_code == 404:
                raise GraphError("Boîte ou message introuvable", 404)
            if r.status_code >= 400:
                code = ""
                try:
                    code = r.json().get("error", {}).get("code", "")
                except ValueError:
                    pass
                raise GraphError(f"Erreur Graph HTTP {r.status_code} {code}".strip(), r.status_code)
            return r
        raise GraphError("Graph surchargé (trop de nouvelles tentatives)", 429)

    def _user(self, mailbox: str) -> str:
        return f"{self._base}/users/{quote(mailbox, safe='@')}"

    def list_messages(self, mailbox: str, since: datetime, limit: int) -> Iterator[dict]:
        """Messages reçus depuis `since` (légers : id + dates). S'arrête après `limit`."""
        url: str | None = f"{self._user(mailbox)}/messages"
        params: dict | None = {"$select": "id,receivedDateTime,lastModifiedDateTime,isDraft", "$top": "50",
                               "$filter": f"receivedDateTime ge {since.astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ}",
                               "$orderby": "receivedDateTime desc"}
        n = 0
        while url:
            data = self._get(url, params).json()
            for m in data.get("value", []):
                if n >= limit:
                    return
                n += 1
                yield m
            url, params = data.get("@odata.nextLink"), None

    def get_message(self, mailbox: str, mid: str) -> dict:
        return self._get(f"{self._user(mailbox)}/messages/{quote(mid, safe='')}", {"$select": MSG_FIELDS},
                         {"Prefer": 'outlook.body-content-type="text"'}).json()

    def list_attachments(self, mailbox: str, mid: str) -> list[dict]:
        r = self._get(f"{self._user(mailbox)}/messages/{quote(mid, safe='')}/attachments",
                      {"$select": "id,name,contentType,size,isInline"})
        return r.json().get("value", [])

    def get_attachment_bytes(self, mailbox: str, mid: str, aid: str) -> bytes:
        return self._get(f"{self._user(mailbox)}/messages/{quote(mid, safe='')}/attachments/{quote(aid, safe='')}/$value").content


def get_graph_factory(s: Settings = Depends(get_settings)):
    """Dépendance FastAPI (surchargeable en test) : (source, secret) → GraphClient."""
    def make(src, secret: str) -> GraphClient:
        return GraphClient(src.config["azure_tenant_id"], src.config["client_id"], secret, s.graph_base_url, s.graph_login_url)
    return make
