import unittest

import requests
from importer import Importer


class _DummyResponse:
    def __init__(self, status_code=200, headers=None, is_redirect=False):
        self.status_code = status_code
        self.headers = headers or {}
        self.is_redirect = is_redirect
        self.is_permanent_redirect = is_redirect


class _DummyHTTP:
    def __init__(self):
        self.calls = []
        self.max_redirects = 30

    def get(self, url, timeout=5, allow_redirects=False, stream=False):
        self.calls.append(("GET", url, timeout, allow_redirects, stream))
        response = _DummyResponse(status_code=200)
        if url.startswith("https://buff.ly/"):
            response.url = "https://artist-example.com/work"
            response.history = [object()]
        else:
            response.url = url
            response.history = []
        response.close = lambda: None
        return response


class _FailingHTTP:
    def __init__(self):
        self.max_redirects = 30

    def get(self, *_args, **_kwargs):
        raise requests.RequestException("network down")


class ImporterUrlResolutionTests(unittest.TestCase):
    def _make_importer(self):
        importer = Importer(
            notion_token="x",
            x_bearer_token="y",
            database_id="db",
            username="user",
            log_func=lambda _msg: None,
        )
        return importer

    def test_resolves_shortener_url(self):
        importer = self._make_importer()
        importer.http = _DummyHTTP()
        resolved = importer._resolve_short_url("https://buff.ly/abc")
        self.assertEqual(resolved, "https://artist-example.com/work")

    def test_keeps_original_when_unresolvable(self):
        importer = self._make_importer()
        importer.http = _FailingHTTP()
        resolved = importer._resolve_short_url("https://buff.ly/abc")
        self.assertEqual(resolved, "https://buff.ly/abc")


if __name__ == "__main__":
    unittest.main()
