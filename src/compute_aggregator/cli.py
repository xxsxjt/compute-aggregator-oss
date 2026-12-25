from __future__ import annotations
import argparse, json, sys
from .registry import load_config, collect
from .alerts import build_alerts
from .server import serve, demo_snapshots

def _utf8_stdio():
    """Windows 重定向/旧控制台默认不是 UTF-8，避免输出中文或 JSON 时报编码错。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass

def main(argv=None):
    _utf8_stdio()
    p=argparse.ArgumentParser(prog="compute-aggregator",description="多平台免费/低价算力额度聚合看板")
    p.add_argument("--config",default="config.toml")
    sub=p.add_subparsers(dest="cmd",required=True)
    c=sub.add_parser("collect",help="采集并输出 JSON"); c.add_argument("--only",nargs="*")
    s=sub.add_parser("serve",help="启动本地看板"); s.add_argument("--host",default="127.0.0.1")
    s.add_argument("--port",type=int,default=8765); s.add_argument("--demo",action="store_true")
    s.add_argument("--allow-remote",action="store_true",help="允许绑定非回环地址（无认证，慎用）")
    args=p.parse_args(argv)
    config={} if (args.cmd=="serve" and args.demo) else load_config(args.config)
    if args.cmd=="collect":
        snaps=collect(config,args.only)
        print(json.dumps({"snapshots":[x.to_dict() for x in snaps],"alerts":build_alerts(snaps)},
                         ensure_ascii=False,indent=2))
    elif args.cmd=="serve":
        serve(config,args.host,args.port,args.demo,args.allow_remote)
if __name__=="__main__": main()
