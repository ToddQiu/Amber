import os
import socket
from unittest.mock import Mock

import pytest

from quant_news_monitor.webapp import DashboardServer


@pytest.mark.skipif(os.name != "nt", reason="Windows duplicate listener regression")
def test_live_dashboard_port_cannot_be_shared_by_another_server():
    first = DashboardServer(("127.0.0.1", 0), Mock())
    try:
        assert first.socket.getsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE) == 1
        with pytest.raises(OSError):
            second = DashboardServer(first.server_address, Mock())
            second.server_close()
        legacy = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            legacy.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with pytest.raises(OSError):
                legacy.bind(first.server_address)
        finally:
            legacy.close()
    finally:
        first.server_close()
