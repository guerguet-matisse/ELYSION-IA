"""Bootstrap : python -m app.cli create-tenant <nom> <email> <mot_de_passe>"""
import sys
from app.database.session import get_db
from app.models import Permission, Role, Tenant, User
from app.security.auth import hash_password
from app.security.passwords import validate_password


def create_tenant(db, name: str, email: str, password: str) -> User:
    validate_password(password)
    t = Tenant(name=name)
    db.add(t); db.flush()
    r = Role(tenant_id=t.id, name="admin"); db.add(r); db.flush()
    for c in ("admin:*", "chat:use", "docs:read", "emails:read", "audit:read", "admin:users"):
        db.add(Permission(role_id=r.id, code=c))
    u = User(tenant_id=t.id, email=email.lower(), full_name="Administrateur", password_hash=hash_password(password), roles=[r])
    db.add(u); db.commit()
    return u


def rotate_secrets(db, vault) -> int:
    """Rechiffre tous les secrets avec la clé la plus récente du coffre."""
    from sqlalchemy import select
    from app.models import DataSource
    n = 0
    for src in db.scalars(select(DataSource).where(DataSource.secret_ref.is_not(None))):
        src.secret_ref = vault.rotate(src.secret_ref); n += 1
    db.commit()
    return n


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "gen-vault-key":
        from app.security.vault import new_key
        print(new_key())
    elif cmd == "rotate-secrets":  # après avoir placé la NOUVELLE clé en premier dans ELYSION_VAULT_KEYS
        from app.core.config import get_settings
        from app.security.vault import Vault
        print("OK", rotate_secrets(next(get_db()), Vault([k.strip() for k in get_settings().vault_keys.split(",") if k.strip()])), "secret(s) rechiffré(s)")
    elif cmd == "seed-demo":
        from app.core.config import get_settings
        from app.demo import seed_demo
        from app.services.ai.base import AIError
        from app.services.ai.embeddings import build_embedder
        try:
            emb = build_embedder(get_settings())
        except AIError:
            emb = None
        r = seed_demo(next(get_db()), *(sys.argv[2:3] or []), embedder=emb)
        print(f"Entreprise de démonstration créée : « {r['tenant']} »  (mot de passe commun : {r['password']})")
        for e, n, role in r["users"]:
            print(f"  {e:32} {n:15} rôle {role}")
        print(f"{r['embedded']} passage(s) vectorisé(s).", r["warning"] or "")
    elif cmd == "fetch-reranker":  # à lancer une fois (machine avec Internet) : télécharge le modèle dans le cache
        from app.core.config import get_settings
        from app.services.search.rerank import FastEmbedReranker
        s = get_settings()
        from app.services.search.rerank import RerankError
        r = FastEmbedReranker(s.rerank_model, s.rerank_cache_dir)
        try:
            print("OK", s.rerank_model, "score test :", round(r.scores("contrat Dupont", ["Le contrat Dupont est signé."])[0], 3))
        except RerankError as e:
            sys.exit(f"ÉCHEC : {e}\nVérifiez l'accès Internet du serveur (huggingface.co) et l'espace disque du volume « models ». "
                     "ELYSION fonctionne sans ce modèle (résultats non reclassés).")
    elif cmd == "create-tenant" and len(sys.argv) == 5:
        print("OK", create_tenant(next(get_db()), *sys.argv[2:]).id)
    else:
        sys.exit("Usage : create-tenant <nom> <email> <mdp> | seed-demo | gen-vault-key | rotate-secrets | fetch-reranker")
