"""Chiffrement des sauvegardes en flux (AES-256-GCM par blocs de 1 Mio), sans charger la base en mémoire.

Format : en-tête « ELYBK1\\n » + empreinte de clé (8 o) + préfixe de nonce (7 o), puis blocs [longueur 4 o][chiffré].
Nonce d'un bloc = préfixe + numéro (4 o) + indicateur « dernier bloc » (1 o) : un bloc retiré, déplacé, modifié ou une
sauvegarde tronquée sont détectés au déchiffrement. Compatible Python 3.11+ (conteneur Debian) et 3.12 (poste)."""
import base64
import hashlib
import os
import struct
from typing import BinaryIO, Iterator
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"ELYBK1\n"
CHUNK = 1024 * 1024
HEADER = len(MAGIC) + 8 + 7


class BackupCryptoError(Exception):
    pass


def new_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


def parse_key(k: str) -> bytes:
    try:
        raw = base64.urlsafe_b64decode(k.strip().encode())
    except (ValueError, TypeError) as e:
        raise BackupCryptoError("ELYSION_BACKUP_KEY invalide (base64 attendu)") from e
    if len(raw) != 32:
        raise BackupCryptoError("ELYSION_BACKUP_KEY invalide (32 octets attendus)")
    return raw


def fingerprint(key: bytes) -> bytes:
    return hashlib.sha256(b"elysion-backup" + key).digest()[:8]


def _nonce(prefix: bytes, i: int, last: bool) -> bytes:
    if i >= 2 ** 32:
        raise BackupCryptoError("sauvegarde trop volumineuse")
    return prefix + struct.pack(">I", i) + (b"\x01" if last else b"\x00")


def encrypt_stream(src: BinaryIO, dst: BinaryIO, key: bytes, chunk: int = CHUNK) -> int:
    """Chiffre src → dst. Renvoie le nombre d'octets en clair."""
    aes, prefix = AESGCM(key), os.urandom(7)
    head = MAGIC + fingerprint(key) + prefix
    dst.write(head)
    total, i, buf = 0, 0, src.read(chunk)
    while True:
        nxt = src.read(chunk) if buf else b""
        last = not nxt
        ct = aes.encrypt(_nonce(prefix, i, last), buf, head)
        dst.write(struct.pack(">I", len(ct)) + ct)
        total += len(buf); i += 1
        if last:
            return total
        buf = nxt


def _record(src: BinaryIO, chunk: int) -> bytes | None:
    n = src.read(4)
    if not n:
        return None
    if len(n) < 4:
        raise BackupCryptoError("sauvegarde tronquée")
    (size,) = struct.unpack(">I", n)
    if size > chunk + 16:
        raise BackupCryptoError("sauvegarde corrompue (bloc invalide)")
    ct = src.read(size)
    if len(ct) != size:
        raise BackupCryptoError("sauvegarde tronquée")
    return ct


def decrypt_iter(src: BinaryIO, key: bytes, chunk: int = CHUNK) -> Iterator[bytes]:
    head = src.read(HEADER)
    if len(head) < HEADER or not head.startswith(MAGIC):
        raise BackupCryptoError("ce fichier n'est pas une sauvegarde ELYSION chiffrée")
    if head[len(MAGIC):len(MAGIC) + 8] != fingerprint(key):
        raise BackupCryptoError("mauvaise clé : cette sauvegarde a été chiffrée avec une autre ELYSION_BACKUP_KEY")
    aes, prefix, i = AESGCM(key), head[-7:], 0
    cur = _record(src, chunk)
    if cur is None:
        raise BackupCryptoError("sauvegarde vide ou tronquée")
    while cur is not None:
        nxt = _record(src, chunk)  # lecture anticipée : on sait si ce bloc doit être le dernier
        try:
            yield aes.decrypt(_nonce(prefix, i, nxt is None), cur, head)
        except Exception as e:  # InvalidTag
            raise BackupCryptoError("sauvegarde altérée, tronquée ou incomplète (contrôle d'intégrité échoué)") from e
        cur, i = nxt, i + 1


def decrypt_stream(src: BinaryIO, dst: BinaryIO, key: bytes) -> int:
    n = 0
    for part in decrypt_iter(src, key):
        dst.write(part); n += len(part)
    return n


def verify_file(path: str, key: bytes, magic: bytes = b"PGDMP") -> int:
    """Déchiffre entièrement (sans rien écrire) : intégrité + contenu pg_dump. Renvoie la taille en clair."""
    n, first = 0, True
    with open(path, "rb") as f:
        for part in decrypt_iter(f, key):
            if first and magic and not part.startswith(magic):
                raise BackupCryptoError("contenu inattendu (pas une sauvegarde pg_dump)")
            first = False
            n += len(part)
    return n


def load_key(env_file: str | None = ".env") -> bytes | None:
    """Clé depuis l'environnement, sinon depuis le fichier .env (scripts lancés sur le poste)."""
    k = os.environ.get("ELYSION_BACKUP_KEY", "")
    if not k and env_file and os.path.exists(env_file):
        with open(env_file, encoding="utf-8-sig") as f:
            for line in f:
                if line.strip().startswith("ELYSION_BACKUP_KEY="):
                    k = line.split("=", 1)[1].strip().strip('"').strip("'")
    return parse_key(k) if k else None
