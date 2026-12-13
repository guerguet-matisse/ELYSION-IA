"""Connexion unique OpenID Connect (flux « code » + PKCE), testée pour Microsoft Entra ID.

Garanties : jeton d'identité signé vérifié (clés publiques de l'émetteur), émetteur / audience / expiration / nonce
contrôlés, état anti-CSRF dans un cookie signé à usage unique, un seul annuaire accepté (émetteur fixe).
Seule l'authentification transite par le fournisseur : aucun document ni e-mail n'est transmis."""
import base64
import hashlib
import hmac
import secrets
import threading
import time
from urllib.parse import urlencode
import httpx
import jwt
from app.core.config import Settings

TTL = 3600  # cache des métadonnées et des clés publiques
STATE_TTL = 600  # 10 min pour se connecter chez le fournisseur
STATE_AUD = "elysion-oidc-state"
_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()


class OidcError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code  # transmis à la page de connexion (jamais de détail technique)


def http_client() -> httpx.Client:
    """Dépendance FastAPI (surchargeable en test)."""
    return httpx.Client(timeout=10, follow_redirects=False)


def _get_json(http: httpx.Client, url: str) -> dict:
    try:
        r = http.get(url)
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise OidcError("unavailable", f"{url} : {type(e).__name__}") from e


def _cached(key: str, load) -> dict:
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] > time.monotonic():
            return hit[1]
    val = load()
    with _lock:
        _cache[key] = (time.monotonic() + TTL, val)
    return val


def metadata(s: Settings, http: httpx.Client) -> dict:
    iss = s.oidc_issuer.rstrip("/")

    def load():
        m = _get_json(http, iss + "/.well-known/openid-configuration")
        if m.get("issuer", "").rstrip("/") != iss:  # ex. émetteur « common » multi-annuaires : refusé
            raise OidcError("config", f"émetteur annoncé {m.get('issuer')!r} ≠ configuré {iss!r}")
        for k in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
            v = m.get(k, "")
            if not v.startswith("https://") and not (iss.startswith("http://") and v.startswith("http://")):
                raise OidcError("config", f"{k} invalide")
        return m
    return _cached("meta:" + iss, load)


def _key(s: Settings, http: httpx.Client, meta: dict, kid: str | None):
    for attempt in (0, 1):  # 2e tentative : rotation des clés chez le fournisseur
        if attempt:
            with _lock:
                _cache.pop("jwks:" + meta["jwks_uri"], None)
        keys = _cached("jwks:" + meta["jwks_uri"], lambda: _get_json(http, meta["jwks_uri"])).get("keys", [])
        for k in keys:
            if k.get("kid") == kid and k.get("kty") == "RSA":
                return jwt.PyJWK(k, algorithm="RS256").key
    raise OidcError("token", "clé de signature inconnue")


def pkce() -> tuple[str, str]:
    v = secrets.token_urlsafe(48)
    return v, base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()


def new_state(s: Settings) -> tuple[str, dict]:
    """→ (cookie signé, paramètres). Le cookie lie la réponse du fournisseur au navigateur qui a lancé la connexion."""
    verifier, challenge = pkce()
    p = {"state": secrets.token_urlsafe(24), "nonce": secrets.token_urlsafe(24), "verifier": verifier}
    tok = jwt.encode({**p, "aud": STATE_AUD, "exp": int(time.time()) + STATE_TTL}, s.secret_key.get_secret_value(), "HS256")
    return tok, {**p, "challenge": challenge}


def read_state(s: Settings, cookie: str | None, state: str | None) -> dict:
    if not cookie or not state:
        raise OidcError("state", "état absent")
    try:
        p = jwt.decode(cookie, s.secret_key.get_secret_value(), ["HS256"], audience=STATE_AUD)
    except jwt.PyJWTError as e:
        raise OidcError("state", f"état invalide : {type(e).__name__}") from e
    if not hmac.compare_digest(str(p.get("state", "")), state):
        raise OidcError("state", "état différent")
    return p


def authorize_url(s: Settings, meta: dict, p: dict) -> str:
    q = {"client_id": s.oidc_client_id, "response_type": "code", "redirect_uri": s.oidc_redirect_uri, "scope": s.oidc_scopes,
         "state": p["state"], "nonce": p["nonce"], "code_challenge": p["challenge"], "code_challenge_method": "S256",
         "response_mode": "query", "prompt": "select_account"}
    return meta["authorization_endpoint"] + ("&" if "?" in meta["authorization_endpoint"] else "?") + urlencode(q)


def exchange(s: Settings, http: httpx.Client, meta: dict, code: str, verifier: str) -> str:
    data = {"grant_type": "authorization_code", "code": code, "redirect_uri": s.oidc_redirect_uri,
            "client_id": s.oidc_client_id, "code_verifier": verifier}
    if s.oidc_client_secret.get_secret_value():
        data["client_secret"] = s.oidc_client_secret.get_secret_value()
    try:
        r = http.post(meta["token_endpoint"], data=data, headers={"Accept": "application/json"})
        body = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise OidcError("unavailable", f"échange du code : {type(e).__name__}") from e
    if r.status_code != 200 or "id_token" not in body:
        raise OidcError("token", f"échange refusé : {body.get('error', r.status_code)}")  # pas de description (peut contenir des données)
    return body["id_token"]


def verify(s: Settings, http: httpx.Client, meta: dict, id_token: str, nonce: str) -> dict:
    try:
        head = jwt.get_unverified_header(id_token)
    except jwt.PyJWTError as e:
        raise OidcError("token", "jeton illisible") from e
    if head.get("alg") != "RS256":
        raise OidcError("token", f"algorithme refusé : {head.get('alg')}")
    try:
        c = jwt.decode(id_token, _key(s, http, meta, head.get("kid")), ["RS256"], audience=s.oidc_client_id,
                       issuer=meta["issuer"], leeway=60, options={"require": ["exp", "iat", "iss", "aud", "sub"]})
    except jwt.PyJWTError as e:
        raise OidcError("token", f"jeton refusé : {type(e).__name__}") from e
    if not hmac.compare_digest(str(c.get("nonce", "")), nonce):
        raise OidcError("token", "nonce différent")
    return c


def identity(s: Settings, c: dict) -> tuple[str, str, str]:
    """→ (sujet stable, e-mail, nom). Entra ID : « oid » est l'identifiant immuable de l'utilisateur dans l'annuaire."""
    email = str(c.get("email") or c.get("preferred_username") or c.get("upn") or "").strip().lower()
    if "@" not in email:
        raise OidcError("no_email", "aucune adresse e-mail dans le jeton")
    if s.oidc_allowed_domains and email.rsplit("@", 1)[1] not in {d.lower().lstrip("@") for d in s.oidc_allowed_domains}:
        raise OidcError("domain", f"domaine non autorisé : {email.rsplit('@', 1)[1]}")
    sub = f"oidc:{c['iss'].rstrip('/')}|{c.get('oid') or c['sub']}"
    return sub[:255], email, str(c.get("name") or "")[:200]
