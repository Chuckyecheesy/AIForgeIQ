import http.server
import threading
from pathlib import Path

import pytest


@pytest.fixture
def served_page(tmp_path):
    from tests.fixtures.make_fixtures import make_mock_webpage_html

    make_mock_webpage_html(tmp_path)
    handler = http.server.SimpleHTTPRequestHandler
    handler_cls = type("Handler", (handler,), {})
    handler_cls.directory = str(tmp_path)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = "http://127.0.0.1:%d/mock_webpage.html" % server.server_address[1]
    yield url
    server.shutdown()


def test_parse_webpage_extracts_visible_text(served_page):
    from backend.app.parsing import parse_webpage

    result = parse_webpage(served_page)
    units = result["units"]
    joined = " ".join(u["text"] for u in units)
    assert "AMB-230 aluminium sensor bracket" in joined
    assert "Net mass 1.42 kg" in joined
    assert "<" not in joined
    assert "this-css-should-not-be-visible-987654321" not in joined
    assert "this-script-should-not-be-visible-1234567890" not in joined


def test_parse_webpage_units_carry_url_locator(served_page):
    from backend.app.parsing import parse_webpage

    result = parse_webpage(served_page)
    for u in result["units"]:
        assert u["locator_type"] == "url"
        assert u["locator"] == {"url": served_page}
        assert len(u["unit_hash"]) == 64
