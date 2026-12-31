# Changes

## Native forms (0.18.8)

- Show rule and thread fields and lookback choices in the household language.

## Documentation (0.18.7)

- Explain how stories become topics and move feed, read state and client route details to the developer guide.

## Documentation (0.18.6)

- Compare sources, follow topics and diagnose feed imports in the reading guide.

## What others can do (0.18.5)

- `CONTRIBUTING.md` says what anyone can do with the project and how a change gets in.

## Neutral documentation (0.18.4)

- The documentation says in neutral words what the app is and does.

## The AI declaration (0.18.3)

- `AI-DECLARATION.md` says what a human does and what AI does: requirements, development, testing.

## Third-party notices (0.18.2)

- `THIRD-PARTY.md` lists every package, program, font, model and data set of others, with its licence; the image carries it.

## The docs work for a stranger (0.18.1)

- The README says what HMNews is, shows the start page, and tells how to install it from HMC.
- The user guide explains its words.
- New: a security policy, contributing notes and a picture of the start page.
- House details are out of the docs.

## Threads and rules from the phone app (0.18.0)

- The phone app can make, change and remove a thread, and choose the feeds of a thread or a rule.
- A thread or a rule can be tried before it is saved: the app shows what it would match.
- Follow and Mute on a topic open a filled-in form in the app.

## News and Follow (0.17.0)

- Two sections: News for reading, Follow with your threads, rules and feeds on one page.
- The header is the one every HM app has; sections, search and tools stand at the bottom of a phone.
- Follow or Mute a topic from the topic itself, with the form filled in.
- Options: hottest or newest first, unread only, and the list of muted topics.
- On a wide window a topic opens beside the list.
- Search answers while you type, and closing it brings the list back where it was.

## One tap to the article, and search (0.16.0)

- A headline opens the article at its publisher and marks the topic read. The number of sources opens the topic.
- Search in the bar: headlines, summaries, article titles and feed names, in a thread or in all news.
- The phone app can search, open the article and mark a topic read; HMC's search finds topics.
- When the local AI works for another app, HMNews waits its turn and goes on reading feeds.

## Threads without a connection (0.15.0)

- The phone keeps your threads and which topics each holds, and filters them offline.
- Each thread on the phone shows the same number as its tab; looking at one clears it.
- A changed thread, a new or old article, or a mute reaches the phone's copy on its next sync.
- HMC's app menu links to the Threads page.
- Built on hmkit contract 2.30.

## Threads: your own tabs beside Now (0.14.0)

- A thread shows news by feed, words to include and words to exclude, as a tab beside Now.
- An excluded word always wins; "N left out" lists what it took, with the word.
- Matches show while the words are typed, before saving.
- Swipe between tabs; HMNews opens on the tab used last; each tab counts what is new.
- Each thread has its own RSS feed, a widget card and a filter in the phone app.
- Admins can add three starters: HN without AI, Today in Germany, Markets.
- Built on hmkit contract 2.29.

## Headlines on the home screen and the TV (0.13.0)

- A widget card for HMC with five headlines, in the order of Now and without muted topics.

## Summaries on any model (0.12.0)

- Topic summaries take any model HMC gives, hosted ones included.
- A hosted model is sent up to five excerpts of 500 characters per topic, never the whole archive.
- Grouping articles into topics stays on the house's own model.

## Thirty days on the phone, and lists that end (0.11.0)

- The phone carries the last 30 days of topics and articles, and your rules (contract 2.25 `sync`).
- Rules are a phone screen: new, edit and delete, also without a connection.
- *Not this topic* works from the phone.
- Now shows burning topics first, then the newest; **More** shows older ones.
- Every list is newest first and paged, no longer cut at 24 hours.
- A topic page and a mute rule read only their own articles, not the whole archive.

## Several installs of one image (0.10.1)

- HMNews names itself from its base path, so a second install is its own app to HMC.
- Page titles, About and the RSS feeds show the name HMC gives this install.

## A topic's sources for the phone (0.10.0)

- New `article` view: a topic's sources, paged, with title, publisher, time and link.
- Filtered by topic; unfiltered it is the sources of the person's Now.
- No article text leaves the app; the topic's first source stays.

## Vectors through HMC's gateway (0.09.1)

- Contract 2.21: `embed.text` calls `POST /_hmc/ai/embed`; the direct Ollama call is gone.
- The job on HMC's meter is the text's hash, so the same text twice is one item.
- hmkit pin moves to 7.30.0.

## AI through HMC's gateway (0.09.0)

- Contract 2.20: the document declares `ai.gateway`; digests are written through `POST /_hmc/ai/run`.
- HMC picks the model, climbs the ladder when a digest fails its checks, and meters each call.
- The app holds no provider HTTP code for `text.extract`; the digest shows the answering model.
- `embed.text` stays a direct call to the purpose's Ollama.

## Household birth dates (0.08.0)

- Contract 2.11: the document declares `profile: ["birth_date"]`.
- App state `household` entries carry `birth_date` (YYYY-MM-DD or null) for each person.
- hmkit pin moves to contract 2.11; no behaviour changes yet.

