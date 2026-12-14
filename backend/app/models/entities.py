import uuid
from datetime import datetime, timezone
from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from pgvector.sqlalchemy import Vector
from app.database.session import Base

EMB_DIM = 1024
Embedding = Vector(EMB_DIM).with_variant(JSON(none_as_null=True), "sqlite")


def _id() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class TenantMixin:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Tenant(Base):
    __tablename__ = "tenants"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Role(TenantMixin, Base):
    __tablename__ = "roles"
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)
    name: Mapped[str] = mapped_column(String(100))


class Permission(Base):
    __tablename__ = "permissions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    role_id: Mapped[str] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(100))  # ex: admin:users, docs:read
    __table_args__ = (UniqueConstraint("role_id", "code"),)


class User(TenantMixin, Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("tenant_id", "email"),)
    email: Mapped[str] = mapped_column(String(320))
    full_name: Mapped[str] = mapped_column(String(200), default="")
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)  # null si LDAP/AD
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)  # DN de l'annuaire LDAP/AD
    sso_subject: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)  # identité OIDC (émetteur + oid)
    mfa_secret: Mapped[str | None] = mapped_column(Text, nullable=True)  # TOTP, chiffré
    mfa_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    mfa_last_step: Mapped[int | None] = mapped_column(Integer, nullable=True)  # anti-rejeu du dernier code accepté
    mfa_recovery: Mapped[list] = mapped_column(JSON, default=list)  # empreintes des codes de secours restants
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    roles: Mapped[list["Role"]] = relationship(secondary="user_roles", lazy="selectin")


class UserRole(Base):
    __tablename__ = "user_roles"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role_id: Mapped[str] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True)


class DataSource(TenantMixin, Base):
    __tablename__ = "data_sources"
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(50))  # filesystem | smb | m365 | exchange
    config: Mapped[dict] = mapped_column(JSON, default=dict)  # jamais de secret en clair
    secret_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Document(TenantMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("data_source_id", "source_uid"),)
    data_source_id: Mapped[str] = mapped_column(ForeignKey("data_sources.id", ondelete="CASCADE"), index=True)
    source_uid: Mapped[str] = mapped_column(String(1000))
    path: Mapped[str] = mapped_column(Text, default="")
    title: Mapped[str] = mapped_column(String(500), default="")
    mime_type: Mapped[str] = mapped_column(String(100), default="")
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    acl: Mapped[list] = mapped_column(JSON, default=list)  # principals autorisés (users/groupes)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    index_state: Mapped[str] = mapped_column(String(20), default="pending")  # pending|indexed|error|deleted
    source_modified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DocumentChunk(TenantMixin, Base):
    __tablename__ = "document_chunks"
    __table_args__ = (Index("ix_chunks_doc", "document_id", "position"),)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    embedding = mapped_column(Embedding, nullable=True)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)


class Email(TenantMixin, Base):
    __tablename__ = "emails"
    __table_args__ = (UniqueConstraint("data_source_id", "source_uid"),)
    data_source_id: Mapped[str] = mapped_column(ForeignKey("data_sources.id", ondelete="CASCADE"), index=True)
    source_uid: Mapped[str] = mapped_column(String(1000))
    mailbox_owner: Mapped[str] = mapped_column(String(320), default="")
    sender: Mapped[str] = mapped_column(String(320), default="")
    recipients: Mapped[list] = mapped_column(JSON, default=list)
    subject: Mapped[str] = mapped_column(Text, default="")
    body: Mapped[str] = mapped_column(Text, default="")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    thread_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    acl: Mapped[list] = mapped_column(JSON, default=list)
    index_state: Mapped[str] = mapped_column(String(20), default="pending")


class EmailAttachment(TenantMixin, Base):
    __tablename__ = "email_attachments"
    email_id: Mapped[str] = mapped_column(ForeignKey("emails.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(500))
    mime_type: Mapped[str] = mapped_column(String(100), default="")
    size: Mapped[int] = mapped_column(Integer, default=0)
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)


class Conversation(TenantMixin, Base):
    __tablename__ = "conversations"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300), default="Nouvelle conversation")


class Message(TenantMixin, Base):
    __tablename__ = "messages"
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20))  # user | assistant | system
    content: Mapped[str] = mapped_column(Text)
    sources: Mapped[list] = mapped_column(JSON, default=list)


class MessageFeedback(TenantMixin, Base):
    """Avis de l'utilisateur sur une réponse : +1 utile, -1 à revoir. Un avis par message."""
    __tablename__ = "message_feedback"
    __table_args__ = (UniqueConstraint("message_id", "user_id"),)
    message_id: Mapped[str] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    rating: Mapped[int] = mapped_column(Integer)
    comment: Mapped[str] = mapped_column(String(500), default="")


class Device(TenantMixin, Base):
    """PC d'un utilisateur portant l'agent ELYSION. Ses fichiers ne quittent le poste que sous forme de passages,
    à la demande de SON propriétaire uniquement."""
    __tablename__ = "devices"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100), default="")
    os: Mapped[str] = mapped_column(String(20), default="")
    pair_code_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    pair_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    paired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)  # nombre de fichiers indexés, version (jamais de noms)


class IndexingJob(TenantMixin, Base):
    __tablename__ = "indexing_jobs"
    data_source_id: Mapped[str] = mapped_column(ForeignKey("data_sources.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|running|cancelling|done|failed|cancelled
    trigger: Mapped[str] = mapped_column(String(20), default="manual")  # manual|schedule|recovery
    requested_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditLog(TenantMixin, Base):
    __tablename__ = "audit_logs"
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(100), index=True)
    resource: Mapped[str] = mapped_column(String(200), default="")
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)


class ModelConfig(TenantMixin, Base):
    __tablename__ = "model_configs"
    provider: Mapped[str] = mapped_column(String(50))  # ollama | openai_compat
    model: Mapped[str] = mapped_column(String(200))
    purpose: Mapped[str] = mapped_column(String(20), default="chat")  # chat | embedding
    is_external: Mapped[bool] = mapped_column(Boolean, default=False)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)


class AuthSession(TenantMixin, Base):
    """Session d'authentification : le jeton de rafraîchissement n'est jamais stocké, seulement son hash."""
    __tablename__ = "sessions"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    refresh_hash: Mapped[str] = mapped_column(String(64), index=True)
    prev_refresh_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(200), nullable=True)
