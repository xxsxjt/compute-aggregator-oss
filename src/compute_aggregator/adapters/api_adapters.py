from __future__ import annotations
import calendar, json, math, os, re, shutil, subprocess, urllib.parse
from datetime import datetime, timezone, date
from .base import Adapter
from ..models import QuotaSnapshot, QuotaItem
from ..http_client import http_text

def _num(v, field="value") -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"字段 {field} 不是有限数值: {v!r}")
    return float(v)

def month_end_iso(today: date | None = None) -> str:
    t = today or date.today()
    return datetime(t.year, t.month, calendar.monthrange(t.year, t.month)[1],
                    23, 59, 59, tzinfo=timezone.utc).isoformat()

class CnbAdapter(Adapter):
    platform="cnb"; display_name="腾讯云 CNB"; launch_url="https://cnb.cool"
    FIELDS=[("dev_in_sec","dev_cpu","核时",3600),("ci_in_sec","build_cpu","核时",3600),
            ("dev_gpu_in_sec","dev_gpu","核时",3600),("ci_gpu_in_sec","build_gpu","核时",3600),
            ("credit_in_milli","ai_credits","credits",1000),
            ("git_in_byte","git_storage","GiB",1024**3),("object_in_byte","object_storage","GiB",1024**3)]
    @classmethod
    def parse(cls, data: dict) -> list[QuotaItem]:
        if not isinstance(data, dict): raise ValueError("CNB 响应不是对象")
        items=[]
        for key,kind,unit,div in cls.FIELDS:
            v=data.get(key)
            if v is None: continue
            if not isinstance(v,dict): raise ValueError(f"CNB 字段 {key} 不是对象")
            total=_num(v["total"],key+".total")/div if v.get("total") is not None else None
            free=_num(v["free"],key+".free")/div if v.get("free") is not None else None
            items.append(QuotaItem(kind,unit,total=total,
                expires_at=month_end_iso(), note=f"免费额度 {free if free is not None else '?'}；剩余需用量接口，未含预冻结", raw=v))
        if not items: raise ValueError("CNB 响应无已知额度字段")
        return items
    def fetch(self):
        api_token=self.env("token_env","CNB_TOKEN"); slug=self.cfg.get("slug")
        if not api_token or not slug: return self.unconfigured("需 CNB_TOKEN 与 config slug（顶级组织，Master+，scope group-resource:r）")
        code,data=self.transport("GET",f"https://api.cnb.cool/{urllib.parse.quote(str(slug),safe='')}/-/charge/quota",
            {"Accept":"application/vnd.cnb.api+json","Authorization":f"Bearer {api_token}"})
        if code!=200: return self.error(f"CNB HTTP {code}: {str(data)[:300]}")
        try: items=self.parse(data)
        except Exception as e: return self.error(f"CNB 解析失败: {e}")
        return QuotaSnapshot(self.platform,self.display_name,items,source="api",
            launch_url=f"https://cnb.cool/{urllib.parse.quote(str(slug),safe='')}/-/settings/charge")

class AutoDlAdapter(Adapter):
    platform="autodl"; display_name="AutoDL"; launch_url="https://www.autodl.com/console/instance/list"
    @staticmethod
    def parse(data: dict) -> list[QuotaItem]:
        if not isinstance(data,dict) or data.get("code")!="Success":
            raise ValueError((data.get("msg") or data.get("code")) if isinstance(data,dict) else "响应不是对象")
        d=data.get("data")
        if not isinstance(d,dict) or "assets" not in d:
            raise ValueError("AutoDL 响应缺 data.assets，未知余额不当零")
        assets=_num(d["assets"],"assets")
        blocked=_num(d.get("blocked_asset") or 0,"blocked_asset")
        bal=(assets-blocked)/1000
        voucher=_num(d.get("voucher_balance") or 0,"voucher_balance")/1000
        return [QuotaItem("balance","元",remaining=bal,raw=d),
                QuotaItem("voucher","元",remaining=voucher),
                QuotaItem("spent_total","元",used=_num(d.get("accumulate") or 0,"accumulate")/1000),
                QuotaItem("gpu_hours_4090_est","小时",remaining=round((bal+voucher)/1.88,2),
                          note="按 4090 ¥1.88/时参考价估算，以控制台为准")]
    def fetch(self):
        api_token=self.env("token_env","AUTODL_TOKEN")
        if not api_token: return self.unconfigured("需 AUTODL_TOKEN（开发者 Token，Authorization 不带 Bearer）")
        code,data=self.transport("POST","https://api.autodl.com/api/v1/dev/wallet/balance",
            {"Authorization":api_token})
        if code!=200: return self.error(f"AutoDL HTTP {code}: {str(data)[:300]}")
        try: items=self.parse(data)
        except Exception as e: return self.error(f"AutoDL: {e}")
        return QuotaSnapshot(self.platform,self.display_name,items,source="api",launch_url=self.launch_url)

