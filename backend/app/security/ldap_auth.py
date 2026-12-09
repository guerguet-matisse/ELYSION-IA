"""Authentification Active Directory / LDAP par bind utilisateur (aucun compte de service ni secret stocké)."""
from dataclasses import dataclass
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.config import Settings
from app.models import Role, Tenant, User


class LdapError(Exception):
    pass


@dataclass
class LdapResult:
    dn: str
    email: str
    name: str
    groups: list[str]


def _factory(s: Settings):
    from ldap3 import SIMPLE, Connection, Server
    secure = s.ldap_url.lower().startswith("ldaps://") or s.ldap_starttls
    if not secure and not s.ldap_allow_insecure:
        raise LdapError("LDAP sans chiffrement refusé (utilisez ldaps:// ou STARTTLS)")
    server = Server(s.ldap_url, use_ssl=s.ldap_url.lower().startswith("ldaps://"), connect_timeout=5)

    def make(user_dn: str, password: str):
        c = Connection(server, user=user_dn, password=password, authentication=SIMPLE, receive_timeout=5)
        if s.ldap_starttls:
            c.open(); c.start_tls()
        return c
    return make


def ldap_authenticate(s: Settings, username: str, password: str, factory=None) -> LdapResult | None:
    """None = identifiants refusés. LdapError = annuaire inutilisable."""
    from ldap3 import SUBTREE
    from ldap3.utils.conv import escape_filter_chars
    from ldap3.utils.dn import escape_rdn
    if not username or not password:  # un bind sans mot de passe est « anonyme » et réussit : à refuser
        return None
    make = factory or _factory(s)
    try:
        conn = make(s.ldap_bind_template.format(username=escape_rdn(username)), password)
        if not conn.bind():
            return None
        conn.search(s.ldap_base_dn, s.ldap_user_filter.format(username=escape_filter_chars(username)), SUBTREE,
                    attributes=["mail", "displayName", "memberOf"])
        if not conn.entries:
            return None
        e = conn.entries[0]
        val = lambda a: (e[a].value if a in e.entry_attributes else None)
        groups = val("memberOf") or []
        groups = [groups] if isinstance(groups, str) else list(groups)
        res = LdapResult(e.entry_dn, str(val("mail") or username).lower(), str(val("displayName") or ""), groups)
        conn.unbind()
        return res
    except LdapError:
        raise
    except Exception as ex:  # réseau, TLS, configuration
        raise LdapError(f"Annuaire indisponible: {type(ex).__name__}") from ex


def sync_user(db: Session, t: Tenant, res: LdapResult, s: Settings) -> User:
    """Crée l'utilisateur à la première connexion et resynchronise ses rôles depuis les groupes à chaque connexion."""
    low = {g.lower() for g in res.groups}
    wanted = {v for k, v in s.ldap_role_map.items() if k.lower() in low}
    roles = list(db.scalars(select(Role).where(Role.tenant_id == t.id, Role.name.in_(wanted)))) if wanted else []
    u = db.scalar(select(User).where(User.tenant_id == t.id, User.email == res.email))
    if u is None:
        u = User(tenant_id=t.id, email=res.email, full_name=res.name, external_id=res.dn)
        db.add(u)
    u.external_id, u.roles = res.dn, roles
    if res.name:
        u.full_name = res.name
    db.flush()
    return u
