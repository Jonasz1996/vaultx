"""SSO-plugins: eigen SSO-scripts per app (bv. de Authentik-knop voor OPNsense), uitgerold via SSH.

Een doel is één toestel waarop een plugin uit het register (app/sso_plugins/) komt. VaultX bewaart
enkel het adres, de SSH-gebruiker, de bevestigde host key en de instellingen van de plugin. Het
SSH-wachtwoord typt de beheerder bij elke uitrol in; het blijft enkel in het geheugen van die ene
aanvraag en komt nooit in de database, de audit of de logs.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, new_uuid


class SsoPluginTarget(TimestampMixin, Base):
    __tablename__ = "sso_plugin_targets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    plugin_key: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(128))
    host: Mapped[str] = mapped_column(String(255))
    ssh_port: Mapped[int] = mapped_column(Integer, default=22)
    ssh_user: Mapped[str] = mapped_column(String(64), default="root")
    # Adres van de webinterface (bv. https://192.168.1.1); daar controleert VaultX de loginpagina.
    web_url: Mapped[str] = mapped_column(String(512))
    # Optioneel: de app uit de catalogus, zodat de break-glass regel van de SSO-migratie geldt.
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="SET NULL"), index=True
    )
    # Bevestigde host key ("ssh-ed25519 AAAA..."); leeg = nog niet bevestigd.
    host_key: Mapped[str | None] = mapped_column(Text)
    # Instellingen van de plugin (client_id, user_map, ...): geen geheimen.
    settings: Mapped[dict] = mapped_column(JSONB, default=dict)
    installed_version: Mapped[str | None] = mapped_column(String(32))
    # SHA-256 van de bundel op het toestel (SHA256SUMS, zie services/sso_plugins.py); leeg = onbekend.
    installed_sha256: Mapped[str | None] = mapped_column(String(64))
    # Geplaatste bestanden die niet meer kloppen met de geïnstalleerde bundel ([{path, state}],
    # state gewijzigd|ontbreekt), volgens ``vaultx-install.sh status`` bij het laatste contact (SSH of
    # het rapport van deploy/sso-plugin-install.sh). None = nog niet nagekeken, [] = niets gewijzigd.
    device_changes: Mapped[list | None] = mapped_column(JSONB)
    device_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # nieuw | geinstalleerd | verouderd | fout | verwijderd
    status: Mapped[str] = mapped_column(String(16), default="nieuw")
    last_action_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    last_log: Mapped[str | None] = mapped_column(Text)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
