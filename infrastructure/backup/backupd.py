"""Service de sauvegarde automatique ELYSION (conteneur « backup »).

Chaque jour à ELYSION_BACKUP_TIME : pg_dump → chiffrement AES-256-GCM en flux → vérification complète → rotation.
L'état (dernière réussite, erreur, espace disque) est écrit dans status.json, lu par la page Administration.
   python3 backupd.py            service (boucle)
   python3 backupd.py --once     une sauvegarde immédiate
   python3 backupd.py --check    contrôle de santé (code 0 si la dernière sauvegarde a moins de 26 h)"""
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bkcrypt import BackupCryptoError, encrypt_stream, load_key, verify_file  # noqa: E402

DIR = Path(os.environ.get("ELYSION_BACKUP_DIR", "/backups"))
STATE = [Path(p) for p in os.environ.get("ELYSION_BACKUP_STATE", "/state/status.json,/backups/status.json").split(",") if p]
KEEP = int(os.environ.get("ELYSION_BACKUP_KEEP", "14"))
AT = os.environ.get("ELYSION_BACKUP_TIME", "02:30")
MAX_AGE_H = 26
PG_DUMP = ["pg_dump", "-Fc", "--no-owner"]  # connexion : PGHOST, PGUSER, PGDATABASE, PGPASSWORD


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def read_status() -> dict:
    for p in STATE:
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
    return {}


def write_status(st: dict) -> None:
    for p in STATE:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(st, indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(p)
        except OSError as e:
            print(f"état non écrit dans {p} : {e}", file=sys.stderr)


def backups(d: Path = DIR) -> list[Path]:
    return sorted(d.glob("elysion-*.dump.enc"))


def run_once(cmd: list[str] | None = None, d: Path = DIR, keep: int = KEEP, key: bytes | None = None, clock=now) -> dict:
    st = read_status()
    start = clock()
    st.update({"last_attempt": start.isoformat(), "keep": keep, "schedule": AT, "encrypted": True})
    part = None
    try:
        key = key or load_key(None)
        if key is None:
            raise BackupCryptoError("ELYSION_BACKUP_KEY absente : sauvegarde refusée (jamais de sauvegarde en clair)")
        d.mkdir(parents=True, exist_ok=True)
        final = d / f"elysion-{start:%Y%m%d-%H%M%S}.dump.enc"
        part = final.with_suffix(".part")
        t0 = time.monotonic()
        with open(part, "wb") as out, tempfile.TemporaryFile() as errf:  # stderr dans un fichier : pas de blocage de tube
            p = subprocess.Popen(cmd or PG_DUMP, stdout=subprocess.PIPE, stderr=errf)
            try:
                encrypt_stream(p.stdout, out, key)
                rc = p.wait()
            except BaseException:
                p.kill(); p.wait()
                raise
            if rc != 0:
                errf.seek(0)
                raise RuntimeError("pg_dump a échoué : " + errf.read().decode(errors="replace").strip()[:400])
        size = verify_file(str(part), key)  # relecture complète : la sauvegarde est restaurable
        part.replace(final)
        part = None
        for old in backups(d)[:-keep] if keep > 0 else []:
            old.unlink()
        st.update({"last_success": clock().isoformat(), "last_file": final.name, "last_size": final.stat().st_size,
                   "last_plain_size": size, "last_seconds": round(time.monotonic() - t0, 1), "last_error": None})
    except (OSError, RuntimeError, BackupCryptoError) as e:
        st["last_error"] = str(e)[:500]
        print(f"ÉCHEC sauvegarde : {e}", file=sys.stderr)
    finally:
        if part is not None:
            part.unlink(missing_ok=True)  # jamais de fichier partiel
    try:
        du = shutil.disk_usage(d)
        st.update({"disk_free": du.free, "disk_total": du.total})
    except OSError:
        pass
    st["count"] = len(backups(d)) if d.exists() else 0
    write_status(st)
    return st


def next_run(t: dt.datetime, at: str = AT) -> dt.datetime:
    """Prochaine occurrence de HH:MM (heure locale du conteneur, variable TZ)."""
    h, m = (int(x) for x in at.split(":"))
    local = t.astimezone()
    cand = local.replace(hour=h, minute=m, second=0, microsecond=0)
    return cand if cand > local else cand + dt.timedelta(days=1)


def healthy(st: dict, t: dt.datetime | None = None) -> bool:
    ok = st.get("last_success")
    return bool(ok) and ((t or now()) - dt.datetime.fromisoformat(ok)).total_seconds() < MAX_AGE_H * 3600


def main(argv: list[str]) -> int:
    if "--check" in argv:
        return 0 if healthy(read_status()) else 1
    if "--once" in argv:
        return 0 if run_once().get("last_error") is None else 1
    print(f"Sauvegardes chiffrées : chaque jour à {AT}, {KEEP} conservées, dans {DIR}", flush=True)
    if not healthy(read_status()):  # démarrage : rattrape une sauvegarde manquée
        run_once()
    while True:
        nxt = next_run(now())
        while (wait := (nxt - now()).total_seconds()) > 0:
            time.sleep(min(wait, 300))
        run_once()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
