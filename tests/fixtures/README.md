# Test fixtures

`site/` is a static site with exactly one broken link: `index.html` links to
`missing.html`, which does not exist. `about.html` and `logo.png` do exist.
A crawl of it must report exactly one finding, an `HTTP_ERROR` (404).

Serve it with the standard library, no network needed:

```bash
python -m http.server 8000 --bind 127.0.0.1 -d tests/fixtures/site
```

Used by `tests/test_fixture_site.py` and `tests/test_gha.py`, by the wheel
smoke test (`scripts/smoke-wheel.sh`, `make package`, CI job `package`) and by
the GitHub Action self-test (`.github/workflows/action.yml`). If you change
the site, keep the "exactly one error" property or update all of them.
