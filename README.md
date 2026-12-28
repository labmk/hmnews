# HMNews

HMNews is a news reader that summarises. It opens every article of the subscribed feeds in full,
groups the articles into topics across sources, and writes one short summary per topic with the model
of your choice.

It is for a household that runs HMC. Sign-in, settings and the models come from HMC. The news text
stays in the house, except short excerpts for a summary when a hosted model is chosen.

![The HMNews start page: topics with a summary, the number of sources and links to them.](docs/images/main.png)

## What you get

- **Now**: the burning topics, then the newest, each with a summary, how many sources
  carry it, and links to them.
- **Only real articles**: a headline, a teaser or a paywalled page never counts. Each feed shows
  how many of its items were readable.
- **Topics across sources**: the same story from five sites is one topic. A topic heats up as more
  independent sources pick it up; one site repeating itself does not.
- **Rules**: follow a subject by words, by feed or by a sentence describing it. A rule can give
  you your own RSS feed, raise an alert in HMC when a topic burns, or hide a subject.
- **To other apps**: link a kind of topic (event, regulation, deal) to an app on Follow, and HMC
  copies new topics there; **Share** on a topic sends one by hand.
- **RSS out**: the summaries as a feed for any reader on the home network.
- **Dashboard**: burning topics with their heat over two days, the reading queue, model time, and
  each feed's health; also a feed for a Home Assistant tile.
- **Phone**: Now, topics and rules open in the HM phone app, and the last 30 days work without a
  connection.
- English, German and Russian.

## Install

HMNews runs under HMC, a control panel for a small home server that installs, updates and backs up
apps like this one. Get HMC first: <https://github.com/labmk/HMC>.

1. In HMC open the **App Store**.
2. Choose **HMNews**.
3. Press **Install**.

Then an admin adds feeds (a feed URL, a site URL, or an OPML file) on **Follow**. Settings are in
HMC under the app's settings. Choose the models in HMC's **Models** section.

## Limits

- It runs only under HMC, not on its own.
- Grouping runs on a local model only. Summaries take any model; a hosted one is sent short
  excerpts of the articles.
- No paywall bypass, no logins or cookies for sites, and `robots.txt` is honoured. A paywalled
  page does not count as an article.
- It never republishes article text: its outputs carry the summary and links.
- The RSS feeds work on the home network only.
- The phone app keeps the last 30 days. Making a thread or a rule there needs a connection.
- The German and Russian texts are machine-written.

## Documentation

- [How to use it](docs/user.md)
- [How it is built](docs/architecture.md)
- [Running it](docs/operations.md)
- [Development](docs/development.md)
- [Contributing](CONTRIBUTING.md) and [security](SECURITY.md)
- [Changes](CHANGELOG.md)

## Licence

MIT, full text in [LICENSE](LICENSE). Others' work: [third-party notices](THIRD-PARTY.md).

Made with AI, directed by a human: [AI declaration](AI-DECLARATION.md).