class RainYunAdapter(Adapter):
    platform="rainyun"; display_name="雨云"; launch_url="https://app.rainyun.com"; checkin_url="https://app.rainyun.com"
    @staticmethod
    def find_points(obj, path="") -> list[tuple[str,float]]:
        out=[]
        if isinstance(obj,dict):
            for k,v in obj.items():
                p=f"{path}.{k}" if path else k
                if isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) and re.search(r"point|integral|score|balance|credit",k,re.I):
                    out.append((p,float(v)))
                out += RainYunAdapter.find_points(v,p)
        elif isinstance(obj,list):
            for i,v in enumerate(obj): out += RainYunAdapter.find_points(v,f"{path}[{i}]")
        return out
    def fetch(self):
        key=self.env("token_env","RAINYUN_API_KEY")
        if not key: return self.unconfigured("需 RAINYUN_API_KEY（新版 rainyun_pat_，x-api-key 头）")
        code,data=self.transport("GET","https://api.v2.rainyun.com/user/",{"x-api-key":key})
        if code!=200: return self.error(f"雨云 HTTP {code}: {str(data)[:300]}")
        found=self.find_points(data)
        points_path=self.cfg.get("points_path")
        if points_path:
            cur=data
            for part in str(points_path).split("."):
                cur=cur.get(part) if isinstance(cur,dict) else None
            if isinstance(cur,(int,float)) and not isinstance(cur,bool) and math.isfinite(cur): found=[(str(points_path),float(cur))]
            else: found=[]
        if not found:
            inner=data.get("data") if isinstance(data,dict) else None
            keys=list(inner.keys()) if isinstance(inner,dict) else (list(data.keys()) if isinstance(data,dict) else [])
            return QuotaSnapshot(self.platform,self.display_name,source="api",
                status="needs_field_confirmation",launch_url=self.launch_url,checkin_url=self.checkin_url,
                message=f"积分字段名未确认（规格标注首跑探查）；响应顶层键: {keys}。确认后在 config 填 points_path。")
        # prefer explicit config path
        items=[QuotaItem("points","积分",remaining=v,note=f"字段 {p}；2000积分≈¥1（第三方口径）") for p,v in found[:4]]
        return QuotaSnapshot(self.platform,self.display_name,items,source="api",
            launch_url=self.launch_url,checkin_url=self.checkin_url,
            message="签到带人机验证，须本人浏览器点签（每日500积分）")

class CodespacesAdapter(Adapter):
    platform="codespaces"; display_name="GitHub Codespaces"; launch_url="https://github.com/codespaces"
    @staticmethod
    def parse(data: dict, total_core_hours: float=180, total_storage: float=20) -> list[QuotaItem]:
        if not isinstance(data,dict) or not isinstance(data.get("usageItems"),list):
            raise ValueError("Codespaces 响应缺 usageItems 列表，未知用量不当零")
        used_ch=used_st=0.0
        for it in data["usageItems"]:
            if not isinstance(it,dict): raise ValueError("usageItems 条目不是对象")
            sku=str(it.get("sku","")); gross=_num(it.get("grossAmount"),"grossAmount")
            if "storage" in sku: used_st+=gross/0.07
            elif "compute" in sku or sku.startswith("codespaces_"): used_ch+=gross/0.09
        return [QuotaItem("core_hours","core-hours",total=total_core_hours,used=round(used_ch,2),
                          remaining=round(max(0,total_core_hours-used_ch),2),expires_at=month_end_iso(),
                          note="按自然月近似；计费周期≠自然月，以 billing 页为准"),
                QuotaItem("storage","GB-month",total=total_storage,used=round(used_st,2),
                          remaining=round(max(0,total_storage-used_st),2))]
    def fetch(self):
        api_token=self.env("token_env","GITHUB_TOKEN"); user=self.cfg.get("username")
        if not api_token or not user: return self.unconfigured("需 GITHUB_TOKEN（classic PAT）与 config username")
        t=datetime.now(timezone.utc)
        url=(f"https://api.github.com/users/{urllib.parse.quote(str(user),safe='')}/settings/billing/usage/summary"
             f"?year={t.year}&month={t.month}&product=codespaces")
        code,data=self.transport("GET",url,{"Authorization":f"Bearer {api_token}",
            "Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2026-03-10"})
        if code!=200: return self.error(f"Codespaces HTTP {code}: {str(data)[:300]}")
        try:
            items=self.parse(data,float(self.cfg.get("total_core_hours",180)),
                           float(self.cfg.get("total_storage_gb_month",20)))
        except Exception as e: return self.error(f"Codespaces 解析失败: {e}")
        return QuotaSnapshot(self.platform,self.display_name,items,
            source="api",launch_url=self.launch_url)

