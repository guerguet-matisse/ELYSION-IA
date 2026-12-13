"""Sauvegarde PostgreSQL (format personnalisé) avec rotation.   python infrastructure/scripts/backup.py [--keep 14] [--dir backups]
   À planifier (cron / Planificateur de tâches Windows). Sauvegardez AUSSI le fichier .env (clés) — il n'est pas dans la base."""
import argparse
import datetime
import subprocess
import sys
from pathlib import Path

DOCKER_DB = ["docker", "compose", "exec", "-T", "db"]
PG_ARGS = ["-U", "elysion", "-d", "elysion"]
MAGIC = b"PGDMP"


def run_backup(dest: Path, keep: int = 14, exec_prefix=None, pg_args=None, now=None) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    now = now or datetime.datetime.now()
    final = dest / f"elysion-{now:%Y%m%d-%H%M%S}.dump"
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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dir", default="backups")
    ap.add_argument("--keep", type=int, default=14, help="nombre de sauvegardes conservées")
    a = ap.parse_args(argv)
    try:
        f = run_backup(Path(a.dir), a.keep)
    except (RuntimeError, OSError) as e:
        print(f"ÉCHEC : {e}", file=sys.stderr)
        return 1
    print(f"OK {f} ({f.stat().st_size // 1024} Ko)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
