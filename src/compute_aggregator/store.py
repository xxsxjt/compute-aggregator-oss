from __future__ import annotations
import json, os, subprocess, tempfile, threading
from pathlib import Path

# 每平台授权入口：kind=token 粘 token；manual 手动录入；cli 本地 CLI 登录；jump 只跳转
AUTH_INFO = {
 "cnb": {"kind":"token","login_url":"https://cnb.cool","token_url":"https://cnb.cool/profile/token",
   "hint":"登录 CNB 后在个人设置创建访问令牌（scope 需 group-resource:r），再把顶级组织 slug 一并填回。",
   "fields":[("token","CNB_TOKEN","password"),("slug","顶级组织 slug","text")]},
 "autodl": {"kind":"token","login_url":"https://www.autodl.com/login",
   "token_url":"https://www.autodl.com/console/token",
   "hint":"登录 AutoDL 后在控制台创建开发者 Token，粘回即可。","fields":[("token","AUTODL_TOKEN","password")]},
 "rainyun": {"kind":"token","login_url":"https://app.rainyun.com","token_url":"https://app.rainyun.com/account/settings",
   "hint":"登录雨云后在账户设置创建 API Key（rainyun_pat_），粘回即可。签到仍需本人浏览器点签。",
   "fields":[("token","RAINYUN_API_KEY","password")]},
 "cloudflare": {"kind":"token","login_url":"https://dash.cloudflare.com/login",
   "token_url":"https://dash.cloudflare.com/profile/api-tokens",
   "hint":"创建 API Token（权限 Account Analytics Read），并填 Account ID（控制台右侧栏）。",
   "fields":[("token","CLOUDFLARE_API_TOKEN","password"),("account_id","Account ID","text")]},
 "kaggle": {"kind":"token","login_url":"https://www.kaggle.com/account/login",
   "token_url":"https://www.kaggle.com/settings",
   "hint":"Settings 里 Create New Token，把 token 粘回（本机需 pip install kaggle）。",
   "fields":[("token","KAGGLE_API_TOKEN","password")]},
 "codespaces": {"kind":"token","login_url":"https://github.com/login",
   "token_url":"https://github.com/settings/tokens",
   "hint":"创建 classic PAT（需 billing 读取权限），填 GitHub 用户名一并粘回。",
   "fields":[("token","GITHUB_TOKEN (classic PAT)","password"),("username","GitHub 用户名","text")]},
 "modal": {"kind":"token","login_url":"https://modal.com/login","token_url":"https://modal.com/settings/tokens",
   "hint":"创建 Token，填 Token ID 与 Secret（本机需 pip install modal）。",
   "fields":[("token_id","MODAL_TOKEN_ID","text"),("token_secret","MODAL_TOKEN_SECRET","password")]},
 "railway": {"kind":"cli","login_url":"https://railway.com/login","token_url":"https://railway.com/workspace/usage",
   "hint":"Railway 用本地 CLI 登录态：本机执行 railway login 后点下方刷新验证。","fields":[]},
 "cloudstudio": {"kind":"manual","login_url":"https://cloudstudio.net","token_url":"https://cloudstudio.net",
   "hint":"登录后在资源管理看剩余机时，填回下方表单；每日登录领 2 机时。","fields":[]},
 "modelscope": {"kind":"manual","login_url":"https://modelscope.cn/login","token_url":"https://modelscope.cn",
   "hint":"登录魔搭看魔粒余额（每日登录自动发 250 短期魔粒，24h 过期），填回下方表单。","fields":[]},
 "aistudio": {"kind":"manual","login_url":"https://aistudio.baidu.com","token_url":"https://aistudio.baidu.com",
   "hint":"登录 AI Studio 看算力点（每日运行项目送 8 点），填回下方表单。","fields":[]},
 "openi": {"kind":"manual","login_url":"https://openi.pcl.ac.cn","token_url":"https://openi.pcl.ac.cn",
   "hint":"登录 OpenI 签到后看积分，填回下方表单。","fields":[]},
 "amd": {"kind":"manual","login_url":"https://www.amd.com/zh-cn/developer.html",
   "token_url":"https://www.amd.com/zh-cn/developer.html",
   "hint":"AMD 开发者计划 credits（rcc credits status 可查），填回下方表单。","fields":[]},
 "colab": {"kind":"jump","login_url":"https://colab.research.google.com",
   "token_url":"https://colab.research.google.com","hint":"Colab 无余额接口，只跳转查看。","fields":[]},
}
TOKEN_ENV = {"cnb":"CNB_TOKEN","autodl":"AUTODL_TOKEN","rainyun":"RAINYUN_API_KEY",
             "cloudflare":"CLOUDFLARE_API_TOKEN","kaggle":"KAGGLE_API_TOKEN",
             "codespaces":"GITHUB_TOKEN"}
