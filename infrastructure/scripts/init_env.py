"""Génère le fichier .env de production avec des secrets aléatoires (bibliothèque standard uniquement).
   python infrastructure/scripts/init_env.py [--mode onprem|hybrid] [--docs-dir CHEMIN] [--force]"""
import argparse
import base64
import datetime
import os
import secrets
import sys
from pathlib import Path


def build_env(mode="onprem", docs_dir="./data/docs", http_port=80, https_port=443,
              chat_model="qwen3-4b-elysion", embed_model="bge-m3") -> str:
    assert mode in ("onprem", "hybrid")
    vault_key = base64.urlsafe_b64encode(os.urandom(32)).decode()  # format d'une clé Fernet
    lines = [
        f"# Généré par init_env.py le {datetime.date.today()} — NE PAS COMMITER.",
        "# SAUVEGARDEZ ce fichier hors du serveur : sans ELYSION_VAULT_KEYS, les secrets chiffrés sont définitivement illisibles.",
        f"ELYSION_DEPLOYMENT_MODE={mode}",
        "ELYSION_ALLOW_EXTERNAL_AI=false",
        f"ELYSION_DB_PASSWORD={secrets.token_urlsafe(24)}",
        f"ELYSION_SECRET_KEY={secrets.token_urlsafe(48)}",
        f"ELYSION_VAULT_KEYS={vault_key}",
        "# Clé des sauvegardes automatiques : SANS elle, les sauvegardes sont définitivement illisibles.",
        f"ELYSION_BACKUP_KEY={base64.urlsafe_b64encode(os.urandom(32)).decode()}",
        "ELYSION_BACKUP_DIR=./backups",
        "ELYSION_BACKUP_TIME=02:30",
        "ELYSION_BACKUP_KEEP=14",
        "ELYSION_TZ=Europe/Paris",
        f"ELYSION_DOCS_DIR={docs_dir}",
        f"ELYSION_HTTP_PORT={http_port}",
        f"ELYSION_HTTPS_PORT={https_port}",
        "# Ollama installé sur la machine hôte (Docker Desktop). Serveur Linux : http://ollama:11434 avec --profile ollama",
        "ELYSION_OLLAMA_URL=http://host.docker.internal:11434",
        f"ELYSION_OLLAMA_CHAT_MODEL={chat_model}",
        f"ELYSION_OLLAMA_EMBED_MODEL={embed_model}",
        "ELYSION_LLM_CONTEXT_TOKENS=4096",
        "ELYSION_LLM_RESERVE_TOKENS=1024",
    ]
    if mode == "hybrid":
        lines += ["# --- Mode hybride : fournisseur IA externe (désactivé tant que ALLOW_EXTERNAL_AI=false) ---",
                  "# ELYSION_AI_PROVIDER=openai_compat", "# ELYSION_EMBEDDING_PROVIDER=openai_compat",
                  "# ELYSION_OPENAI_BASE_URL=", "# ELYSION_OPENAI_API_KEY=", "# ELYSION_OPENAI_MODEL=", "# ELYSION_OPENAI_EMBED_MODEL=",
                  "# ELYSION_ALLOW_EXTERNAL_AI=true"]
    return "\n".join(lines) + "\n"


def add_backup_key(out: Path) -> int:
    if not out.exists():
        print(f"{out} introuvable : lancez d'abord init_env.py sans option.", file=sys.stderr)
        return 1
    text = out.read_text(encoding="utf-8-sig")
    if any(l.strip().startswith("ELYSION_BACKUP_KEY=") and l.split("=", 1)[1].strip() for l in text.splitlines()):
        print("ELYSION_BACKUP_KEY déjà présente : rien n'a été modifié.")
        return 0
    key = base64.urlsafe_b64encode(os.urandom(32)).decode()
    sep = "" if text.endswith("\n") or not text else "\n"
    out.write_text(text + sep + "# Clé des sauvegardes automatiques : SANS elle, les sauvegardes sont définitivement illisibles.\n"
                   f"ELYSION_BACKUP_KEY={key}\n", encoding="utf-8")
    print(f"ELYSION_BACKUP_KEY ajoutée à {out}. Sauvegardez ce fichier hors du serveur, puis : docker compose up -d --build")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--mode", choices=["onprem", "hybrid"], default="onprem")
    ap.add_argument("--docs-dir", default="./data/docs")
    ap.add_argument("--out", default=".env")
    ap.add_argument("--force", action="store_true", help="écrase un .env existant (les anciens secrets seront perdus !)")
    ap.add_argument("--add-backup-key", action="store_true", help="mise à jour : ajoute ELYSION_BACKUP_KEY à un .env existant")
    a = ap.parse_args(argv)
    out = Path(a.out)
    if a.add_backup_key:
        return add_backup_key(out)
    if out.exists() and not a.force:
        print(f"{out} existe déjà : rien n'a été modifié (--force pour écraser, au risque de perdre les clés).", file=sys.stderr)
        return 1
    out.write_text(build_env(a.mode, a.docs_dir), encoding="utf-8")
    try:
        os.chmod(out, 0o600)
    except OSError:
        pass
    print(f"{out} créé (mode {a.mode}). Sauvegardez-le hors du serveur. Étape suivante : python infrastructure/scripts/make_cert.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
