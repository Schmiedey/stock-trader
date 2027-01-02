import threading
import urllib.request
from http.server import ThreadingHTTPServer

from dashboard.server import Handler


def test_each_page_is_served_at_its_own_path():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    get = lambda path: urllib.request.urlopen(f"http://127.0.0.1:{srv.server_port}{path}", timeout=5).read()
    try:
        assert b"<title>QQQ Paper Bot" in get("/")
        assert b'id="tShot"' in get("/chart?s=QQQ")
        assert b'id="logMeta"' in get("/analytics")
    finally:
        srv.shutdown()
