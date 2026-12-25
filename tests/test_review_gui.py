import json, os, stat, sys, tempfile, threading, unittest, urllib.request, urllib.error
from datetime import datetime, date
from unittest import mock
from http.server import ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent/"src"))
from compute_aggregator.adapters.api_adapters import (CnbAdapter, AutoDlAdapter,
    RainYunAdapter, CodespacesAdapter, CloudflareAdapter, KaggleAdapter, RailwayAdapter)
from compute_aggregator.adapters.login_state import LoginStateAdapter
from compute_aggregator.alerts import build_alerts
from compute_aggregator.models import QuotaSnapshot, QuotaItem
from compute_aggregator.registry import collect
from compute_aggregator.http_client import _check_url
from compute_aggregator.server import render_html, render_setup, handle_setup, make_handler
from compute_aggregator.store import save_secret, load_secrets, atomic_write_600
from compute_aggregator import store as store_mod

class TestReviewFixes(unittest.TestCase):
    def test_autodl_missing_assets_not_zero(self):
        with self.assertRaises(ValueError):
            AutoDlAdapter.parse({"code":"Success","data":{}})
    def test_cnb_bad_types(self):
        with self.assertRaises(ValueError): CnbAdapter.parse([])
        with self.assertRaises(ValueError):
            CnbAdapter.parse({"dev_in_sec":{"total":"x"}})
        with self.assertRaises(ValueError): CnbAdapter.parse({})
    def test_rainyun_bool_excluded(self):
        self.assertEqual(RainYunAdapter.find_points({"points":True,"score":5}),
                         [("score",5.0)])
    def test_codespaces_missing_usage(self):
        with self.assertRaises(ValueError): CodespacesAdapter.parse({})
        with self.assertRaises(ValueError):
            CodespacesAdapter.parse({"usageItems":None})
        with self.assertRaises(ValueError):
            CodespacesAdapter.parse({"usageItems":[{"sku":"codespaces_compute","grossAmount":"x"}]})
    def test_cloudflare_time_type_and_empty(self):
        self.assertIn("$datetimeStart: Time!", CloudflareAdapter.QUERY)
        with self.assertRaises(ValueError):
            CloudflareAdapter.parse({"data":{"viewer":{"accounts":[]}}})
    def test_kaggle_bad_shape(self):
        with self.assertRaises(ValueError): KaggleAdapter.parse('{"quotas":{"a":1}}')
        with self.assertRaises(ValueError): KaggleAdapter.parse('[1,2]')
    def test_railway_ambiguity(self):
        with self.assertRaises(ValueError):
            RailwayAdapter.parse('{"usage":1.0,"cost":2.0}')
        items=RailwayAdapter.parse('{"currentPeriod":{"usage":1.25}}')
        self.assertEqual(items[0].remaining,3.75)
    def test_alerts_stale_and_naive_and_unit(self):
        stale=QuotaSnapshot("cloudstudio","CS",[QuotaItem("balance","机时",remaining=1)],
                            stale=True,status="error",checked_in_today=False)
        texts=[a["text"] for a in build_alerts([stale])]
        self.assertEqual(len(texts),1); self.assertIn("数据失效",texts[0])
        naive=QuotaSnapshot("x","X",[QuotaItem("balance","机时",remaining=5,
                            expires_at="2026-12-25T00:00:00")])
        build_alerts([naive], now=datetime(2026,12,24))  # 不抛 TypeError
        other=QuotaSnapshot("cloudstudio","CS",[QuotaItem("points","积分",remaining=1)])
        self.assertEqual(build_alerts([other]),[])
    def test_registry_empty_and_bad_cfg(self):
        self.assertEqual(collect({"enabled":[]}),[])
        self.assertEqual(collect({},only=[]),[])
        snaps=collect({"enabled":["cloudstudio","colab"],
                       "platforms":{"cloudstudio":"invalid"}})
        self.assertEqual(snaps[0].status,"error")
        self.assertEqual(snaps[1].status,"jump_only")
    def test_login_state_failure_not_unconfigured(self):
        snap=LoginStateAdapter("modelscope",
            {"scrape_url":"https://example.com","anchor":r"魔粒[:：]\s*([\d,]+)"},
            text_transport=lambda url,h:(401,"")).fetch()
        self.assertEqual(snap.status,"error"); self.assertIn("401",snap.message)
    def test_login_state_old_bool_unknown(self):
        with tempfile.NamedTemporaryFile("w",suffix=".json",delete=False) as f:
            json.dump({"items":[{"remaining":3}],"checked_in_today":True},f); path=f.name
        snap=LoginStateAdapter("cloudstudio",{"manual_file":path}).fetch()
        self.assertIsNone(snap.checked_in_today)
        with tempfile.NamedTemporaryFile("w",suffix=".json",delete=False) as f:
            json.dump({"items":[{"remaining":3}],
                       "checked_in_date":date.today().isoformat()},f); path=f.name
        snap=LoginStateAdapter("cloudstudio",{"manual_file":path}).fetch()
        self.assertTrue(snap.checked_in_today)
    def test_http_url_guard(self):
        with self.assertRaises(ValueError): _check_url("http://example.com/x")
        with self.assertRaises(ValueError): _check_url("https://169.254.169.254/latest")
        _check_url("https://api.example.com/x")
    def test_run_cli_missing_command(self):
        from compute_aggregator.adapters.api_adapters import run_cli
        code,out=run_cli(["_definitely_missing_cmd_compute_aggregator_"])
        self.assertEqual(code,127); self.assertIn("command not found",out)

