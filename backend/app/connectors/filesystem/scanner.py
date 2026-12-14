import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

SUPPORTED = {".txt", ".csv", ".pdf", ".docx", ".xlsx", ".pptx", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}


class SourceUnavailable(Exception):
    pass


@dataclass
class ScannedFile:
    uid: str  # chemin relatif POSIX, stable
    path: Path | None  # None : fichier distant (lu par `reader`)
    size: int
    modified: datetime
    reader: object = None

    def read(self) -> bytes:
        return self.reader() if self.reader else self.path.read_bytes()


def resolve_root(root: str, allowed: list[str]) -> Path:
    r = Path(root).resolve()
    if not any(r.is_relative_to(Path(a).resolve()) for a in allowed):
        raise ValueError("Dossier hors des racines autorisées")
    return r


def scan(root: Path):
    if not root.is_dir():
        raise SourceUnavailable(f"Dossier introuvable: {root}")
    for dp, dns, fns in os.walk(root, followlinks=False):
        dns[:] = [d for d in dns if not (Path(dp) / d).is_symlink()]
        for fn in sorted(fns):
            p = Path(dp) / fn
            if p.suffix.lower() not in SUPPORTED or p.is_symlink() or fn.startswith("~$"):
                continue
            st = p.stat()
            yield ScannedFile(p.relative_to(root).as_posix(), p, st.st_size,
                              datetime.fromtimestamp(st.st_mtime, timezone.utc))
