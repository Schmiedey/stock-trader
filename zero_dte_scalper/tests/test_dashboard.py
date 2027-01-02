import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from dashboard.server import Handler


def test_pages_are_served_and_the_site_is_read_only():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    get = lambda path: urllib.request.urlopen(f"http://127.0.0.1:{srv.server_port}{path}", timeout=5).read()
    try:
        assert b"<title>QQQ Paper Bot" in get("/")
        assert b'id="tShot"' in get("/chart?s=QQQ")
        assert b'id="logMeta"' in get("/analytics")
        # the site is public with no login, so nothing on it may change the ledger
        for action in ("enter?symbol=QQQ", "close?id=x"):
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(f"http://127.0.0.1:{srv.server_port}/api/0dte/{action}", data=b"", timeout=5)
            assert e.value.code == 501
    finally:
        srv.shutdown()
