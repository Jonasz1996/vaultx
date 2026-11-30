from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel


class ConfigExportOut(BaseModel):
    id: UUID
    trigger: str
    status: str
    created_at: datetime
    finished_at: datetime | None
    summary: dict[str, Any]
    errors: list[str]


class ConfigExportListOut(BaseModel):
    items: list[ConfigExportOut]
    enabled: bool
    hour: int
    keep: int
