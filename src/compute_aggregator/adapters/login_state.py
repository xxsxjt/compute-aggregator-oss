from __future__ import annotations
import json, math, os, re
from datetime import date
from pathlib import Path
from .base import Adapter
from ..models import QuotaSnapshot, QuotaItem
from ..http_client import http_text

# 登录态平台：无官方额度 API。骨架 = 手动录入文件 + 文本锚点抓取（cookie 经环境变量注入，
# 建议用持久化浏览器 profile 导出；抓不到降级 manual + stale，绝不编数字）。
LOGIN_PLATFORMS = {
 "cloudstudio": ("腾讯云 Cloud Studio","https://cloudstudio.net","机时","每日登录领2机时(7天有效)；耗尽自动转按量扣费，余额<2强提醒；用完手动停止"),
 "modelscope": ("魔搭 ModelScope","https://modelscope.cn","魔粒","每日登录自动发250短期魔粒(24h过期)"),
 "aistudio": ("百度 AI Studio","https://aistudio.baidu.com","算力点","每日运行项目送8点，跳转手动运行"),
 "openi": ("OpenI 启智社区","https://openi.pcl.ac.cn","积分","每日签到换A100/V100，规则以页面为准"),
 "amd": ("AMD 中国 AI 开发者计划","https://www.amd.com/zh-cn/developer.html","credits","rcc credits status 查额度；积分兑换每日≤20分"),
}

def _opt_num(v):
    if v is None: return None
    if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v):
        raise ValueError(f"手动录入数值不合法: {v!r}")
    return float(v)

class LoginStateAdapter(Adapter):
    def __init__(self, platform: str, cfg=None, transport=None, text_transport=http_text):
        super().__init__(cfg, transport)
        self.platform=platform
        self.display_name,self.launch_url,self.unit,self.hint=LOGIN_PLATFORMS[platform]
        self.checkin_url=self.launch_url
        self.text_transport=text_transport
    def fetch(self):
        cfg=self.cfg
        manual_file=cfg.get("manual_file")
        items=[]; checked=None; msg=self.hint; source="manual"; stale=False
        configured=False; failure=None
        if manual_file:
            configured=True
            p=Path(manual_file).expanduser()
            if not p.exists():
                # 默认 manual/<platform>.json 不存在 = 还没录入，不算故障
                if cfg.get("manual_file_explicit"):
                    failure=f"手动录入文件不存在: {manual_file}"; stale=True
                else:
                    configured=False
            else:
                try:
                    d=json.loads(p.read_text(encoding="utf-8"))
                    if not isinstance(d,dict): raise ValueError("手动录入文件不是对象")
                    items=[QuotaItem(i.get("kind","balance"),i.get("unit",self.unit),
                            total=_opt_num(i.get("total")),used=_opt_num(i.get("used")),
                            remaining=_opt_num(i.get("remaining")),
                            expires_at=i.get("expires_at"),note=i.get("note"))
                           for i in d.get("items",[]) if isinstance(i,dict)]
                    # 签到状态必须带日期；无日期的旧布尔值按未知处理，避免跨日沿用
                    cdate=d.get("checked_in_date")
                    if cdate:
                        checked = (str(cdate)[:10] == date.today().isoformat())
                    elif d.get("checked_in_today") is not None:
                        checked=None
                except Exception as e:
                    stale=True; failure=f"手动录入文件解析失败: {e}"
        # 可选锚点抓取：config scrape_url + anchor 正则（含一个捕获组为数字），cookie_env 注入
        if cfg.get("scrape_url") and cfg.get("anchor"):
            configured=True
            headers={}
            cookie_value=os.environ.get(cfg.get("cookie_env","")) if cfg.get("cookie_env") else None
            if cookie_value: headers["Cookie"]=cookie_value
            try:
                code,text=self.text_transport(cfg["scrape_url"],headers)
                m=re.search(cfg["anchor"],text)
                if code==200 and m:
                    items=[QuotaItem("balance",self.unit,remaining=float(m.group(1).replace(",","")),
                                     note="文本锚点抓取，首跑需人工核对")]
                    source="dom-scrape"; stale=False; failure=None
                else:
                    stale=True; failure=f"抓取失败/登录可能失效(HTTP {code})，保留手动值"
            except Exception as e:
                stale=True; failure=f"抓取异常 {e}，保留手动值"
        if items:
            status="ok"; msg=f"{failure}；{self.hint}" if failure else self.hint
        elif configured and failure:
            status="error"; msg=f"{failure}；{self.hint}"
        elif configured:
            status="unconfigured"; msg=f"已配置但无数据。{self.hint}"
        else:
            status="unconfigured"; msg=f"未配置手动录入/抓取。{self.hint}"
        return QuotaSnapshot(self.platform,self.display_name,items,source=source,stale=stale,
            status=status,message=msg,launch_url=cfg.get("launch_url",self.launch_url),
            checkin_url=cfg.get("checkin_url",self.checkin_url),checked_in_today=checked)

class ColabAdapter(Adapter):
    platform="colab"; display_name="Google Colab"; launch_url="https://colab.research.google.com"
    def fetch(self):
        return QuotaSnapshot(self.platform,self.display_name,source="jump",status="jump_only",
            launch_url=self.launch_url,
            message="无 CU 余额接口，免费限额不公布；只跳转。剩余 CU 在 colab signup 页登录查看")
