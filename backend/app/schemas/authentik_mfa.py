"""Backlog 200: actieve Authentik-gebruikers zonder tweede factor. Backlog 228: per app."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class MfaUserOut(BaseModel):
    pk: int
    username: str
    name: str
    is_superuser: bool
    last_login: datetime | None = None
    recovery_only: bool = Field(description="Heeft enkel herstelcodes (telt niet als tweede factor)")
    unconfirmed: bool = Field(description="Heeft een toestel waarvan de inschrijving niet afgemaakt is")
    link: str | None = Field(None, description="De gebruiker in de beheerinterface van Authentik")


class AuthentikMfaOut(BaseModel):
    authentik: bool = Field(description="De Authentik-API is ingesteld en antwoordde")
    error: str | None = None
    missing_rights: list[str] = Field(
        default_factory=list, description="Rechten die het Authentik-token mist om dit na te kijken"
    )
    checked: int = Field(0, description="Actieve gebruikers (zonder serviceaccounts)")
    with_mfa: int = 0
    without: list[MfaUserOut] = Field(default_factory=list, description="Beheerders eerst")
    kinds: dict[str, int] = Field(default_factory=dict, description="Per soort tweede factor: hoeveel mensen")
    truncated: bool = Field(False, description="Meer dan 500 gebruikers: enkel de eerste 500 nagekeken")


# ------------------------------------------------------------ backlog 228: per app

Verdict = Literal["none", "optional", "conditional", "required", "unknown"]


class FlowMfaOut(BaseModel):
    slug: str
    name: str
    verdict: Verdict = Field(
        description="none: een wachtwoord volstaat; optional: enkel wie een toestel heeft; conditional: een "
        "beleid op de MFA-stap beslist; required: verplicht; unknown: niet te bepalen"
    )
    classes: list[str] = Field(
        default_factory=list, description="Soorten toestellen die de MFA-stap aanvaardt"
    )


class DefaultFlowOut(FlowMfaOut):
    fallback: bool = Field(
        False, description="De brand heeft geen aanmeldflow: Authentik neemt de eerste aanmeldflow op slug"
    )


class WeakestFlowOut(FlowMfaOut):
    apps: list[str] = Field(default_factory=list, description="Apps die deze aanmeldflow zelf gebruiken")


class AppMfaOut(BaseModel):
    slug: str
    name: str
    kind: str = Field(description="oauth2, proxy, saml, ldap, radius, rac, ...")
    kind_label: str
    flow: str | None = Field(None, description="Slug van de aanmeldflow (LDAP/RADIUS: de bindflow)")
    own_flow: bool = Field(
        False, description="De provider heeft een eigen aanmeldflow (niet die van de brand)"
    )
    verdict: Verdict
    every_visit: bool = Field(
        False, description="De autorisatieflow vraagt de tweede factor bij elke toegang"
    )
    classes: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    link: str | None = Field(None, description="De applicatie in de beheerinterface van Authentik")


class AuthentikAppMfaOut(BaseModel):
    authentik: bool = Field(description="De Authentik-API is ingesteld en antwoordde")
    error: str | None = None
    missing_rights: list[str] = Field(
        default_factory=list, description="Rechten die het Authentik-token mist om dit na te kijken"
    )
    default_flow: DefaultFlowOut | None = Field(None, description="De aanmeldflow van de brand")
    weakest_flow: WeakestFlowOut | None = Field(
        None, description="Een aanmeldflow van een app die minder vraagt dan die van de brand"
    )
    apps: list[AppMfaOut] = Field(default_factory=list, description="Waar een wachtwoord volstaat eerst")
    counts: dict[str, int] = Field(default_factory=dict, description="Aantal apps per uitkomst")
