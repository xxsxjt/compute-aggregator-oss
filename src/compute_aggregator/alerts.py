from __future__ import annotations
from datetime import datetime, timezone, timedelta
from .models import QuotaSnapshot

def build_alerts(snaps: list[QuotaSnapshot], now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    alerts=[]
    for s in snaps:
        if s.stale or s.status=="error":
            # 过期快照只报失效，不再用旧值生成当前状态告警
            alerts.append({"platform":s.platform,"level":"error","text":f"{s.display_name} 数据失效: {s.message or ''}","url":s.launch_url})
            continue
        if s.checked_in_today is False:
            alerts.append({"platform":s.platform,"level":"warn","text":f"{s.display_name} 今日未签到/未领取","url":s.checkin_url})
        cloudstudio_alerted=False
        for it in s.items:
            if it.expires_at:
                try:
                    exp=datetime.fromisoformat(it.expires_at.replace("Z","+00:00"))
                    if exp.tzinfo is None: exp=exp.replace(tzinfo=timezone.utc)
                    if now <= exp <= now+timedelta(hours=48) and (it.remaining or 0)>0:
                        alerts.append({"platform":s.platform,"level":"warn",
                            "text":f"{s.display_name} {it.kind} 剩 {it.remaining}{it.unit}，{exp.date()} 过期","url":s.launch_url})
                except ValueError: pass
            if it.total and it.remaining is not None and it.total>0 and it.remaining/it.total<0.10:
                alerts.append({"platform":s.platform,"level":"warn",
                    "text":f"{s.display_name} {it.kind} 剩余不足10% ({it.remaining}/{it.total}{it.unit})","url":s.launch_url})
            if (s.platform=="cloudstudio" and not cloudstudio_alerted
                    and it.unit=="机时" and it.remaining is not None and it.remaining<2):
                cloudstudio_alerted=True
                alerts.append({"platform":s.platform,"level":"error",
                    "text":"Cloud Studio 机时<2，耗尽将自动转按量扣费，注意停机","url":s.launch_url})
    return alerts