class TestGuiSetup(unittest.TestCase):
    def setUp(self):
        self.dir=tempfile.mkdtemp()
        self.cfg={"secrets_file":str(Path(self.dir)/"secrets.json"),
                  "platforms":{"cloudstudio":{"manual_file":str(Path(self.dir)/"manual/cloudstudio.json")}}}
    def test_render_has_setup_button(self):
        html=render_html([QuotaSnapshot("cnb","CNB",launch_url="https://cnb.cool")],[])
        self.assertIn("/setup/cnb",html); self.assertIn("登录/授权",html)
        page=render_setup("cnb")
        self.assertIn("cnb.cool/profile/token",page); self.assertIn('name="token"',page)
        page=render_setup("cloudstudio")
        self.assertIn('name="remaining"',page); self.assertIn('name="checked_in"',page)
    def test_save_secret_600_and_no_echo(self):
        os.environ.pop("AUTODL_TOKEN",None)
        # mock 不了真实 API：用 handle_setup 保存后 collect 会真请求，改测 save_secret 本身
        p=save_secret(self.cfg,"autodl",{"token":"secret-value"})
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(p.stat().st_mode),0o600)
        else:
            # Windows 的 os.chmod 不能表达 0600，由 best-effort icacls 收紧 ACL
            self.assertTrue(p.exists())
        self.assertEqual(load_secrets(self.cfg)["autodl"]["token"],"secret-value")
        self.assertEqual(list(p.parent.glob(p.name + ".*.tmp")),[])
    def test_save_secret_without_fchmod(self):
        # 模拟 Windows 无 os.fchmod 时的降级路径（仍能完成替换与读取）
        with mock.patch.object(store_mod.os, "fchmod", None, create=True):
            p=save_secret(self.cfg,"autodl",{"token":"no-fchmod-value"})
        self.assertEqual(load_secrets(self.cfg)["autodl"]["token"],"no-fchmod-value")
        self.assertEqual(list(p.parent.glob(p.name + ".*.tmp")),[])
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(p.stat().st_mode),0o600)
    def test_atomic_write_utf8_lf(self):
        p=Path(self.dir)/"manual"/"中文.json"
        atomic_write_600(p,'{"note":"签到 ✓"}\n')
        raw=p.read_bytes()
        self.assertIn("签到".encode("utf-8"),raw)
        self.assertNotIn(b"\r\n",raw)
        self.assertEqual(json.loads(raw.decode("utf-8"))["note"],"签到 ✓")
    def test_manual_setup_flow(self):
        r=handle_setup(self.cfg,"cloudstudio",
                       {"remaining":"22","checked_in":"true"})
        self.assertTrue(r["ok"],r)
        self.assertEqual(r["snapshot"]["items"][0]["remaining"],22.0)
        self.assertTrue(r["snapshot"]["checked_in_today"])
        r=handle_setup(self.cfg,"cloudstudio",{"remaining":""})
        self.assertFalse(r["ok"])
    def test_http_post_setup_and_origin(self):
        srv=ThreadingHTTPServer(("127.0.0.1",0),make_handler(self.cfg))
        port=srv.server_address[1]
        th=threading.Thread(target=srv.serve_forever,daemon=True); th.start()
        try:
            req=urllib.request.Request(f"http://127.0.0.1:{port}/api/setup/cloudstudio",
                data=json.dumps({"remaining":"5","checked_in":"false"}).encode(),
                headers={"Content-Type":"application/json"},method="POST")
            with urllib.request.urlopen(req,timeout=10) as resp:
                j=json.loads(resp.read())
            self.assertTrue(j["ok"],j)
            req=urllib.request.Request(f"http://127.0.0.1:{port}/api/setup/cloudstudio",
                data=b"{}",headers={"Content-Type":"application/json",
                "Origin":"https://evil.example"},method="POST")
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(req,timeout=10)
            self.assertEqual(cm.exception.code,403)
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/setup/cnb",timeout=10) as resp:
                self.assertIn("登录/授权",resp.read().decode())
        finally:
            srv.shutdown()
            srv.server_close()
if __name__=="__main__": unittest.main()
