"""Apps uit ClusterForge (backlog 50). Contract: docs/contract/clusterforge-inventory.schema.json."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

Login = Literal["app", "sso", "none", "unknown"]


class ClusterForgeApp(BaseModel):
    id: str = Field(min_length=1, max_length=255, description="Vaste sleutel van de app in ClusterForge")
    name: str = Field(min_length=1, max_length=255)
    url: str = Field(
        min_length=1, max_length=2048, description="Waar je de app opent, bv. https://grafana.lan"
    )
    group: str | None = Field(default=None, max_length=255, description="Cluster of stack, enkel ter info")
    login: Login = Field(
        default="unknown",
        description="app = eigen login, sso = via Authentik, none = geen login, unknown = niet bekend",
    )

    @field_validator("url")
    @classmethod
    def _http(cls, v: str) -> str:
        v = v.strip()
        if not v.lower().startswith(("http://", "https://")):
            raise ValueError("url moet met http:// of https:// beginnen")
        return v


class ClusterForgeInventoryIn(BaseModel):
    apps: list[ClusterForgeApp] = Field(max_length=1000)

    @field_validator("apps")
    @classmethod
    def _unique(cls, v: list[ClusterForgeApp]) -> list[ClusterForgeApp]:
        ids = [a.id for a in v]
        if len(ids) != len(set(ids)):
            raise ValueError("elke app heeft een eigen id")
        return v


class InventorySyncOut(BaseModel):
    added: int
    updated: int
    removed: int
    total: int


class VaultAppOut(BaseModel):
    key: str
    name: str
    url: str
    source: Literal["clusterforge", "catalog"]
    group: str | None = None
    login: Login
    no_login: bool = Field(description="Door jou of door ClusterForge gemarkeerd als 'geen login'")
    marked: bool = Field(description="Door jou gemarkeerd (kan je ongedaan maken)")


class VaultAppsOut(BaseModel):
    apps: list[VaultAppOut]
    clusterforge_synced_at: str | None


class VaultAppMarkIn(BaseModel):
    key: str = Field(min_length=1, max_length=300)
    no_login: bool