class CloudflareAdapter(Adapter):
    platform="cloudflare"; display_name="Cloudflare Workers"; launch_url="https://dash.cloudflare.com"
    QUERY=("query GetWorkersAnalytics($accountTag: String!, $datetimeStart: Time!, $datetimeEnd: Time!) "
           "{ viewer { accounts(filter: {accountTag: $accountTag}) { workersInvocationsAdaptive(limit: 1000, "
           "filter: {datetime_geq: $datetimeStart, datetime_leq: $datetimeEnd}) { sum { requests errors } } } } }")
    @staticmethod
    def parse(data: dict, daily_limit: int=100000) -> list[QuotaItem]:
        if not isinstance(data,dict): raise ValueError("Cloudflare 响应不是对象")
        if data.get("errors"): raise ValueError(str(data["errors"])[:300])
        accts=(((data.get("data") or {}).get("viewer") or {}).get("accounts"))
        if not isinstance(accts,list) or not accts:
            raise ValueError("Cloudflare 响应无 accounts，未知用量不当零")
        used=0
        for a in accts:
            if not isinstance(a,dict): raise ValueError("accounts 条目不是对象")
            for row in a.get("workersInvocationsAdaptive") or []:
                used+=int(_num((row.get("sum") or {}).get("requests"),"requests"))
        return [QuotaItem("requests_today","请求/天",total=daily_limit,used=used,
                          remaining=max(0,daily_limit-used),note="UTC 午夜重置，数据近实时")]
    def fetch(self):
        api_token=self.env("token_env","CLOUDFLARE_API_TOKEN"); acct=self.cfg.get("account_id")
        if not api_token or not acct: return self.unconfigured("需 CLOUDFLARE_API_TOKEN（Account Analytics Read）与 config account_id")
        today=datetime.now(timezone.utc).strftime("%Y-%m-%d")
        code,data=self.transport("POST","https://api.cloudflare.com/client/v4/graphql",
            {"Authorization":f"Bearer {api_token}"},
            {"query":self.QUERY,"variables":{"accountTag":acct,
             "datetimeStart":f"{today}T00:00:00.000Z","datetimeEnd":f"{today}T23:59:59.000Z"}})
        if code!=200: return self.error(f"Cloudflare HTTP {code}: {str(data)[:300]}")
        try: items=self.parse(data,int(self.cfg.get("daily_limit",100000)))
        except Exception as e: return self.error(f"Cloudflare: {e}")
        return QuotaSnapshot(self.platform,self.display_name,items,source="api",launch_url=self.launch_url)

def _resolve_command(cmd: list[str]) -> list[str]:
    """解析 PATH 上的可执行文件；Windows 的 npm/pip shim（.cmd/.bat）需经 cmd.exe。"""
    exe = shutil.which(cmd[0])
    if not exe:
        return cmd
    if os.name == "nt" and exe.lower().endswith((".cmd", ".bat")):
        return [os.environ.get("COMSPEC", "cmd.exe"), "/c", exe, *cmd[1:]]
    return [exe, *cmd[1:]]

def run_cli(cmd: list[str], env_extra: dict | None = None, timeout: int = 60) -> tuple[int,str]:
    if not isinstance(cmd,list) or not cmd or not all(isinstance(c,str) for c in cmd):
        return 2, "command 配置必须是字符串列表"
    env=dict(os.environ); env.update(env_extra or {})
    try:
        p=subprocess.run(_resolve_command(cmd),capture_output=True,text=True,
                         encoding="utf-8",errors="replace",timeout=timeout,env=env)
        return p.returncode,(p.stdout or "")+(p.stderr or "")
    except FileNotFoundError: return 127,f"command not found: {cmd[0]}"
    except subprocess.TimeoutExpired: return 124,f"timeout: {' '.join(cmd)}"

