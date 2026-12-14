"""Double authentification TOTP (RFC 6238) — applications Microsoft/Google Authenticator, FreeOTP…

Tout est calculé localement : aucun service externe. Le secret est chiffré au repos (coffre Fernet si configuré,
sinon clé dérivée de ELYSION_SECRET_KEY). Codes de secours : usage unique, stockés sous forme d'empreinte HMAC."""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
import jwt
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from app.core.config import Settings

STEP, DIGITS, WINDOW = 30, 6, 1  # ±1 pas (30 s) : tolère un léger décalage d'horloge du téléphone
RECOVERY_N = 8
TOKEN_MIN = 5  # durée de validité du jeton intermédiaire (après mot de passe, avant code)


class MfaError(Exception):
    pass


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _b32(secret: str) -> bytes:
    return base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)


def code_at(secret: str, step: int) -> str:
    d = hmac.new(_b32(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    o = d[-1] & 0x0F
    n = (struct.unpack(">I", d[o:o + 4])[0] & 0x7FFFFFFF) % 10 ** DIGITS
    return str(n).zfill(DIGITS)


def verify(secret: str, code: str, last_step: int | None, at: float | None = None) -> int | None:
    """Renvoie le pas accepté (à mémoriser contre le rejeu) ou None."""
    code = "".join(c for c in (code or "") if c.isdigit())
    if len(code) != DIGITS:
        return None
    cur = int((time.time() if at is None else at) // STEP)
    for st in range(cur - WINDOW, cur + WINDOW + 1):
        if hmac.compare_digest(code_at(secret, st), code):
            return st if last_step is None or st > last_step else None  # même code rejoué : refusé
    return None


def otpauth_uri(secret: str, account: str, issuer: str) -> str:
    return (f"otpauth://totp/{quote(issuer)}:{quote(account)}?secret={secret}&issuer={quote(issuer)}"
            f"&algorithm=SHA1&digits={DIGITS}&period={STEP}")


def qr_svg(uri: str) -> str:
    import segno
    return segno.make(uri, error="m").svg_inline(scale=5, dark="#111827", light="#ffffff")


# ---- chiffrement du secret ----
def _derived(s: Settings) -> Fernet:
    k = hashlib.sha256(b"elysion-mfa:" + s.secret_key.get_secret_value().encode()).digest()
    return Fernet(base64.urlsafe_b64encode(k))


def seal(secret: str, s: Settings) -> str:
    keys = [k.strip() for k in s.vault_keys.split(",") if k.strip()]
    if keys:
        return "v:" + MultiFernet([Fernet(k) for k in keys]).encrypt(secret.encode()).decode()
    return "k:" + _derived(s).encrypt(secret.encode()).decode()


def unseal(blob: str, s: Settings) -> str:
    try:
        kind, tok = blob.split(":", 1)
        if kind == "v":
            keys = [k.strip() for k in s.vault_keys.split(",") if k.strip()]
            return MultiFernet([Fernet(k) for k in keys]).decrypt(tok.encode()).decode()
        return _derived(s).decrypt(tok.encode()).decode()
    except (ValueError, InvalidToken) as e:
        raise MfaError("Secret de double authentification illisible : réinitialisation par un administrateur nécessaire") from e


# ---- codes de secours ----
def _rh(code: str, s: Settings) -> str:
    norm = code.replace("-", "").replace(" ", "").upper()
    return hmac.new(s.secret_key.get_secret_value().encode(), b"rc:" + norm.encode(), hashlib.sha256).hexdigest()


def new_recovery(s: Settings) -> tuple[list[str], list[str]]:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    codes = []
    for _ in range(RECOVERY_N):
        raw = "".join(secrets.choice(alphabet) for _ in range(10))
        codes.append(f"{raw[:5]}-{raw[5:]}")
    return codes, [_rh(c, s) for c in codes]


def use_recovery(code: str, hashes: list[str], s: Settings) -> list[str] | None:
    """Renvoie la liste restante si le code est valide (il est alors consommé), sinon None."""
    h = _rh(code, s)
    for x in hashes:
        if hmac.compare_digest(x, h):
            return [y for y in hashes if y != x]
    return None


# ---- jeton intermédiaire (mot de passe vérifié, code pas encore saisi) ----
def challenge_token(uid: str, tid: str, purpose: str, pw_hash: str | None, s: Settings) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=TOKEN_MIN)
    return jwt.encode({"sub": uid, "tid": tid, "pur": purpose, "pv": pw_version(pw_hash), "exp": exp}, s.secret_key.get_secret_value(), "HS256")


def read_challenge(token: str, purposes: tuple[str, ...], s: Settings) -> dict:
    try:
        p = jwt.decode(token, s.secret_key.get_secret_value(), algorithms=["HS256"])
    except jwt.PyJWTError as e:
        raise MfaError("Étape expirée : reconnectez-vous") from e
    if p.get("pur") not in purposes:
        raise MfaError("Étape expirée : reconnectez-vous")
    return p


def pw_version(pw_hash: str | None) -> str:
    """Empreinte courte du mot de passe : le jeton intermédiaire est invalidé si le mot de passe change."""
    return hashlib.sha256((pw_hash or "").encode()).hexdigest()[:16]
