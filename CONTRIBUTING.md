# Contributing

## What you can do

- **Use it**: run, change, share and sell it under the [MIT licence](LICENSE). Keep the licence text with it.
- **Report a problem or ask for a feature**: open an issue. Remove names, addresses and keys from logs first.
- **Send a change**: fork the repository and open a pull request. For a larger change open an issue first.
- **Report a security problem**: privately, as [SECURITY.md](SECURITY.md) describes, never in an issue.

Only the maintainers merge. The checks of a first pull request start after a maintainer allows them; a pull
request is merged when they are green and the change fits the project, or closed with the reason. What you
send is published under the same licence.

## Run the tests

```bash
pip install -r requirements.txt -r requirements-dev.txt
python3 -m pytest -q
```

The tests read an invented web: no network, no real article. Setup, CI and the translation
rules are in [docs/development.md](docs/development.md).

## Rules for a change

- Every change moves `VERSION` by one position (`x.yy.z`): technology, feature, fix. The middle
  number always has two digits.
- Add one plain line to `CHANGELOG.md`.
- Update the docs in the same change.
- Use invented data only in tests, fixtures and screenshots: no real article, publisher text,
  person or account.
- Translations are one JSON file per language in `hmnews/i18n/`. `en.json` is the key list. A
  test refuses a missing key, an invented key or a lost placeholder.
