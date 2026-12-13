"""Restaure une sauvegarde (REMPLACE les données actuelles).   python infrastructure/scripts/restore.py backups/elysion-….dump.enc --yes
   Sauvegarde chiffrée (.enc) : clé lue dans ELYSION_BACKUP_KEY (environnement ou fichier .env). Elle est vérifiée AVANT tout arrêt."""
import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backup"))

DOCKER_DB = ["docker", "compose", "exec", "-T", "db"]
PG_ARGS = ["-U", "elysion", "-d", "elysion"]


def run_restore(dump: Path, exec_prefix=None, pg_args=None, stop=None, start=None, key: bytes | None = None) -> None:
    enc = dump.name.endswith(".enc")
    if enc:
        from bkcrypt import BackupCryptoError, verify_file
        if key is None:
            raise RuntimeError("sauvegarde chiffrée : ELYSION_BACKUP_KEY introuvable (environnement ou .env)")
        try:
            verify_file(str(dump), key)  # clé et intégrité contrôlées avant de toucher aux données
        except BackupCryptoError as e:
            raise RuntimeError(str(e)) from e
    else:
        with open(dump, "rb") as f:
            if f.read(5) != b"PGDMP":
                raise RuntimeError(f"{dump} n'est pas une sauvegarde pg_dump valide")
    stop = [["docker", "compose", "stop", "web", "backend"]] if stop is None else stop
    start = [["docker", "compose", "start", "backend", "web"]] if start is None else start
    for c in stop:
        subprocess.run(c, check=True)  # plus aucune écriture pendant la restauration
    cmd = (DOCKER_DB if exec_prefix is None else exec_prefix) + ["pg_restore", "--clean", "--if-exists", "--no-owner"] + (PG_ARGS if pg_args is None else pg_args)
    if enc:
        from bkcrypt import decrypt_stream
        with open(dump, "rb") as f:
            p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                decrypt_stream(f, p.stdin, key)
            finally:
                p.stdin.close()
            err = p.stderr.read()
            r = subprocess.CompletedProcess(cmd, p.wait(), None, err)
    else:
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
        from bkcrypt import BackupCryptoError, load_key
        try:
            key = load_key()
        except BackupCryptoError as e:
            raise RuntimeError(str(e)) from e
        run_restore(Path(a.dump), key=key)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as e:
        print(f"ÉCHEC : {e}", file=sys.stderr)
        return 1
    print("Restauration terminée. Vérifiez : docker compose exec backend python -m app.deploy_check")
    return 0


if __name__ == "__main__":
    sys.exit(main())
