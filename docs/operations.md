# Running HMNews

## Install

From HMC's App Store. The image carries `hm.deploy` and `hm-deploy.json`. HMC sets the keys the app
refuses to start without: `HMNEWS_HMC_JWKS`, `HMNEWS_HMC_AUD`, `HMNEWS_HMC_APP_KEY`.

## Configuration

| Variable, set by HMC | Meaning |
|---|---|
| `HMNEWS_BASE_PATH` | empty, or `/<name>` when HMC mounts it; the name is what this install calls itself in its contract, uris and access check |
| `HMNEWS_DISPLAY_NAME` | the name a person sees for this install, `HMNews` when unset |

All settings are in HMC, the app's settings page (see `user.md`). Models are chosen in HMC's Models
section for `embed.text` and `text.extract`; grouping takes a local Ollama model only, summaries any model. Digests (`text.extract`) and
vectors (`embed.text`) are written through HMC's AI gateway with the app key HMC already sets; Settings, AI tokens in HMC shows what they
used. The app holds no provider key.

## Backup and restore

HMC's per-app backup covers the volume `data` (`hmnews.db`). Feeds, weights and rules are in it.

## Monitoring

- `healthz` for the web container; `python -m hmnews.worker --alive` for the worker (exit 0 when
  its loop beat recently).
- `metrics` for HMC's monitoring, private callers only; the Dashboard page shows the same numbers.
- Follow, Feeds: a feed whose readable rate drops shows its last failure reason.

## Upgrade

HMC updates the image from the App Store. Migrations run at start.
