from __future__ import annotations
import html, json, math, os, urllib.parse
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from .registry import collect, ALL_PLATFORMS
from .alerts import build_alerts
from .models import QuotaSnapshot, QuotaItem
from .store import AUTH_INFO, save_secret, atomic_write_600
from .adapters.login_state import LOGIN_PLATFORMS

DISPLAY = {"cnb":"腾讯云 CNB","autodl":"AutoDL","rainyun":"雨云","codespaces":"GitHub Codespaces",
 "cloudflare":"Cloudflare Workers","kaggle":"Kaggle","railway":"Railway","modal":"Modal",
 "colab":"Google Colab", **{k:v[0] for k,v in LOGIN_PLATFORMS.items()}}

def demo_snapshots() -> list[QuotaSnapshot]:
    return [
      QuotaSnapshot("cnb","腾讯云 CNB",[QuotaItem("dev_cpu","核时",total=1600,remaining=1200)],source="api",launch_url="https://cnb.cool"),
      QuotaSnapshot("kaggle","Kaggle",[QuotaItem("gpu_hours","小时/周",total=30,used=5,remaining=25)],source="cli",launch_url="https://www.kaggle.com/notebooks"),
      QuotaSnapshot("cloudstudio","腾讯云 Cloud Studio",[QuotaItem("balance","机时",remaining=1.5)],source="manual",launch_url="https://cloudstudio.net",checkin_url="https://cloudstudio.net",checked_in_today=False),
      QuotaSnapshot("colab","Google Colab",source="jump",status="jump_only",launch_url="https://colab.research.google.com",message="无余额接口，只跳转"),
    ]

STYLE = """body{font-family:system-ui,sans-serif;margin:24px;background:#111;color:#eee}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:16px}
.card{background:#1c1c1e;border:1px solid #333;border-radius:12px;padding:16px}
table{width:100%;border-collapse:collapse;font-size:14px}td,th{padding:4px;text-align:left;border-bottom:1px solid #333}
.badge{font-size:12px;background:#333;border-radius:8px;padding:2px 8px;margin-left:6px}
.msg{color:#aaa;font-size:13px}a{color:#6ab0ff}.warn{color:#ffb340}.error{color:#ff6b6b}
.btn{display:inline-block;background:#2b5cff;color:#fff;border:0;border-radius:8px;padding:6px 14px;cursor:pointer;text-decoration:none}
input,select{display:block;width:100%;box-sizing:border-box;margin:4px 0 12px;padding:8px;border-radius:8px;border:1px solid #444;background:#222;color:#eee}
label{font-size:13px;color:#ccc}.ok{color:#4ade80}.fail{color:#ff6b6b}"""

def _safe_url(u: str | None) -> str | None:
    if not u: return None
    try:
        if urllib.parse.urlparse(u).scheme in ("http","https"):
            return u
    except ValueError:
        return None
    return None

def render_html(snaps, alerts) -> str:
    cards=[]
    for s in snaps:
        def num(v):
            return html.escape(str(v)) if isinstance(v,(int,float)) and not isinstance(v,bool) else "—"
        rows="".join(f"<tr><td>{html.escape(i.kind)}</td><td>{num(i.remaining)}</td>"
                     f"<td>{num(i.used)}</td><td>{num(i.total)}</td>"
                     f"<td>{html.escape(i.unit)}</td><td>{html.escape(i.expires_at or '')}</td></tr>" for i in s.items)
        launch=_safe_url(s.launch_url); checkin=_safe_url(s.checkin_url)
        link=f'<a href="{html.escape(launch)}" target="_blank" rel="noopener">打开平台</a>' if launch else ""
        check=f' · <a href="{html.escape(checkin)}" target="_blank" rel="noopener">去签到/领取</a>' if checkin else ""
        setup=f' · <a class="btn" href="/setup/{html.escape(s.platform)}">登录/授权</a>' if s.platform in AUTH_INFO else ""
        cards.append(f"""<section class="card"><h2>{html.escape(s.display_name)}
          <span class="badge">{html.escape(s.status)}</span><span class="badge">{html.escape(s.source)}</span></h2>
          <p class="msg">{html.escape(s.message or '')}</p>
          <table><tr><th>资源</th><th>剩余</th><th>已用</th><th>总量</th><th>单位</th><th>过期</th></tr>{rows}</table>
          <p>{link}{check}{setup}</p><p class="msg">{html.escape(s.fetched_at)}</p></section>""")
    alert_html="".join(
        f'<li class="{html.escape(a["level"])}">{html.escape(a["text"])}'
        + (f' <a href="{html.escape(_safe_url(a.get("url")))}" target="_blank" rel="noopener">前往</a>'
           if _safe_url(a.get("url")) else "") + "</li>"
        for a in alerts) or "<li>无告警</li>"
    return f"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>算力聚合看板</title><style>{STYLE}</style></head><body><h1>算力聚合看板</h1>
