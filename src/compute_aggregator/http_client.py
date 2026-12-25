from __future__ import annotations
import ipaddress, json, urllib.request, urllib.error, urllib.parse
from typing import Any, Callable

Transport = Callable[..., tuple[int, Any]]
MAX_RESPONSE_BYTES = 2 * 1024 * 1024

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # 不跟随重定向，避免凭证被带到其他主机

_OPENER = urllib.request.build_opener(_NoRedirect())

def _check_url(url: str) -> None:
    p = urllib.parse.urlparse(url)
    host = (p.hostname or "").lower()
    if p.scheme != "https" and host not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError(f"只允许 https 请求: {url}")
    if not host:
        raise ValueError(f"URL 缺少主机: {url}")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return
    if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved) \
            and host not in ("127.0.0.1", "::1"):
        raise ValueError(f"拒绝请求内网/保留地址: {host}")

def _read_capped(resp) -> str:
    raw = resp.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError(f"响应超过 {MAX_RESPONSE_BYTES} 字节上限，已中止")
    return raw.decode("utf-8", "replace")

def http_json(method: str, url: str, headers: dict | None = None,
              body: Any = None, timeout: float = 30) -> tuple[int, Any]:
    _check_url(url)
    data = None
    h = {"Accept": "application/json", "User-Agent": "compute-aggregator/0.1"}
    if headers: h.update(headers)
    if body is not None:
        data = json.dumps(body).encode()
        h.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            raw = _read_capped(r)
            if not raw:
                return r.status, {}
            try:
                return r.status, json.loads(raw)
            except json.JSONDecodeError:
                raise ValueError(f"HTTP {r.status} 返回非 JSON 响应: {raw[:200]}")
    except urllib.error.HTTPError as e:
        raw = _read_capped(e)
        try: parsed = json.loads(raw)
        except Exception: parsed = {"error": raw[:500]}
        return e.code, parsed

def http_text(url: str, headers: dict | None = None, timeout: float = 30) -> tuple[int, str]:
    _check_url(url)
    h = {"User-Agent": "compute-aggregator/0.1"}
    if headers: h.update(headers)
    req = urllib.request.Request(url, headers=h)
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            return r.status, _read_capped(r)
    except urllib.error.HTTPError as e:
        return e.code, _read_capped(e)
