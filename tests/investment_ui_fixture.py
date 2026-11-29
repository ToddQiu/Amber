"""Isolated UI fixture: no production config, holdings or database is modified."""
import argparse
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from test_webapp import make_config
from quant_news_monitor.investment import parse_workbook, save
from quant_news_monitor.webapp import AppState, DashboardServer, DashboardHandler
from quant_news_monitor.investment import plans

if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    args=parser.parse_args()
    with TemporaryDirectory(prefix="stock-investment-qa-") as folder:
        app=AppState(make_config(Path(folder)), start_asset_monitor=False)
        plan,_=parse_workbook(args.source.read_bytes(), args.source.name)
        save(app.research_ledger, {"plan":plan,"base_version":0})
        class FixtureHandler(DashboardHandler):
            def do_POST(self):
                if self.path == "/_qa/reset":
                    if not self._trusted_request(): return
                    self._read_json()
                    version=next(r["version"] for r in plans(app.research_ledger, True) if r["plan"]["id"]==plan["id"])
                    save(app.research_ledger,{"plan":plan,"base_version":version})
                    self._send_json({"isolated_fixture":True})
                else: super().do_POST()
        server=DashboardServer(("127.0.0.1",0),app)
        server.RequestHandlerClass=FixtureHandler
        timer=threading.Timer(900,server.shutdown);timer.daemon=True;timer.start()
        print(f"http://127.0.0.1:{server.server_port}",flush=True)
        try:server.serve_forever()
        finally:timer.cancel();server.server_close();app.shutdown()