class KaggleAdapter(Adapter):
    platform="kaggle"; display_name="Kaggle"; launch_url="https://www.kaggle.com/notebooks"
    @staticmethod
    def parse(text: str) -> list[QuotaItem]:
        if "No quota" in text: return []
        data=json.loads(text)
        if isinstance(data,list): rows=data
        elif isinstance(data,dict):
            rows=data.get("quotas", data.get("data"))
            if rows is None: rows=[data]
        else: raise ValueError("Kaggle 响应不是对象/列表")
        if not isinstance(rows,list): raise ValueError("Kaggle quotas/data 不是列表")
        items=[]
        for r in rows:
            if not isinstance(r,dict): raise ValueError("Kaggle 配额条目不是对象")
            def opt(k): return _num(r[k],k) if r.get(k) is not None else None
            items.append(QuotaItem(str(r.get("resource","GPU")).lower()+"_hours","小时/周",
                total=opt("total"),used=opt("used"),remaining=opt("remaining"),
                expires_at=r.get("refreshAt"),raw=r))
        return items
    def fetch(self):
        cmd=self.cfg.get("command",["kaggle","quota","--format","json"])
        code,out=run_cli(cmd)
        if code!=0: return self.error(f"kaggle quota 失败({code}): {out[:300]}（需 pip install kaggle 并配 KAGGLE_API_TOKEN）")
        try: items=self.parse(out)
        except Exception as e: return self.error(f"Kaggle 解析失败: {e}; raw={out[:200]}")
        return QuotaSnapshot(self.platform,self.display_name,items,source="cli",launch_url=self.launch_url)

class RailwayAdapter(Adapter):
    platform="railway"; display_name="Railway"; launch_url="https://railway.com/workspace/usage"
    @staticmethod
    def parse(text: str, included: float=5.0) -> list[QuotaItem]:
        data=json.loads(text)
        cands=[]
        def find(obj,path=""):
            if isinstance(obj,dict):
                for k,v in obj.items():
                    p=f"{path}.{k}" if path else k
                    if (isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)
                            and re.search(r"usage|cost|spent",k,re.I) and "limit" not in k.lower()):
                        cands.append((p,float(v)))
                    find(v,p)
            elif isinstance(obj,list):
                for i,v in enumerate(obj): find(v,f"{path}[{i}]")
        find(data)
        if not cands: raise ValueError("usage 字段未找到（规格标注 --json 字段首跑确认）")
        if len({v for _,v in cands})>1:
            raise ValueError(f"usage 候选字段有歧义 {[p for p,_ in cands]}，首跑确认后在 config 填 usage_path")
        used=cands[0][1]
        return [QuotaItem("credits","USD/月",total=included,used=used,
                          remaining=round(max(0,included-used),4),expires_at=month_end_iso(),raw=data)]
    def fetch(self):
        cmd=self.cfg.get("command",["railway","usage","--json"])
        code,out=run_cli(cmd)
        if code!=0: return self.unconfigured(f"railway CLI 不可用({code}): {out[:200]}；装 CLI 并 railway login 后重试")
        try:
            if self.cfg.get("usage_path"):
                d=json.loads(out); cur=d
                for part in str(self.cfg["usage_path"]).split("."):
                    cur=cur.get(part) if isinstance(cur,dict) else None
                used=_num(cur,"usage_path"); inc=float(self.cfg.get("included_usd",5))
                items=[QuotaItem("credits","USD/月",total=inc,used=used,
                    remaining=round(max(0,inc-used),4),expires_at=month_end_iso(),raw=d)]
            else:
                items=self.parse(out,float(self.cfg.get("included_usd",5)))
        except Exception as e:
            return QuotaSnapshot(self.platform,self.display_name,source="cli",
                status="needs_field_confirmation",launch_url=self.launch_url,message=str(e))
        return QuotaSnapshot(self.platform,self.display_name,items,source="cli",launch_url=self.launch_url)

class ModalAdapter(Adapter):
    platform="modal"; display_name="Modal"; launch_url="https://modal.com/settings/usage"
    def fetch(self):
        if not (os.environ.get("MODAL_TOKEN_ID") and os.environ.get("MODAL_TOKEN_SECRET")):
            return self.unconfigured("需 MODAL_TOKEN_ID/MODAL_TOKEN_SECRET；无 REST，SDK 降级，失败跳转 Dashboard")
        try:
            import modal  # type: ignore
            s=modal.Workspace.from_context().billing.summary()
            used=_num(s.metered_cost,"metered_cost"); included=float(self.cfg.get("included_usd",30))
            return QuotaSnapshot(self.platform,self.display_name,
                [QuotaItem("credits","USD/月",total=included,used=used,
                           remaining=round(max(0,included-used),4),expires_at=month_end_iso(),
                           note="估算：官方不暴露剩余 credit")],source="sdk",launch_url=self.launch_url)
        except Exception as e:
            return QuotaSnapshot(self.platform,self.display_name,source="sdk",status="error",stale=True,
                launch_url=self.launch_url,message=f"Modal SDK 失败（Starter billing 可用性未核实）: {e}；降级跳转 Dashboard")
