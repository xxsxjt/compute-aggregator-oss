from __future__ import annotations
import os, tomllib
from pathlib import Path
from .adapters.api_adapters import (CnbAdapter, AutoDlAdapter, RainYunAdapter,
    CodespacesAdapter, CloudflareAdapter, KaggleAdapter, RailwayAdapter, ModalAdapter)
from .adapters.login_state import LoginStateAdapter, ColabAdapter, LOGIN_PLATFORMS
from .models import QuotaSnapshot
from .store import apply_secrets

API_ADAPTERS={"cnb":CnbAdapter,"autodl":AutoDlAdapter,"rainyun":RainYunAdapter,
 "codespaces":CodespacesAdapter,"cloudflare":CloudflareAdapter,"kaggle":KaggleAdapter,
 "railway":RailwayAdapter,"modal":ModalAdapter}
ALL_PLATFORMS=list(API_ADAPTERS)+list(LOGIN_PLATFORMS)+["colab"]

def load_config(path: str | None) -> dict:
    if not path: return {}
    p=Path(path).expanduser()
    if not p.exists(): return {}
    with p.open("rb") as f:
        return tomllib.load(f)

def collect(config: dict, only: list[str] | None = None) -> list[QuotaSnapshot]:
    config = apply_secrets(config)
    platforms_cfg=config.get("platforms",{})
    if not isinstance(platforms_cfg, dict): platforms_cfg={}
    if only is not None:
        enabled=only
    elif "enabled" in config:
        enabled=config.get("enabled") or []
    else:
        enabled=ALL_PLATFORMS
    out=[]
    for name in enabled:
        try:
            cfg=platforms_cfg.get(name,{})
            if not isinstance(cfg, dict):
                raise ValueError(f"平台 {name} 配置不是表（[platforms.{name}]）")
            cfg=dict(cfg)
            if name in LOGIN_PLATFORMS and not cfg.get("manual_file"):
                cfg["manual_file"]=os.path.join("manual", f"{name}.json")
            if cfg.get("enabled") is False: continue
            if name in API_ADAPTERS: snap=API_ADAPTERS[name](cfg).fetch()
            elif name in LOGIN_PLATFORMS: snap=LoginStateAdapter(name,cfg).fetch()
            elif name=="colab": snap=ColabAdapter(cfg).fetch()
            else: continue
        except Exception as e:
            snap=QuotaSnapshot(name,name,status="error",stale=True,message=f"适配器异常: {e}")
        out.append(snap)
    return out
