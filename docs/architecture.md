# HMNews architecture

## Context

- **HMC** installs and runs it, issues the sign-in token, holds its settings and model choices,
  shows its badge, scrapes its metrics. Managed only: no local accounts, no settings table.
- **News sites** are read over the internet: feeds, pages, `robots.txt`.
- **Models** (HMC's model purposes) group and summarise. Grouping is local only (Ollama); a summary takes any
  model HMC gives, and a hosted one receives up to five excerpts of 500 characters per topic. Summaries (`text.extract`) and
  grouping (`embed.text`) are both asked of HMC's AI gateway, which picks the model, climbs its ladder and
  meters the call; the app holds no provider endpoint or key. A story's vector is named on the meter by the
  hash of its text.
- **RSS readers and Home Assistant** read its feeds on the LAN.
- **The phone app** draws Now, Topic, a topic's sources and Rules from its `views`, and carries the
  last 30 days of them with `sync`.

## Building blocks

| Module | Does |
|---|---|
| `main.py` | HTTP surface; every route but health, the contract document and static files verifies an `hm-access/1` token |
| `web.py` | Server-rendered pages: News (Now and the threads), Follow (threads, rules, feeds), their forms, Search, Topic, Dashboard, About; work with JavaScript off |
| `bars.py` | hmkit's shared header and bottom bars, vendored with `static/bars.css` and `static/bars.js` |
| `worker.py` | Sidecar container: poll, read, embed, cluster, digest, rules, drop old text |
| `feeds.py`, `fetch.py` | Add, discover, poll, OPML; every outside request |
| `reader.py` | Read and qualify one item, dedupe |
| `topics.py` | Embed, cluster, heat |
| `digest.py`, `models.py` | One digest per topic through the `text.extract` purpose; the digest names its kind |
| `mount.py` | The name this install goes by: its base path, `hmnews` standalone |
| `carrier.py` | Each digest as one `hm-news/1` file in `carried`, with its `added` event |
| `routing.py` | The governor's routes `events`, `file`, `kinds`, `classify`; the kind links and HMC's state of them |
| `rules.py` | Rules, rule feeds, alerts, mute |
| `threads.py` | News threads: what matches, the tabs and their counts, the starters |
| `search.py` | Which topics or stories hold every word of a question, for the page, the phone and HMC |
| `follow.py` | What the phone's Follow section reads, tries and fills in |
| `news.py`, `rss.py`, `dashboard.py`, `views.py` | What pages, feeds, metrics and the phone read |
| `widgets.py` | The headlines card and one card per thread for HMC's widget feed |
| `carried.py`, `sync.py`, `idempotency.py` | The copy a phone carries: revision log and walk; the routes it reads and writes; repeated actions answered once |
| `sso.py`, `hmstate.py`, `hmai.py`, `runtime.py`, `settings.py` | Token verification; settings and people pulled from HMC |
| `db.py` | SQLite, WAL, numbered migrations |

## Processing pipeline

Every step is a row in `jobs`, idempotent and re-runnable. A step that consumes input runs after
the step that needed it succeeded.

| # | Step | How |
|---|---|---|
| 1 | Poll | every `poll_minutes`, `ETag`/`If-Modified-Since`, per-host spacing, backoff on 429/5xx |
| 2 | Normalise | canonical URL (strip `utm_*`, fragments; follow `rel=canonical`); item key = its sha256 |
| 3 | Read | page fetch (`robots.txt` honoured, 15 s, 5 MB cap), `trafilatura` main text |
| 4 | Qualify | rules below; a failing item is kept with its reason, never shown in topics |
| 5 | Dedupe | same canonical URL, or SimHash Hamming ≤ 3: one story, every source kept |
| 6 | Embed | title + first 1,500 characters, `embed.text`; the vector carries its model id |
| 7 | Cluster | nearest centroid among topics active in 72 h, join at cosine ≥ `join_threshold` |
| 8 | Heat | on join and hourly |
| 9 | Digest | when a topic reaches 2 sources or gains 2 articles since its last digest |
| 10 | Rules | match changed topics; feed, alert, mute |
| 11 | Publish | pages, RSS, badge |
| 12 | Carry | in the digest's transaction: its `hm-news/1` file and an `added` event, for HMC to pull |

### Qualification rules

An article qualifies only when the app has read it:

- 200, HTML, at most 5 redirects, within the size cap.
- Main text of at least `min_words`, in a supported language, overlapping the RSS summary below 90 %.
- No paywall marker (`isAccessibleForFree: false`, or a known paywall sentence under 300 words).
- Published within `max_age_days` of the fetch.

Every failure reason is stored per item and counted per feed.

### Topics

- A topic is a set of stories; its centroid is the mean of their vectors.
- A topic with no join for 72 h closes; a close new topic links back as *continues*.
- *Not this topic* moves an article out and keeps the pair as a negative example.
- A changed `embed.text` model re-embeds open topics only; vectors of two models are never compared.

### Heat

```
heat = Σ over distinct sources s:  weight(s) × 0.5 ^ (age_of_first_article_from_s_in_hours / 6)
```

A topic burns at `heat ≥ burn_heat` and at least 3 distinct sources.
For: one outlet can never set off an alert.

### Rules

Match by words (`words_any`, `words_all`, `words_none`, case- and diacritic-folded), `feeds`, and
`about` (cosine of its `embed.text` vector to the centroid ≥ `about_min`). Gate `min_heat`.
Actions `feed`, `alert` (once per topic, again when heat doubles), `mute`. No alert without a rule.

### Threads

A named view: feeds, `words_any`, `words_none`, and 1, 3, 7 or 30 days. It belongs to a person or to the
household (`owner` empty, admins write it).

- **An article matches, not a topic**: whole folded words in its title, its feed's summary and the words of
  its link's path; an excluded word wins. The article's text is not searched.
  For: a text mentions a subject once in passing.
- A topic is listed once, at its newest matching article and under that article's title. The topic itself
  keeps its title everywhere else.
- A page works a thread out at each read from one read of its window. Only the carried copy's membership is
  stored (`thread_topics`, *The carried copy*).
- Now, rules and alerts do not read threads. A topic a rule of the person mutes is in none.
- `tab_seen` holds when a person last opened each tab (0 is Now). The bare address redirects to the last
  one; a tab counts topics with an article since then that the person has not opened.

### Routing

A digested topic reaches the app it concerns through HMC, never from app to app (hmkit
`blocks/federation.md`). The digest names the topic's kind: `release`, `event`, `regulation`, `deal`
or `other`; an answer outside the list is `other`. An admin links a kind to one app on Rules
(`hmbi`, `hmfin` or `hmtrip`, with `event`, `regulation` and `deal` suggested those in turn; `release` and
`other` have no suggestion). HMC reads each link as a kind rule and copies new topics of the kind
only after someone makes the rule Live there; HMC reports each rule's state back and Rules shows it.

- The carrier is `hm-news/1` (media type `application/vnd.hm.news+json`): headline, summary, fact
  texts, where, who, the digest's time and language, `machine_written`, and sources as
  `{title, url, feed}`. Never article text. A digest version is one row in `carried`, stored with
  its bytes, so the same digest is always the same bytes.
- A carried digest has no vector of its own: `classify` scores it by its topic's centre
  (`topics.vsum`, normalised). A topic of another model than the active `embed.text` has no vector
  and is not scored.
- Every governor route takes the governor's token only: a person's token is 403, none is 401.

## Model fit

| Job | Model |
|---|---|
| Read, qualify, dedupe, heat, alerts | none |
| Grouping, rule `about` | `embed.text` |
| Digest | `text.extract`, per topic, never per article |

- The digest is JSON `{headline, summary, facts[], where, who[], sources[]}` from five article
  heads of 500 characters. Every fact names its articles; one citing nothing is dropped.
- Validated on the way in; an answer outside the schema climbs HMC's ladder to the next model, and when none is usable the topic shows headlines.
- Marked machine-written on every page and RSS item.
- `text.extract` takes any backend. `embed.text` takes Ollama only; a hosted one counts as `none`.
  For: grouping reads every article, and vectors of another model compare with none already kept.
- `none` for `text.extract`: headlines only. `none` for `embed.text`: stories by time.

## Outputs

- Pages: Now, Threads, Search, Topic, Feeds (admin), Rules, Dashboard, About.
- A headline leads to `topics/<id>/open`: the topic is marked read and the browser goes to the article, the one a
  thread names (`?article=`) or the topic's first source. Only a web address stored for that topic is followed.
  For: a route that sends people to any address given is a phishing tool.
- Search (`search?q=`, `thread=`): every folded word in a topic's headline, digest, article titles or feed names
  together; three letters or more match inside a word. Read at each question, no index kept.
- RSS 2.0: `feeds/digest.xml`, `feeds/rule/<id>.xml`, `feeds/thread/<id>.xml`; an item is one topic, guid stable per digest
  version, never article text. A thread's item has its matching article's title and link, guid stable per topic.
- `feeds/dash.json` for Home Assistant: `{items: [{section, headline, url}], text, updated}`.
- Feeds on the LAN only: `feeds/` answers without sign-in only when no address the request carries
  (peer and every `X-Forwarded-For` entry) is global, else 404.
  For: an RSS reader cannot send a token, and the WAN path bypasses the proxy.
- Badge (`api/hm/badge`), `metrics` (private callers only), `views` entities `topic`, `article`, `rule` and `thread`.
- **Every list is newest first and bounded.** A client shows 30 days (`list.window`) and reads on by
  More; Now shows a page with a More link that works without JavaScript. The cursor is the last
  entry's time and id. Now puts the open burning topics above the rest, on its first page.
  For: an unbounded list grows with the archive and slows every opening of the app.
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
- Routing, governor's token only (contract 2.6): `api/hm/events` (one `added` event per carried
  digest, `via: bot`, with its `kind`; every event kept, the cursor is the last id), `api/hm/file`
  (the carried bytes, `X-HM-Sha256`), `api/hm/classify`, `api/hm/kinds` (GET the kinds with
  suggestion and link, `?kind=` pages the carried digests of a kind; POST takes HMC's rule states).
  Entities: `topic`, and `digest` (`hm://hmnews/digest/<id>`, one per digest version).
- `api/menu` (governor's token only) links to Threads. HMC draws an app's menu for admins.
- `topics/<id>/news.json`: the topic's newest `hm-news/1` file, for a signed-in person; the Topic page's
  Share menu sends it to an hm app through HMC.

### Follow on the phone

`follow.py`; the routes are in `sync.py`. They answer a signed-in person and are no part of the views.

- `GET api/hm/follow`: every thread and rule the person sees, each with `feed_ids` and `editable`; the feeds to
  choose from; the days a thread can look back; `admin`. A feed's `trouble` is told to admins only.
- `POST api/hm/follow/try/thread` and `/rule`: what the form as typed would match, the first ten by title. Nothing is
  kept. A rule's new sentence is embedded once per text; while the model does not answer the result is `waiting`,
  not an empty match.
- `GET api/hm/follow/from/<topic>`: the thread form and the mute form filled in from a topic, as the web page's.

## The carried copy

A phone keeps the last 30 days of topics and articles, and the person's rules and threads, and works on them
without a connection (`carried.py`).

- `GET api/hm/sync` walks one revision log (`sync_log`). Triggers on the columns an item reads move
  it; a heat moves its topic when the shown decimal changes.
- Three things no trigger sees are settled on the first page of a walk or a list: HMC's settings,
  what each mute rule matches (`muted`), looked at only for topics that moved since the last look, and which
  topics each thread holds (`thread_topics`), looked at when the log moved or an article aged out.
- A topic's `thread` field names the threads of the person that hold it, exactly the topics `?thread=` answers.
  A topic that joins or leaves a thread is a change of that topic, for the thread's readers only.
- A muted topic and its articles are a `revoked` tombstone for the person who mutes them.
- An item dated before the window is left out; the phone drops its own.
- Handed-out cursors are kept (`sync_cursor`), and new revisions start above the clock, so after a
  restore a cursor from the lost time answers 410 and the phone reads afresh.
- Every action takes `Idempotency-Key` and `If-Match` (contract §16). A key's answer is kept 30 days.
- The actions are the threads' and the rules', *Not this topic* and *Mark as read*. Alert dismissal stays on the web.

## Data and storage

- One volume `/data`: `hmnews.db`. Article text in the DB, dropped after `keep_text_days`; row,
  link and vector stay. No files kept.
- Feeds, weights and rules are data (in the DB and its backup), not settings.
- `carried` (one `hm-news/1` file per digest version), `events` (never pruned) and `route` (a kind's
  linked app and HMC's last state of its rule) are in the same database.
- Uri ids use AUTOINCREMENT. For: a uri must never name a second item.
- No per-person reading history beyond read marks and own rules.

## Deployment

`hm-deploy.json`: one pod, web container and `worker` sidecar of the same image, read-only root,
`/tmp` tmpfs, uid 10153, port 8000, base path `/<name>` (`/hmnews` unless HMC installs it under another).
For: a hung site or a slow model never stalls a page.

## Interfaces

Contract 2.30, managed only: `settings` in the document, `apps` claim decides access (`admin`
manages feeds and household rules, `user` reads and keeps own rules); `ai.purposes`
`embed.text`, `text.extract` and `ai.gateway` (a busy answer is asked again after 30 s, with nothing counted as failed); `profile` declares `birth_date`, so App state `household` entries carry it; `badge`, `metrics`, `views`, `sync`, `search`, `resolve`, `menu`; routing `events`, `file`, `kinds`, `classify`.

## Quality rules

- No paywall bypass, no credentials or cookies for sites, `robots.txt` honoured.
- No republication: outputs carry the digest and links, never article text.
- Every redirect hop is resolved and refused unless all its addresses are global.
  For: a feed must not point the worker at the LAN.
