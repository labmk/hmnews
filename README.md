# HMNews

**Compare how different publications cover the same story.**

Follow RSS feeds on your own server. HMNews groups related articles into topics, summarises
the coverage and links each fact to its sources. You can open the original articles to see
where accounts differ.

![The HMNews start page: topics with a summary, the number of sources and links to them.](docs/images/main.png)

## Personalise your news

- Browse **Now** by publication time or by the number and timing of independent sources.
- Follow a subject by keyword, feed or description. Hide unwanted topics or create a personal RSS feed.
- Send a topic to another app with **Share** or set up automatic routing in **Follow**.
- Check **Dashboard** to find feeds with unreadable articles and monitor processing times.

## Install

In the [HMC](https://github.com/labmk/HMC) **App Store**, select **HMNews** and press **Install**.
An administrator can add a feed or import an OPML file in **Follow**. Choose a local grouping
model and a summary model in HMC’s **Models** settings. Without grouping, **Now** lists
individual stories. Without summaries, you can still read headlines and follow source links.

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