<h3>告警</h3><ul>{alert_html}</ul><div class="grid">{''.join(cards)}</div></body></html>"""

def render_setup(platform: str) -> str:
    info = AUTH_INFO[platform]
    name = DISPLAY.get(platform, platform)
    fields = ""
    if info["kind"] == "token":
        for fname, label, ftype in info["fields"]:
            fields += (f'<label>{html.escape(label)}'
                       f'<input name="{html.escape(fname)}" type="{ftype}" autocomplete="off"></label>')
    elif info["kind"] == "manual":
        unit = LOGIN_PLATFORMS[platform][2]
        fields = f"""<label>剩余（{html.escape(unit)}）<input name="remaining" type="number" step="any" required></label>
<label>总量（可选）<input name="total" type="number" step="any"></label>
<label>已用（可选）<input name="used" type="number" step="any"></label>
<label>过期时间（可选，如 2026-12-31T23:59:59+08:00）<input name="expires_at" type="text"></label>
<label>今日已签到/已领取<select name="checked_in"><option value="">未知</option>
<option value="true">是</option><option value="false">否</option></select></label>"""
    form = ""
    if info["kind"] in ("token","manual","cli"):
        btn = "保存并刷新状态" if info["kind"] != "cli" else "刷新验证"
        form = f"""<form id="f" method="post" action="/api/setup/{platform}">{fields}<button class="btn" type="submit">{btn}</button></form>
<p id="result"></p><pre id="detail" class="msg"></pre>
<script>
document.getElementById('f').addEventListener('submit', async (e) => {{
  e.preventDefault();
  const el = document.getElementById('result');
  el.textContent = '处理中…'; el.className = '';
  document.getElementById('detail').textContent = '';
  try {{
    const data = Object.fromEntries(new FormData(e.target).entries());
    const r = await fetch('/api/setup/{platform}', {{method:'POST',
      headers:{{'Content-Type':'application/json'}}, body: JSON.stringify(data)}});
    const j = await r.json();
    el.textContent = j.ok ? '✅ 成功：' + j.message : '❌ 失败：' + j.message;
    el.className = j.ok ? 'ok' : 'fail';
    document.getElementById('detail').textContent =
      j.snapshot ? JSON.stringify(j.snapshot, null, 2) : '';
  }} catch (err) {{
    el.textContent = '❌ 失败：请求异常 ' + err; el.className = 'fail';
  }}
}});
</script>"""
    return f"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>{html.escape(name)} 登录/授权</title><style>{STYLE}</style></head><body>
<p><a href="/">← 返回看板</a></p><h1>{html.escape(name)} 登录/授权</h1>
<p>{html.escape(info['hint'])}</p>
<p><a class="btn" href="{html.escape(info['login_url'])}" target="_blank" rel="noopener">① 打开平台登录</a>
<a class="btn" href="{html.escape(info['token_url'])}" target="_blank" rel="noopener">② 创建/查看 Token</a></p>
{form}
<p class="msg">凭证只存本机 secrets.json（权限 600，已 gitignore），不进仓库、不回显。</p>
</body></html>"""

def _save_manual(config: dict, platform: str, data: dict) -> None:
    def num(k):
        v = data.get(k)
        if v in (None, ""): return None
        f = float(v)
        if not math.isfinite(f): raise ValueError(f"{k} 不是有限数值")
        return f
    item = {"kind":"balance","unit":LOGIN_PLATFORMS[platform][2],
            "remaining":num("remaining"),"total":num("total"),"used":num("used"),
            "expires_at":data.get("expires_at") or None}
    if item["remaining"] is None:
        raise ValueError("剩余不能为空")
    doc = {"items":[item]}
    checked = data.get("checked_in")
    if checked in ("true", True):
        doc["checked_in_date"] = date.today().isoformat()
        doc["checked_in_today"] = True
    elif checked in ("false", False):
        doc["checked_in_date"] = "1970-01-01"
        doc["checked_in_today"] = False
    pcfg = (config.get("platforms") or {}).get(platform) or {}
    path = Path(pcfg.get("manual_file") or os.path.join("manual", f"{platform}.json")).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_600(path, json.dumps(doc, ensure_ascii=False, indent=2))

