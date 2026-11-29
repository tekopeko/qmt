"""A pytest plugin: every `p.chromium` the UI tests ask Playwright for is
WebKit, Safari's engine (29.11.2026, the night's code check: the iPhone's
questionnaire and the in-place editor's taps were WebKit's bugs alone).
Not a test module (no test in it); loaded by name, before the test modules
import Playwright:

    PYTHONPATH=tests pytest -q -p qmt_webkit tests/test_raspored_ui.py

Known artefacts there, not the app's: a test that builds `new Touch(...)`
(WebKit refuses the constructor), the keyboard's Tab onto links (Safari's
default skips them), and contrast measures that read the page's
background as transparent."""
import playwright.sync_api as api

_orig = api.sync_playwright


class _P:
    def __init__(self, p):
        self._p = p

    def __getattr__(self, k):
        return getattr(self._p, "webkit" if k == "chromium" else k)


class _CM:
    def __init__(self):
        self._cm = _orig()

    def __enter__(self):
        return _P(self._cm.__enter__())

    def __exit__(self, *a):
        return self._cm.__exit__(*a)

    def start(self):
        return _P(self._cm.start())


api.sync_playwright = lambda: _CM()
