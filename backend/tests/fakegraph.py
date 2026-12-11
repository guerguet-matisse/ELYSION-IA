"""Faux Microsoft Graph (transport httpx simulé) : mêmes URL, pagination, throttling et erreurs que l'API réelle."""
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs
import httpx

BASE, LOGIN = "https://graph.test/v1.0", "https://login.test"
Z = "%Y-%m-%dT%H:%M:%SZ"


def ago(days=0, hours=0):
    return (datetime.now(timezone.utc) - timedelta(days=days, hours=hours)).strftime(Z)


def person(addr, name=""):
    return {"emailAddress": {"address": addr, "name": name}}


class FakeGraph:
    def __init__(self, secret="client-secret-ok", page=2):
        self.secret, self.page = secret, page
        self.boxes: dict[str, list[dict]] = {}
        self.atts: dict[str, list[dict]] = {}
        self.calls: list[tuple[str, str]] = []
        self.fail: dict[str, int] = {}
        self.throttle = 0
        self.expire_once = False
        self.token_calls = 0
        self.sleeps: list[float] = []
        self.evil_next = False
        self.down = False

    def transport(self):
        return httpx.MockTransport(self.handle)

    def add(self, mb, id, subject, sender, to, received, body, lm=None, conv="c1", draft=False, html=False, has_att=False, cc=()):
        self.boxes.setdefault(mb, []).append({
            "id": id, "subject": subject, "from": person(*sender), "toRecipients": [person(*t) for t in to],
            "ccRecipients": [person(*c) for c in cc], "receivedDateTime": received, "lastModifiedDateTime": lm or received,
            "conversationId": conv, "hasAttachments": has_att, "isDraft": draft,
            "body": {"contentType": "html" if html else "text", "content": body}})

    def attach(self, mid, id, name, data: bytes, size=None, ctype="text/plain", inline=False):
        self.atts.setdefault(mid, []).append({"id": id, "name": name, "contentType": ctype, "size": size if size is not None else len(data),
                                              "isInline": inline, "@odata.type": "#microsoft.graph.fileAttachment", "_bytes": data})

    def remove(self, mb, id):
        self.boxes[mb] = [m for m in self.boxes[mb] if m["id"] != id]

    def get_calls(self, pattern):
        return [u for m, u in self.calls if m == "GET" and re.search(pattern, u)]

    def handle(self, req: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("réseau coupé")
        self.calls.append((req.method, str(req.url)))
        path = req.url.path
        if path.endswith("/oauth2/v2.0/token"):
            form = parse_qs(req.content.decode())
            if form.get("client_secret", [""])[0] != self.secret:
                return httpx.Response(401, json={"error": "invalid_client"})
            self.token_calls += 1
            return httpx.Response(200, json={"access_token": f"tok{self.token_calls}", "expires_in": 3600})
        if req.method != "GET":
            return httpx.Response(405)
        if not req.headers.get("authorization", "").startswith("Bearer tok"):
            return httpx.Response(401)
        if self.expire_once:
            self.expire_once = False
            return httpx.Response(401, json={"error": {"code": "InvalidAuthenticationToken"}})
        if self.throttle > 0:
            self.throttle -= 1
            return httpx.Response(429, headers={"Retry-After": "1"}, json={})
        m = re.match(r"^/v1\.0/users/([^/]+)/messages(?:/([^/]+)(?:/attachments(?:/([^/]+)/\$value|/?))?)?$", path)
        if not m:
            return httpx.Response(404, json={"error": {"code": "NotFound"}})
        mb, mid, aid = m.group(1), m.group(2), m.group(3)
        if mb in self.fail:
            return httpx.Response(self.fail[mb], json={"error": {"code": "ErrorAccessDenied"}})
        if mb not in self.boxes:
            return httpx.Response(404, json={"error": {"code": "ErrorInvalidUser"}})
        q = req.url.params
        if mid is None:
            since = re.search(r"ge (\S+)", q.get("$filter", ""))
            rows = [x for x in self.boxes[mb] if not since or x["receivedDateTime"] >= since.group(1)]
            rows.sort(key=lambda x: x["receivedDateTime"], reverse=True)
            off = int(q.get("$skiptoken", 0))
            chunk = rows[off:off + self.page]
            out = {"value": [{k: x[k] for k in ("id", "receivedDateTime", "lastModifiedDateTime", "isDraft")} for x in chunk]}
            if off + self.page < len(rows):
                host = "https://evil.test/v1.0" if self.evil_next else BASE
                out["@odata.nextLink"] = f"{host}/users/{mb}/messages?$skiptoken={off + self.page}&$filter={q.get('$filter', '')}"
            return httpx.Response(200, json=out)
        msg = next((x for x in self.boxes[mb] if x["id"] == mid), None)
        if msg is None:
            return httpx.Response(404, json={"error": {"code": "ErrorItemNotFound"}})
        if req.url.path.endswith("/attachments") or "/attachments" in path and not aid:
            return httpx.Response(200, json={"value": [{k: v for k, v in a.items() if k != "_bytes"} for a in self.atts.get(mid, [])]})
        if aid:
            a = next((x for x in self.atts.get(mid, []) if x["id"] == aid), None)
            return httpx.Response(200, content=a["_bytes"]) if a else httpx.Response(404)
        return httpx.Response(200, json=msg)
