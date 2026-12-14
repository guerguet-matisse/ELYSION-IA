"""Partages réseau Windows / NAS (SMB 2 et 3) lus directement, sans montage : lecture seule.
Fichiers cachés, système, liens et points de réparation jamais suivis ; mêmes formats que les dossiers locaux."""
import re
from dataclasses import dataclass
from datetime import timezone
from pathlib import PurePosixPath
from app.connectors.filesystem.scanner import SUPPORTED, ScannedFile, SourceUnavailable

HIDDEN, SYSTEM, REPARSE, DIRECTORY = 0x2, 0x4, 0x400, 0x10
PART = re.compile(r"^[^\\/:*?\"<>|\x00-\x1f]{1,255}$")
MAX_DEPTH = 40


@dataclass
class SmbTarget:
    server: str
    share: str
    path: str = ""
    username: str = ""
    domain: str = ""
    port: int = 445
    encrypt: bool = True

    @classmethod
    def from_config(cls, c: dict) -> "SmbTarget":
        return cls(c["server"], c["share"], c.get("path", ""), c.get("username", ""), c.get("domain", ""),
                   int(c.get("port") or 445), bool(c.get("encrypt", True)))

    def parts(self) -> list[str]:
        ps = [p for p in re.split(r"[\\/]+", self.path or "") if p]
        if any(p in (".", "..") or not PART.match(p) for p in ps) or not PART.match(self.share):
            raise ValueError("Chemin de partage invalide")
        return ps

    def unc(self, *rel: str) -> str:
        return "\\\\" + "\\".join([self.server, self.share, *self.parts(), *rel])


def _client():
    """Import tardif de smbprotocol. Un script « smbclient.py » (outils impacket) peut masquer le paquet : on l'écarte."""
    import importlib
    import os
    import sys
    m = sys.modules.get("smbclient")
    if m is None or not hasattr(m, "register_session"):
        sys.modules.pop("smbclient", None)
        saved = sys.path[:]
        sys.path[:] = [d for d in saved if not os.path.isfile(os.path.join(d or ".", "smbclient.py"))]
        try:
            m = importlib.import_module("smbclient")
        finally:
            sys.path[:] = saved
    return m


def clean(e: Exception) -> str:
    msg = str(e).split("\n")[0]
    return f"Partage injoignable ou refusé : {msg[:250]}"


class SmbScan:
    """Itérable des fichiers du partage. `incomplete` : un sous-dossier n'a pas pu être lu (droits, coupure) —
    l'indexeur ne supprime alors aucun document, pour ne jamais effacer ce qui n'a simplement pas été vu."""

    def __init__(self, t: SmbTarget, password: str, client=None, max_files: int = 200_000):
        self.t, self.password, self.client, self.max_files = t, password, client, max_files
        self.incomplete = False

    def __iter__(self):
        return smb_files(self.t, self.password, self.client, self.max_files, self)


def smb_files(t: SmbTarget, password: str, client=None, max_files: int = 200_000, scan: "SmbScan | None" = None):
    """Parcourt le partage ; chaque fichier se lit à la demande (pas de copie locale durable)."""
    sc = client or _client()
    cache: dict = {}
    user = f"{t.domain}\\{t.username}" if t.domain else t.username
    kw = {"port": t.port, "connection_cache": cache}
    try:
        sc.register_session(t.server, username=user or None, password=password or None, port=t.port, encrypt=t.encrypt,
                            connection_timeout=15, connection_cache=cache)
        root = t.unc()
        sc.listdir(root, **kw)  # échoue tout de suite si le partage est inaccessible
    except Exception as e:  # noqa: BLE001 — identifiants, réseau, partage absent
        try:
            sc.reset_connection_cache(connection_cache=cache)
        except Exception:  # noqa: BLE001
            pass
        raise SourceUnavailable(clean(e)) from e
    try:
        n = 0
        stack = [(root, PurePosixPath(""), 0)]
        while stack:
            path, rel, depth = stack.pop()
            try:
                entries = sorted(sc.scandir(path, **kw), key=lambda x: x.name)
            except Exception as e:  # noqa: BLE001 — sous-dossier sans droit : ignoré, le reste continue
                if depth == 0:
                    raise SourceUnavailable(clean(e)) from e
                if scan is not None:
                    scan.incomplete = True
                continue
            for e in entries:
                a = e.smb_info.file_attributes
                if e.name.startswith((".", "~$")) or a & (HIDDEN | SYSTEM | REPARSE):
                    continue
                full, r = f"{path}\\{e.name}", rel / e.name
                if a & DIRECTORY:
                    if depth < MAX_DEPTH:
                        stack.append((full, r, depth + 1))
                    continue
                if PurePosixPath(e.name).suffix.lower() not in SUPPORTED:
                    continue
                n += 1
                if n > max_files:
                    if scan is not None:
                        scan.incomplete = True
                    return
                mod = e.smb_info.last_write_time
                yield ScannedFile(r.as_posix(), None, int(e.smb_info.end_of_file),
                                  mod if mod.tzinfo else mod.replace(tzinfo=timezone.utc),
                                  reader=lambda f=full: _read(sc, f, kw))
    finally:
        try:
            sc.reset_connection_cache(connection_cache=cache)
        except Exception:  # noqa: BLE001
            pass


def _read(sc, path: str, kw: dict) -> bytes:
    try:
        with sc.open_file(path, mode="rb", share_access="rw", **kw) as f:
            return f.read()
    except Exception as e:  # noqa: BLE001 — fichier verrouillé ou supprimé entre-temps
        raise OSError(f"Lecture impossible : {str(e).splitlines()[0][:150]}") from e


def probe(t: SmbTarget, password: str, client=None) -> dict:
    """Test de connexion : nombre d'éléments à la racine (aucun contenu lu)."""
    sc = client or _client()
    cache: dict = {}
    user = f"{t.domain}\\{t.username}" if t.domain else t.username
    try:
        sc.register_session(t.server, username=user or None, password=password or None, port=t.port, encrypt=t.encrypt,
                            connection_timeout=15, connection_cache=cache)
        names = sc.listdir(t.unc(), port=t.port, connection_cache=cache)
        return {"entries": len(names)}
    except ValueError as e:
        raise SourceUnavailable(str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise SourceUnavailable(clean(e)) from e
    finally:
        try:
            sc.reset_connection_cache(connection_cache=cache)
        except Exception:  # noqa: BLE001
            pass
