"""Restaure une sauvegarde (REMPLACE les données actuelles).   python infrastructure/scripts/restore.py backups/elysion-….dump --yes"""
import argparse
import subprocess
import sys
from pathlib import Path

DOCKER_DB = ["docker", "compose", "exec", "-T", "db"]
PG_ARGS = ["-U", "elysion", "-d", "elysion"]


def run_restore(dump: Path, exec_prefix=None, pg_args=None, stop=None, start=None) -> None:
    with open(dump, "rb") as f:
        if f.read(5) != b"PGDMP":
            raise RuntimeError(f"{dump} n'est pas une sauvegarde pg_dump valide")
    stop = [["docker", "compose", "stop", "web", "backend"]] if stop is None else stop
    start = [["docker", "compose", "start", "backend", "web"]] if start is None else start
    for c in stop:
        subprocess.run(c, check=True)  # plus aucune écriture pendant la restauration
    cmd = (DOCKER_DB if exec_prefix is None else exec_prefix) + ["pg_restore", "--clean", "--if-exists", "--no-owner"] + (PG_ARGS if pg_args is None else pg_args)
    with open(dump, "rb") as f:
        r = subprocess.run(cmd, stdin=f, stderr=subprocess.PIPE)
    for c in start:
        subprocess.run(c, check=True)
    if r.returncode != 0:
        raise RuntimeError("pg_restore a signalé des erreurs : " + r.stderr.decode(errors="replace").strip()[:800])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dump")
    ap.add_argument("--yes", action="store_true", help="confirme le remplacement des données")
    a = ap.parse_args(argv)
    if not a.yes:
        print("Cette opération REMPLACE les données actuelles. Relancez avec --yes pour confirmer.", file=sys.stderr)
        return 1
    try:
        run_restore(Path(a.dump))
    except (RuntimeError, OSError, subprocess.CalledProcessError) as e:
        print(f"ÉCHEC : {e}", file=sys.stderr)
        return 1
    print("Restauration terminée. Vérifiez : docker compose exec backend python -m app.deploy_check")
    return 0


if __name__ == "__main__":
    sys.exit(main())
