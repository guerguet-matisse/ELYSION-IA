"""Sauvegarde PostgreSQL immédiate (format personnalisé), chiffrée si ELYSION_BACKUP_KEY est définie (.env), avec rotation.
   python infrastructure/scripts/backup.py [--keep 14] [--dir backups]
   Les sauvegardes quotidiennes sont faites automatiquement par le service « backup » ; ce script sert avant une mise à jour.
   Sauvegardez AUSSI le fichier .env (clés) hors du serveur — il n'est pas dans la base."""
import argparse
import datetime
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backup"))

DOCKER_DB = ["docker", "compose", "exec", "-T", "db"]
PG_ARGS = ["-U", "elysion", "-d", "elysion"]
MAGIC = b"PGDMP"


def run_backup(dest: Path, keep: int = 14, exec_prefix=None, pg_args=None, now=None, key: bytes | None = None) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    now = now or datetime.datetime.now()
    final = dest / f"elysion-{now:%Y%m%d-%H%M%S}.dump"
    if key:
        return _encrypted(dest, final.with_suffix(".dump.enc"), keep, exec_prefix, pg_args, key)
    tmp = final.with_suffix(".part")
    cmd = (DOCKER_DB if exec_prefix is None else exec_prefix) + ["pg_dump", "-Fc", "--no-owner"] + (PG_ARGS if pg_args is None else pg_args)
    try:
        with open(tmp, "wb") as f:
            r = subprocess.run(cmd, stdout=f, stderr=subprocess.PIPE)
        if r.returncode != 0:
            raise RuntimeError("pg_dump a échoué : " + r.stderr.decode(errors="replace").strip()[:500])
        with open(tmp, "rb") as f:
            if f.read(5) != MAGIC:
                raise RuntimeError("sauvegarde invalide (en-tête PGDMP absent)")
        tmp.replace(final)
    finally:
        tmp.unlink(missing_ok=True)  # jamais de fichier partiel
    for old in sorted(dest.glob("elysion-*.dump"))[:-keep] if keep > 0 else []:
        old.unlink()
    return final


def _encrypted(dest: Path, final: Path, keep: int, exec_prefix, pg_args, key: bytes) -> Path:
    from bkcrypt import encrypt_stream, verify_file
    tmp = final.with_suffix(".part")
    cmd = (DOCKER_DB if exec_prefix is None else exec_prefix) + ["pg_dump", "-Fc", "--no-owner"] + (PG_ARGS if pg_args is None else pg_args)
    try:
        with open(tmp, "wb") as out:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            try:
                encrypt_stream(p.stdout, out, key)
            finally:
                rc = p.wait()
        if rc != 0:
            raise RuntimeError(f"pg_dump a échoué (code {rc})")
        verify_file(str(tmp), key)
        tmp.replace(final)
    finally:
        tmp.unlink(missing_ok=True)
    for old in sorted(dest.glob("elysion-*.dump.enc"))[:-keep] if keep > 0 else []:
        old.unlink()
    return final


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dir", default="backups")
    ap.add_argument("--keep", type=int, default=14, help="nombre de sauvegardes conservées")
    a = ap.parse_args(argv)
    try:
        from bkcrypt import BackupCryptoError, load_key
        f = run_backup(Path(a.dir), a.keep, key=load_key())
    except (RuntimeError, OSError, ImportError) as e:
        print(f"ÉCHEC : {e}", file=sys.stderr)
        return 1
    except BackupCryptoError as e:
        print(f"ÉCHEC : {e}", file=sys.stderr)
        return 1
    print(f"OK {f} ({f.stat().st_size // 1024} Ko)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