def handle_setup(config: dict, platform: str, data: dict) -> dict:
    if platform not in AUTH_INFO:
        return {"ok":False,"message":f"未知平台 {platform}"}
    info = AUTH_INFO[platform]
    try:
        if info["kind"] == "token":
            entry = {f: str(data.get(f,"")).strip() for f,_,_ in info["fields"]}
            if not any(entry.values()):
                return {"ok":False,"message":"没有填任何字段"}
            save_secret(config, platform, entry)
        elif info["kind"] == "manual":
            _save_manual(config, platform, data)
    except Exception as e:
        return {"ok":False,"message":f"保存失败: {e}"}
    snaps = collect(config, only=[platform])
    snap = snaps[0] if snaps else None
    ok = bool(snap) and snap.status in ("ok","jump_only","needs_field_confirmation")
    msg = (f"已保存，{DISPLAY.get(platform,platform)} 状态 {snap.status}"
           + (f"：{snap.message}" if snap and snap.message else "")) if snap else "采集无结果"
    return {"ok":ok,"message":msg,"snapshot":snap.to_dict() if snap else None}

def make_handler(config: dict, demo: bool=False):
    class H(BaseHTTPRequestHandler):
        def log_message(self,*a): pass
        def _send(self, code, body: bytes, ctype: str):
            self.send_response(code); self.send_header("Content-Type",ctype)
            self.send_header("Content-Length",str(len(body))); self.end_headers()
            self.wfile.write(body)
        def do_GET(self):
            path = urllib.parse.urlparse(self.path).path
            if path.startswith("/setup/"):
                platform = path[len("/setup/"):]
                if platform in AUTH_INFO:
                    self._send(200, render_setup(platform).encode(), "text/html; charset=utf-8")
                else:
                    self._send(404, b"unknown platform", "text/plain")
                return
            if path not in ("/","/index.html","/api/snapshots"):
                self._send(404, b"not found", "text/plain"); return
            snaps=demo_snapshots() if demo else collect(config)
            alerts=build_alerts(snaps)
            if path == "/api/snapshots":
                body=json.dumps({"snapshots":[s.to_dict() for s in snaps],"alerts":alerts},ensure_ascii=False).encode()
                self._send(200, body, "application/json; charset=utf-8")
            else:
                self._send(200, render_html(snaps,alerts).encode(), "text/html; charset=utf-8")
        def do_POST(self):
            path = urllib.parse.urlparse(self.path).path
            if not path.startswith("/api/setup/"):
                self._send(404, b"not found", "text/plain"); return
            host = (self.headers.get("Host") or "").rsplit(":",1)[0].strip("[]").lower()
            if host not in ("127.0.0.1","localhost","::1"):
                self._send(403, b'{"ok":false,"message":"host not allowed"}',
                           "application/json; charset=utf-8"); return
            origin = self.headers.get("Origin")
            if origin and urllib.parse.urlparse(origin).netloc != self.headers.get("Host"):
                self._send(403, b'{"ok":false,"message":"cross-origin refused"}',
                           "application/json; charset=utf-8"); return
            try: length = int(self.headers.get("Content-Length") or 0)
            except ValueError: length = -1
            if length < 0:
                self._send(400, b'{"ok":false,"message":"bad content-length"}',
                           "application/json; charset=utf-8"); return
            if length > 65536:
                self._send(413, b'{"ok":false,"message":"body too large"}',
                           "application/json; charset=utf-8"); return
            raw = self.rfile.read(length) if length else b"{}"
            try:
                if "application/json" in (self.headers.get("Content-Type") or ""):
                    data = json.loads(raw or b"{}")
                else:
                    data = {k:v[0] for k,v in urllib.parse.parse_qs(raw.decode()).items()}
                if not isinstance(data, dict): raise ValueError("body 不是对象")
            except Exception as e:
                self._send(400, json.dumps({"ok":False,"message":f"请求解析失败: {e}"},
                           ensure_ascii=False).encode(), "application/json; charset=utf-8"); return
            result = handle_setup(config, path[len("/api/setup/"):], data)
            self._send(200, json.dumps(result, ensure_ascii=False).encode(),
                       "application/json; charset=utf-8")
    return H

def serve(config: dict, host="127.0.0.1", port=8765, demo=False, allow_remote=False):
    if host not in ("127.0.0.1","localhost","::1") and not allow_remote:
        raise SystemExit(f"拒绝绑定非回环地址 {host}：看板含凭证录入且无认证，"
                         "确需远程请加 --allow-remote 并自行做访问控制")
    srv=ThreadingHTTPServer((host,port),make_handler(config,demo))
    print(f"算力聚合看板 http://{host}:{port} (demo={demo})", flush=True)
    srv.serve_forever()
