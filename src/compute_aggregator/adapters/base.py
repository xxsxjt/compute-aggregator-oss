from __future__ import annotations
import os
from ..models import QuotaSnapshot
from ..http_client import http_json

class Adapter:
    platform = "base"; display_name = "Base"; launch_url = None; checkin_url = None
    def __init__(self, cfg: dict | None = None, transport=http_json):
        self.cfg = cfg or {}; self.transport = transport
    def env(self, key: str, default_env: str) -> str | None:
        name = self.cfg.get(key, default_env)
        return os.environ.get(name) if name else None
    def unconfigured(self, msg: str) -> QuotaSnapshot:
        return QuotaSnapshot(self.platform, self.display_name, status="unconfigured",
            message=msg, launch_url=self.cfg.get("launch_url", self.launch_url),
            checkin_url=self.cfg.get("checkin_url", self.checkin_url), source="manual")
    def error(self, msg: str) -> QuotaSnapshot:
        return QuotaSnapshot(self.platform, self.display_name, status="error", stale=True,
            message=msg, launch_url=self.cfg.get("launch_url", self.launch_url),
            checkin_url=self.cfg.get("checkin_url", self.checkin_url))
    def fetch(self) -> QuotaSnapshot: raise NotImplementedError
