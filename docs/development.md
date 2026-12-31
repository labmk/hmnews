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
  du; de and ru are machine-written. Native rule and thread forms use the same labels and lookback
  choices as the web forms. Requests send the lookback duration as a number of days in every language.

## CI

`.github/workflows/ci.yml`: the suite in `python:3.13-slim`, then `contract-check` and
`mount-check` against the vendored `mock-hmc`, at `/` mounted at `/hmnews`, and as a second install at `/hmnews2`.

## Release

Move `VERSION` on every change (`hmkit/tools/version-check`), add one line to `CHANGELOG.md`. The
image tag is the version without dots.

## Feed and client interfaces

- Pages: Now, Threads, Search, Topic, Feeds (admin), Rules, Dashboard, About.
- A headline leads to `topics/<id>/open`: the topic is marked read and the browser goes to the article, the one a
  thread names (`?article=`) or the topic's first source. Only a web address stored for that topic is followed.
  The route uses the selected topic as the redirect allowlist.
- Search (`search?q=`, `thread=`): every folded word in a topic's headline, digest, article titles or feed names
  together; three letters or more match inside a word. Read at each question, no index kept.
- RSS 2.0: `feeds/digest.xml`, `feeds/rule/<id>.xml`, `feeds/thread/<id>.xml`; an item is one topic, guid stable per digest
  version, never article text. A thread's item has its matching article's title and link, guid stable per topic.
- `feeds/dash.json` for Home Assistant: `{items: [{section, headline, url}], text, updated}`.
- Feeds on the LAN only: `feeds/` answers without sign-in only when no address the request carries
  (peer and every `X-Forwarded-For` entry) is global, else 404.
  This supports readers without a token on the local network.
- Badge (`api/hm/badge`), `metrics` (private callers only), `views` entities `topic`, `article`, `rule` and `thread`.
- **Every list is newest first and bounded.** A client shows 30 days (`list.window`) and reads on by
  More; Now shows a page with a More link that works without JavaScript. The cursor is the last
  entry's time and id. Now puts the open burning topics above the rest, on its first page.
  The limit keeps initial load independent of archive size.
### Native topics and articles

- `article` (`api/hm/articles`) is every grouped article the person has not muted, by the time it was
  published; `?topic=<id>` is its ref filter and lists that topic's, muted or not. An unknown topic is
  404, a malformed cursor 400. Title (the link when untitled), publisher, time and link only; the
  topic's own `source` stays for older clients.
- `topic` lists take `?thread=<id>`, a filter whose choices are `api/hm/threads`; an item keeps the topic's own
  title. An unknown thread is 404. Each choice and Now carry `unread`, the number its tab shows; `POST
  api/hm/threads/seen` (`?thread=<id>`, none for Now) is a look at that tab. `?q=` searches the thread, or all news.
- A topic's `read` is the person's own: true once they opened it or its article, false again when an article
  joins. `POST api/hm/items/topic/<id>` (the action `read`) sets it.
- `api/hm/search` answers HMC's search with topics; `api/hm/resolve` names an item and its page, an article's
  being its publisher's through the route above.
- `thread` (`api/hm/items/thread`) is the person's threads and the household's, in the tabs' order
  (`order`), with new, edit and delete; `page` is the thread's web page.
- `rule` (`api/hm/rules`) is the person's rules and the household's, with new, edit and delete.
- A thread's and a rule's write takes `feed_ids` beside the form: feeds by number, as `api/hm/follow` lists them, `[]`
  for every feed. A write that does not name them keeps them. It is not a form key, because no input type of the
  contract picks among things that are no items.
### Routing and menu

- Routing, governor's token only (contract 2.6): `api/hm/events` (one `added` event per carried
  digest, `via: bot`, with its `kind`; every event kept, the cursor is the last id), `api/hm/file`
  (the carried bytes, `X-HM-Sha256`), `api/hm/classify`, `api/hm/kinds` (GET the kinds with
  suggestion and link, `?kind=` pages the carried digests of a kind; POST takes HMC's rule states).
  Entities: `topic`, and `digest` (`hm://hmnews/digest/<id>`, one per digest version).
- `api/menu` (governor's token only) links to Threads. HMC draws an app's menu for admins.
- `topics/<id>/news.json`: the topic's newest `hm-news/1` file, for a signed-in person; the Topic page's
  Share menu sends it to an hm app through HMC.

### Follow on the phone

`follow.py` and `sync.py` serve the native Follow forms as signed-in endpoints.

- `GET api/hm/follow`: every thread and rule the person sees, each with `feed_ids` and `editable`; the feeds to
  choose from; the days a thread can look back; `admin`. A feed's `trouble` is told to admins only.
- `POST api/hm/follow/try/thread` and `/rule`: what the form as typed would match, the first ten by title. Nothing is
  kept. A rule's new sentence is embedded once per text; while the model does not answer the result is `waiting`,
  not an empty match.
- `GET api/hm/follow/from/<topic>`: the thread form and the mute form filled in from a topic, as the web page's.
