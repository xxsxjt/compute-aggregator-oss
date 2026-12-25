from __future__ import annotations
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

@dataclass
class QuotaItem:
    kind: str
    unit: str
    total: float | None = None
    used: float | None = None
    remaining: float | None = None
    expires_at: str | None = None
    note: str | None = None
    raw: Any = None

@dataclass
class QuotaSnapshot:
    platform: str
    display_name: str
    items: list[QuotaItem] = field(default_factory=list)
    fetched_at: str = field(default_factory=now_iso)
    source: str = "api"  # api|cli|sdk|dom-scrape|manual|jump
    stale: bool = False
    status: str = "ok"  # ok|unconfigured|error|needs_field_confirmation|jump_only
    message: str | None = None
    launch_url: str | None = None
    checkin_url: str | None = None
    checked_in_today: bool | None = None
    account_label: str = "default"
    def to_dict(self) -> dict:
        return asdict(self)
