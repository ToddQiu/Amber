"""Run the full UI with an isolated research DB and collection disabled."""
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from test_webapp import make_config
from quant_news_monitor.webapp import AppState, DashboardServer


if __name__ == '__main__':
    with TemporaryDirectory(prefix='stock-valuation-ui-') as folder:
        state = AppState(make_config(Path(folder)), start_asset_monitor=False)
        server = DashboardServer(('127.0.0.1', 0), state)
        timer = threading.Timer(1200, server.shutdown)
        timer.daemon = True
        timer.start()
        print(f'VALUATION_TEST_URL=http://127.0.0.1:{server.server_port}/', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            timer.cancel()
            server.server_close()
            state.shutdown()
