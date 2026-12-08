import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Identity, Index, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class AuditLog(Base):
    """Append-only auditlog met een SHA-256 hashketen per tenant.

    Elke organisatie heeft een eigen keten (organization_id); gebeurtenissen
    zonder organisatie (logins, gebruikersbeheer) vormen de instantieketen
    (organization_id NULL). Een databasetrigger verbiedt UPDATE en DELETE.
    Bewust geen foreign keys: auditregels moeten verwijderingen overleven.
    """

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_org_id", "organization_id", "id"),
        Index("ix_audit_logs_action", "action"),
        Index("ix_audit_logs_actor", "actor_user_id"),
        Index("ix_audit_logs_occurred_at", "occurred_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    organization_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    actor_type: Mapped[str] = mapped_column(String(16))  # user | system | idp | anonymous
    actor_label: Mapped[str | None] = mapped_column(String(320))
    action: Mapped[str] = mapped_column(String(64))
    outcome: Mapped[str] = mapped_column(String(16))  # success | failure | denied
    target_type: Mapped[str | None] = mapped_column(String(32))
    target_id: Mapped[str | None] = mapped_column(String(64))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(512))
    request_id: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict] = mapped_column(JSONB, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), unique=True)


class AuditCheckpoint(Base):
    """Waar een keten na het opruimen (bewaartermijn) verdergaat.

    Na het verwijderen van oude regels begint de controle van de keten bij ``last_hash``: de hash
    van de laatst verwijderde regel. Zo blijft elke wijziging in de overgebleven regels zichtbaar.
    """

    __tablename__ = "audit_checkpoints"

    # "instance" of de id van de organisatie.
    chain: Mapped[str] = mapped_column(String(36), primary_key=True)
    last_id: Mapped[int] = mapped_column(BigInteger)
    last_hash: Mapped[str] = mapped_column(String(64))
    pruned_count: Mapped[int] = mapped_column(BigInteger, default=0)
    pruned_before: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuditChainCheck(Base):
    """De laatste controle van een keten door VaultX zelf (backlog 198), één rij per keten.

    Een achtergrondtaak rekent elke dag elke keten na, zoals **Keten controleren**; ``doctor``
    (controle ``audit``) en *Systeemstatus* lezen het resultaat hier.
    """

    __tablename__ = "audit_chain_checks"

    # "instance" of de id van de organisatie, zoals bij AuditCheckpoint.
    chain: Mapped[str] = mapped_column(String(36), primary_key=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    valid: Mapped[bool] = mapped_column(Boolean)
    checked: Mapped[int] = mapped_column(BigInteger)
    broken_at_id: Mapped[int | None] = mapped_column(BigInteger)
    reason: Mapped[str | None] = mapped_column(String(64))