CFG_FIELDS = {"cnb":["slug"],"cloudflare":["account_id"],"codespaces":["username"]}

def secrets_path(config: dict) -> Path:
    return Path(config.get("secrets_file","secrets.json")).expanduser()

def load_secrets(config: dict) -> dict:
    p = secrets_path(config)
    if not p.exists(): return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}

_LOCK = threading.Lock()

def _load_strict(p: Path) -> dict:
    if not p.exists(): return {}
    d = json.loads(p.read_text(encoding="utf-8"))  # 损坏则抛错，绝不静默覆盖
    if not isinstance(d, dict): raise ValueError("secrets 文件根节点不是对象")
    return d

def _harden_windows_acl(path: Path) -> None:
    """Windows 上 os.chmod 无法表达 0600；尽力用 icacls 去掉继承并只保留当前用户 ACE。

    失败时静默降级（不阻塞保存），安全边界仍需依靠用户目录 ACL；
    更高保证请优先使用环境变量或外部 vault，不要把长期凭证只落在文本文件。
    """
    if os.name != "nt":
        return
    user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    if not user:
        return
    try:
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:(F)"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=10, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pass

def atomic_write_600(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=p.name + ".", suffix=".tmp")
    try:
        fchmod = getattr(os, "fchmod", None)
        if fchmod is not None:
            try: fchmod(fd, 0o600)  # Windows 无 fchmod
            except OSError: pass
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, p)
        if os.name == "nt":
            _harden_windows_acl(p)
        else:
            os.chmod(p, 0o600)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise

def save_secret(config: dict, platform: str, entry: dict) -> Path:
    p = secrets_path(config)
    with _LOCK:
        data = _load_strict(p)
        merged = dict(data.get(platform) or {})
        merged.update({k:v for k,v in entry.items() if v not in (None,"")})
        data[platform] = merged
        atomic_write_600(p, json.dumps(data, ensure_ascii=False, indent=2))
    return p

def apply_secrets(config: dict) -> dict:
    """把 secrets 注入环境变量与平台 cfg（进程内），返回合并后的 config 副本。"""
    import copy
    cfg = copy.deepcopy(config)
    secrets = load_secrets(cfg)
    platforms = cfg.setdefault("platforms", {})
    for platform, entry in secrets.items():
        if not isinstance(entry, dict): continue
        pcfg = platforms.setdefault(platform, {})
        if not isinstance(pcfg, dict): continue
        env_name = TOKEN_ENV.get(platform)
        if env_name and entry.get("token"):
            os.environ[env_name] = str(entry["token"])
        if platform == "modal":
            if entry.get("token_id"): os.environ["MODAL_TOKEN_ID"] = str(entry["token_id"])
            if entry.get("token_secret"): os.environ["MODAL_TOKEN_SECRET"] = str(entry["token_secret"])
        for f in CFG_FIELDS.get(platform, []):
            if entry.get(f): pcfg[f] = entry[f]
    return cfg
