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


if __name__ == "__main__":
    if len(sys.argv) != 5 or sys.argv[1] != "create-tenant":
        sys.exit(__doc__)
    db = next(get_db())
    print("OK", create_tenant(db, *sys.argv[2:]).id)
