# Developing HMNews

## Setup

```
pip install -r requirements.txt -r requirements-dev.txt
python3 -m pytest -q
```

## Tests

- The suite reads an invented web (`tests/fake_web.py`) through an httpx mock transport: no
  network, no real article, no person's data.
- `tests/test_i18n.py` refuses a missing key, an invented key or a dropped placeholder.
- `tests/test_routing.py` checks the carried file against the vendored `hmcontract`, and every governor
  route with the governor's token (`auth("hmc")`) and a person's.
- The image carries one file of the kit, `vendor/hmkit/tools/hmcontract.py`, which `hmnews/routing.py`
  loads by path; `.dockerignore` therefore lets `vendor/` into the build context.
- Translations: one JSON per language in `hmnews/i18n/`; `en.json` is the key list. German says
  du; de and ru are machine-written.

## CI

`.github/workflows/ci.yml`: the suite in `python:3.13-slim`, then `contract-check` and
`mount-check` against the vendored `mock-hmc`, at `/` mounted at `/hmnews`, and as a second install at `/hmnews2`.

## Release

Move `VERSION` on every change (`hmkit/tools/version-check`), add one line to `CHANGELOG.md`. The
image tag is the version without dots.