## Topics to other apps (0.07.0)

Phase 0.07 of the plan: contract 2.6, a digested topic reaches the app it concerns through HMC.

- The digest names a kind: release, event, regulation, deal or other.
- Each digest is one `hm-news/1` file with an `added` event, never article text.
- Routes `events`, `file`, `kinds` and `classify`, for the governor's token only.
- Rules: Send to apps links each kind to an app and shows HMC's state.
- Topic: a Share menu with Share, Copy link and Send to an hm app.
- `topics/<id>/news.json` serves a topic's newest file to a signed-in person.

## Documentation in the shared structure (0.06.1)

- README, user guide, architecture, operations and development docs replace the plan.
- Routing (phase 0.04, not built) is `docs/plans/13-routing.md`, refs #13.
- Code comments cite the architecture sections.

## Dashboard (0.06.0)

Phase 0.06 of the plan: the Dashboard page, metrics for HMC, views for the phone.

- Dashboard: burning topics with a 48-hour heat line drawn on the server.
- Queue (reading, grouping, digest) and model time per article and digest.
- Per feed over 48 hours: offered, read in full, rate, last refusal.
- `metrics`: ten gauges, private callers only; declared under `observability`.
- `views`: entity `topic`, Now's list less muted topics, digest in detail.
- Heat is logged at each refresh and kept a week.

## Rules and alerts (0.05.0)

Phase 0.05 of the plan: rules follow a subject; alerts go to HMC's badge only.

- Rules page: words any, all, none; feeds; an about sentence; minimum heat.
- Words fold case and accents and match whole words.
- About is embedded by the grouping model; matches at `about_min` cosine.
- Actions: own RSS feed (LAN only), alert, mute from Now.
- Alerts: one per burning topic, again at double heat, until dismissed.
- Household rules by admins; each person dismisses a household alert alone.
- `badge` declared: reading a topic never clears an alert.

## German and Russian (0.04.0)

- German and Russian pages, picked by Accept-Language; English otherwise.
- German says du; both translations are machine-written.
- A test keeps the three catalogues in step with the code.

## Digest (0.03.0)

Phase 0.03 of the plan: one machine-written digest per topic, and an RSS feed of them.

- `text.extract` per topic at two sources, again after two more articles.
- Five article heads, one per feed; every fact cites the articles it came from.
- An invalid answer is retried once; then the topic says why and keeps its headlines.
- Digest language from HMC (`hm/language`); local Ollama only, like grouping.
- Now and Topic show the digest marked machine-written; the dashboard feed uses its headline.
- `feeds/digest.xml`: RSS 2.0, LAN only, digest and source links, never article text.

## Topics (0.02.0)

Phase 0.02 of the plan: articles grouped into topics across sources, with heat.

- `embed.text` per story, local Ollama only; a hosted backend counts as none.
- A story joins the nearest open topic at the join threshold, else starts one.
- Topics close after 72 hours; a close successor links back as a continuation.
- Heat by the plan's formula; burning needs the threshold and three sources.
- Now by topic with new, updated and burning chips; read marks per person.
- Topic page: every article with its similarity; Not this topic moves a story.
- A new model dissolves the open topics and embeds their stories again.
- Dashboard feed carries each section's hottest topics; About shows embed time per article.

## Reading (0.01.0)

Phase 0.01 of the plan: HMNews reads feeds and keeps only what it read in full.

- Feeds page for admins: add a feed or a site (feed discovered), section, weight, remove, OPML.
- Worker sidecar polls with ETag and backoff, reads each page, keeps a refusal reason per item.
- Qualifies on 150 words, no paywall, not the RSS summary again, at most 3 days old.
- Every fetch hop must resolve to public addresses; robots.txt honoured; 15 s and 5 MB caps.
- Same canonical URL or near-identical text (SimHash) is one story with every source.
- Now lists the stories of the last 24 hours with their sources.
- LAN-only `feeds/dash.json` in the shape hmaut's news sensor carries.
- Article text dropped after 30 days; settings live in HMC.

## Operator decisions in the plan (0.00.3)

Operator answers on hmnews#4: one household feed list, RSS on the LAN only, HMC badge only,
30 days of text, local models only.

- `docs/plan.md`: Decisions replace Open questions; feed tokens, Telegram and hosted digests removed.
- RSS gate: no global address in peer or `X-Forwarded-For`, else 404 (kit LAN-only rule).

## Routing to other apps in the plan (0.00.2)

Operator: topics reach HMC, hmbi, hmfin and hmtrip, by rule or by a Share button.

- `docs/plan.md`: routing section, `hm-news/1` carrier, phase 0.04 Routing.
- Delivery stays HMC's: Live rules through `classify` and `file`, no app-to-app RSS.

## Scope (0.00.1)

The plan before code: what HMNews reads, how it qualifies an article, groups topics, scores
heat, writes digests, and what it must not hold.

- `docs/plan.md`: journeys, pipeline, qualification, heat, rules, outputs, model fit, phases.
- Open questions for the operator at its end.
