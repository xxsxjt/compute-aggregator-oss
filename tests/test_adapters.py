import json, os, sys, tempfile, unittest
from unittest import mock
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent/"src"))
from compute_aggregator.adapters.api_adapters import (CnbAdapter, AutoDlAdapter,
    RainYunAdapter, CodespacesAdapter, CloudflareAdapter, KaggleAdapter, RailwayAdapter)
from compute_aggregator.adapters.login_state import LoginStateAdapter, ColabAdapter
from compute_aggregator.alerts import build_alerts
from compute_aggregator.models import QuotaSnapshot, QuotaItem
from compute_aggregator.server import render_html, demo_snapshots

class TestParse(unittest.TestCase):
    def test_cnb(self):
        items=CnbAdapter.parse({"dev_in_sec":{"free":5760000,"total":5760000},
            "credit_in_milli":{"free":500000,"total":500000},"git_in_byte":{"free":107374182400,"total":107374182400}})
        d={i.kind:i for i in items}
        self.assertEqual(d["dev_cpu"].total,1600); self.assertEqual(d["ai_credits"].total,500)
        self.assertEqual(d["git_storage"].total,100)
    def test_autodl(self):
        items=AutoDlAdapter.parse({"code":"Success","data":{"assets":18800,"accumulate":1000,"voucher_balance":0},"msg":""})
        self.assertEqual(items[0].remaining,18.8); self.assertEqual(items[3].remaining,10.0)
        with self.assertRaises(ValueError): AutoDlAdapter.parse({"code":"Fail","msg":"bad token"})
    def test_rainyun_find(self):
        found=RainYunAdapter.find_points({"data":{"user":{"points":5000,"name":"x"}}})
        self.assertEqual(found,[("data.user.points",5000.0)])
    def test_codespaces(self):
        items=CodespacesAdapter.parse({"usageItems":[
            {"sku":"codespaces_compute_d4","grossAmount":9.0},
            {"sku":"codespaces_storage","grossAmount":0.7}]})
        self.assertEqual(items[0].used,100); self.assertEqual(items[0].remaining,80)
        self.assertEqual(items[1].used,10)
    def test_cloudflare(self):
        items=CloudflareAdapter.parse({"data":{"viewer":{"accounts":[
            {"workersInvocationsAdaptive":[{"sum":{"requests":30000}},{"sum":{"requests":5000}}]}]}}})
        self.assertEqual(items[0].remaining,65000)
    def test_kaggle(self):
        items=KaggleAdapter.parse('[{"resource":"GPU","used":5,"remaining":25,"total":30,"refreshAt":"2026-12-26T00:00:00Z"}]')
        self.assertEqual(items[0].remaining,25)
        self.assertEqual(KaggleAdapter.parse("No quota information available"),[])
    def test_railway(self):
        items=RailwayAdapter.parse('{"currentPeriod":{"usage":1.25}}')
        self.assertEqual(items[0].remaining,3.75)
    def test_unconfigured_no_crash(self):
        env={k:"" for k in ("CNB_TOKEN","AUTODL_TOKEN","RAINYUN_API_KEY",
                             "GITHUB_TOKEN","CLOUDFLARE_API_TOKEN")}
        with mock.patch.dict(os.environ,env):
            for k in env: os.environ.pop(k,None)
            for cls in (CnbAdapter,AutoDlAdapter,RainYunAdapter,CodespacesAdapter,CloudflareAdapter):
                snap=cls({}).fetch(); self.assertIn(snap.status,("unconfigured","error"))
    def test_mock_transport_autodl(self):
        with mock.patch.dict(os.environ,{"AUTODL_TOKEN":"x"}):
            snap=AutoDlAdapter({},transport=lambda *a,**k:(200,{"code":"Success","data":{"assets":1000,"accumulate":0,"voucher_balance":0}})).fetch()
        self.assertEqual(snap.status,"ok"); self.assertEqual(snap.items[0].remaining,1.0)
    def test_login_state_manual(self):
        with tempfile.NamedTemporaryFile("w",suffix=".json",delete=False) as f:
            json.dump({"items":[{"kind":"balance","remaining":22,"unit":"机时"}],"checked_in_date":"1970-01-01"},f)
            path=f.name
        try:
            snap=LoginStateAdapter("cloudstudio",{"manual_file":path}).fetch()
        finally:
            os.unlink(path)
        self.assertEqual(snap.items[0].remaining,22); self.assertFalse(snap.checked_in_today)
    def test_login_state_scrape(self):
        snap=LoginStateAdapter("modelscope",{"scrape_url":"https://example.com","anchor":r"魔粒[:：]\s*([\d,]+)"},
            text_transport=lambda url,h:(200,"魔粒: 250")).fetch()
        self.assertEqual(snap.items[0].remaining,250); self.assertEqual(snap.source,"dom-scrape")
    def test_colab_jump(self):
        self.assertEqual(ColabAdapter({}).fetch().status,"jump_only")
    def test_alerts(self):
        snaps=[QuotaSnapshot("cloudstudio","Cloud Studio",[QuotaItem("balance","机时",remaining=1)],
                 checked_in_today=False)]
        texts=" ".join(a["text"] for a in build_alerts(snaps))
        self.assertIn("未签到",texts); self.assertIn("自动转按量",texts)
    def test_render(self):
        html=render_html(demo_snapshots(),build_alerts(demo_snapshots()))
        self.assertIn("算力聚合看板",html); self.assertIn("Kaggle",html)
    def test_render_xss(self):
        evil=QuotaSnapshot("x","<script>alert(1)</script>",
            [QuotaItem("<b>k</b>","机时",remaining="<img src=x onerror=alert(1)>")],
            launch_url="javascript:alert(1)",message='"><svg onload=alert(1)>')
        html=render_html([evil],[{"level":"warn","text":"<script>x</script>","url":"javascript:alert(1)"}])
        self.assertNotIn("<script>alert",html)
        self.assertNotIn("javascript:",html)
        self.assertNotIn("<img",html); self.assertNotIn("<svg",html)
if __name__=="__main__": unittest.main()
