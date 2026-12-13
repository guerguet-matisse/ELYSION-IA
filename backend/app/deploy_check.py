"""Vérification d'une installation :  python -m app.deploy_check   (dans le conteneur : docker compose exec backend python -m app.deploy_check)"""
import sys
from pathlib import Path
from sqlalchemy import create_engine, select, text
from app.core.config import Settings
from app.models import DataSource, Tenant
from app.security.vault import Vault, VaultError
from app.services.ai.ollama import ollama_status

OK, WARN, FAIL = "OK", "WARN", "FAIL"


def _head() -> str | None:
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory
        root = next(p for p in (Path.cwd(), Path(__file__).resolve().parent.parent) if (p / "alembic").is_dir())
        cfg = Config(str(root / "alembic.ini")); cfg.set_main_option("script_location", str(root / "alembic"))
        return ScriptDirectory.from_config(cfg).get_current_head()
    except Exception:
        return None


def run_checks(s: Settings, ollama_transport=None) -> list[tuple[str, str, str]]:
    out: list[tuple[str, str, str]] = []
    add = lambda name, lvl, msg: out.append((name, lvl, msg))
    try:
        s.validate_deployment()
        add("mode", OK, f"{s.deployment_mode} — " + ("aucun fournisseur IA externe possible" if s.deployment_mode == "onprem"
            else f"IA externe {'AUTORISÉE' if s.allow_external_ai else 'désactivée'}"))
    except RuntimeError as e:
        add("mode", FAIL, str(e))
    k = s.secret_key.get_secret_value()
    weak = len(k) < 32 or len(set(k)) < 8
    add("clé de signature", FAIL if weak else OK, "absente ou trop faible (≥ 32 caractères aléatoires requis)" if weak else "ok")
    if s.env == "prod":
        add("production", OK if s.cookie_secure else FAIL, "cookies Secure + HTTPS" if s.cookie_secure else "ELYSION_COOKIE_SECURE=false")
        if not s.trust_proxy:
            add("proxy", WARN, "ELYSION_TRUST_PROXY=false : derrière Nginx, toutes les IP verront celle du proxy (limites de débit partagées)")
    else:
        add("production", WARN, f"ELYSION_ENV={s.env} (docs API ouvertes, tolérances de développement)")
    eng = None
    try:
        eng = create_engine(s.database_url)
        with eng.connect() as c:
            if eng.dialect.name == "postgresql":
                add("base", OK, "PostgreSQL " + c.execute(text("show server_version")).scalar())
                has = lambda q: c.execute(text(q)).scalar()
                add("pgvector", OK if has("select count(*) from pg_extension where extname='vector'") else FAIL, "extension vector")
                add("recherche FR", OK if has("select count(*) from pg_proc where proname='elysion_unaccent'") else FAIL, "fonction elysion_unaccent (migration 0003)")
                ver = c.execute(text("select version_num from alembic_version")).scalar() if has("select to_regclass('public.alembic_version') is not null") else None
            else:
                add("base", FAIL if s.env == "prod" else WARN, f"{eng.dialect.name} : développement uniquement (PostgreSQL requis en production)")
                ver = c.execute(text("select version_num from alembic_version")).scalar() if c.execute(text("select count(*) from sqlite_master where name='alembic_version'")).scalar() else None
            head = _head()
            if not ver:
                add("migrations", FAIL, "non appliquées → alembic upgrade head")
            elif head is None or ver == head:
                add("migrations", OK, f"version {ver}")
            else:
                add("migrations", FAIL, f"version {ver} ≠ dernière {head} → alembic upgrade head")
    except Exception as e:
        add("base", FAIL, f"connexion impossible : {type(e).__name__}")
        eng = None
    if eng is not None:
        try:
            with eng.connect() as c:
                srcs = c.execute(select(DataSource.name, DataSource.kind, DataSource.config, DataSource.secret_ref)).all()
                n_t = c.execute(select(Tenant.id)).all()
            if not n_t:
                add("entreprise", WARN, "aucun tenant : python -m app.cli create-tenant …")
            m365 = [x for x in srcs if x.kind == "m365"]
            ext = [x.name for x in srcs if (x.config or {}).get("allow_external")]
            if m365 and not s.cloud_allowed():
                add("cloud", WARN, f"{len(m365)} source(s) Microsoft 365 inactive(s) : mode on-premise (ELYSION_ALLOW_CLOUD_CONNECTORS=true pour les activer)")
            elif m365:
                add("cloud", WARN, f"{len(m365)} source(s) Microsoft 365 : les e-mails sont lus depuis le cloud Microsoft")
            if ext:
                add("envoi externe", WARN if s.allow_external_ai else OK, f"sources autorisées à partir vers une IA externe : {', '.join(ext)}"
                    + ("" if s.allow_external_ai else " (inactif : IA externe désactivée)"))
            if any(x.secret_ref for x in srcs):
                try:
                    v = Vault([k.strip() for k in s.vault_keys.split(",") if k.strip()])
                    for x in srcs:
                        if x.secret_ref:
                            v.decrypt(x.secret_ref)
                    add("coffre", OK, "tous les secrets sont déchiffrables")
                except VaultError as e:
                    add("coffre", FAIL, str(e))
            for x in srcs:
                if x.kind == "filesystem" and not Path((x.config or {}).get("root", "")).is_dir():
                    add("dossier", WARN, f"source « {x.name} » : {(x.config or {}).get('root')} introuvable (monté en lecture seule ?)")
        except Exception as e:
            add("données", WARN, f"lecture impossible ({type(e).__name__}) — migrations appliquées ?")
    if "ollama" in (s.ai_provider, s.embedding_provider):
        st = ollama_status(s.ollama_url, s.ollama_chat_model, s.ollama_embed_model, transport=ollama_transport)
        if not st["reachable"]:
            add("ollama", FAIL, f"injoignable sur {s.ollama_url}")
        else:
            add("ollama", OK, f"connecté, {len(st['models'])} modèle(s)")
            add("modèle de chat", OK if st["chat_model_available"] else FAIL,
                s.ollama_chat_model + ("" if st["chat_model_available"] else " absent : ollama pull / ollama create"))
            add("embeddings", OK if st["embed_model_available"] else WARN,
                s.ollama_embed_model + ("" if st["embed_model_available"] else " absent : ollama pull (recherche sémantique indisponible)"))
    if s.reranker == "fastembed":
        import os
        from app.services.search.rerank import FastEmbedReranker, RerankError
        old = os.environ.get("HF_HUB_OFFLINE"); os.environ["HF_HUB_OFFLINE"] = "1"  # vérifie le cache sans rien télécharger
        try:
            FastEmbedReranker(s.rerank_model, s.rerank_cache_dir).scores("test", ["test"])
            add("reranking", OK, s.rerank_model)
        except RerankError:
            add("reranking", WARN, f"{s.rerank_model} absent du cache : python -m app.cli fetch-reranker (sinon, résultats non reclassés)")
        finally:
            if old is None:
                os.environ.pop("HF_HUB_OFFLINE", None)
            else:
                os.environ["HF_HUB_OFFLINE"] = old
    from datetime import datetime, timezone
    from app.services.health import backup_check
    b, _ = backup_check(s, datetime.now(timezone.utc))
    add("sauvegardes", {"ok": OK, "off": WARN, "warn": WARN, "error": WARN}[b["level"]], b["detail"])
    if eng is not None:
        eng.dispose()
    return out


def main() -> int:
    res = run_checks(Settings())
    icon = {OK: "✔", WARN: "!", FAIL: "✘"}
    for name, lvl, msg in res:
        print(f" {icon[lvl]} {lvl:4}  {name:16} {msg}")
    fails = sum(1 for _, l, _ in res if l == FAIL)
    print(f"\n{fails} échec(s), {sum(1 for _, l, _ in res if l == WARN)} avertissement(s)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
