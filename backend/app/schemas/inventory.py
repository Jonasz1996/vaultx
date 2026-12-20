"""Apps uit ClusterForge (backlog 50). Contract: docs/contract/clusterforge-inventory.schema.json."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.core.i18n import _

Login = Literal["app", "sso", "none", "unknown"]


class ClusterForgeApp(BaseModel):
    id: str = Field(min_length=1, max_length=255, description="Fixed key of the app in ClusterForge")
    name: str = Field(min_length=1, max_length=255)
    url: str = Field(
        min_length=1, max_length=2048, description="Where you open the app, e.g. https://grafana.lan"
    )
    group: str | None = Field(
        default=None, max_length=255, description="Cluster or stack, for information only"
    )
    login: Login = Field(
        default="unknown",
        description="app = own login, sso = through Authentik, none = no login, unknown = not known",
    )

    @field_validator("url")
    @classmethod
    def _http(cls, v: str) -> str:
        v = v.strip()
        if not v.lower().startswith(("http://", "https://")):
            raise ValueError(_("url must start with http:// or https://"))
        return v


class ClusterForgeInventoryIn(BaseModel):
    apps: list[ClusterForgeApp] = Field(max_length=1000)

    @field_validator("apps")
    @classmethod
    def _unique(cls, v: list[ClusterForgeApp]) -> list[ClusterForgeApp]:
        ids = [a.id for a in v]
        if len(ids) != len(set(ids)):
            raise ValueError(_("every app has its own id"))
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
    no_login: bool = Field(description="Marked by you or by ClusterForge as 'no login'")
    marked: bool = Field(description="Marked by you (you can undo it)")


class VaultAppsOut(BaseModel):
    apps: list[VaultAppOut]
    clusterforge_synced_at: str | None


class VaultAppMarkIn(BaseModel):
    key: str = Field(min_length=1, max_length=300)
    no_login: bool
