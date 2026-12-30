# Using HMNews

## Read the latest news

Open **News › Now**. Each topic groups articles about one story. Tap a headline to read the
original article and mark the topic as read. Select **More** for older stories.

Use the options button to sort by time or **Heat**, filter unread topics or view **Muted topics**.
Your browser remembers the sort order. On a phone, search and tools are at the bottom right.

## Compare coverage

Tap the source count to see the articles behind a topic. Follow the links beside each fact
in the summary to check its source. On wide screens, the topic opens beside the list.
Press Esc to close it.

### Search

The magnifier searches headlines, summaries, the titles of all articles and the names of their
feeds. All words you type must occur, in any order; capitals and accents do not matter, and part of a longer
word is enough from three letters on. Newest comes first.

Opened from a thread, it searches that thread; **Search all news** widens it. The cross brings back the
list where you left it. The search on HMC's start page finds topics too.

In the HM phone app every list shows the last 30 days, with **More** for older ones. Those 30 days and
your rules stay on the phone. Without a connection you can read them, change rules and correct a topic;
the changes are sent when the connection returns.

## Correct a topic

On a topic, press **Not this topic** beside an article that does not belong. It moves to a topic of
its own.

## Follow or hide a subject

Open a topic and choose **Follow** to create a personal news tab (a thread), or **Mute** to hide matching topics. Both open a form filled in
from the topic; nothing is kept before you save.

**Follow** lists your threads, your rules and, for admins, the feeds. The plus there adds one. A rule has:

- **Words**: any of, all of, none of. Matching ignores case and accents and takes whole words.
- **Feeds**: only topics from these feeds.
- **About**: a sentence describing the subject, matched by meaning.
- **Minimum heat**: only topics at least this hot.

Then choose what it does:

- **Feed**: your own RSS feed of matching topics.
- **Alert**: a badge in HMC when a matching topic burns, and again if its heat doubles. Dismiss it
  above Now. Reading the topic does not clear it.
- **Mute**: hide matching topics from your Now.

Admins can write household rules; a household alert is dismissed per person.

## Threads: your own tabs beside Now

A thread is a view of the news you switch to with a tab or a sideways swipe. HMNews opens on the tab
you used last. The number on a tab is how many topics got news since you last looked at it.

Press **New thread** in the tools or on **Follow**, and fill in:

- **Name**: the tab's name, up to 40 characters.
- **Any of these words**: leave it empty for every article.
- **None of these words**: an article with any of them is left out, whatever else it matches.
- **Only these feeds**: none ticked means every feed.
- **Looks back**: the last 24 hours, 3, 7 or 30 days.

Words are looked for in the headline, the feed's summary and the link, whole, without regard to case
or accents. What matches, and what is left out, shows under the form before you save.

In a thread a topic appears once, under its newest matching article. **N left out** at the end lists
the articles an excluded word took, each with that word, so you can correct the list. A thread hides
nothing anywhere else: what it leaves out is still in Now. What your rules mute is in no thread.

Admins can make a thread for the household, and add three starters: HN without AI, Today in Germany
and Markets. The starters add the Hacker News feed.

The phone app shows the same threads, with the same numbers, and keeps them for when there is no
connection. **Follow** in the phone app makes, changes and removes threads and rules; that needs a connection.

## Send topics to other apps

A summarised topic has a kind: a release, an event, a regulation, a deal or other. On **Follow**,
under **Send to apps**, an admin links a kind to the app it belongs in (events to HMbi, regulations
to HMFin, deals to HMTrip are suggested). The link starts nothing by itself: HMC copies new topics
of that kind only after someone makes the rule Live there. Next to each link stands its state:
Trying, Live, Stopped, or Waiting for HMC. Members see the links and cannot change them.

To send one topic by hand, open it and press **Share**:

- **Share…** hands the topic's title, summary and link to the phone or browser's share sheet.
- **Copy link** appears where the browser has no share sheet.
- **Send to an hm app…** appears when HMC is reachable, and sends the topic as it is to the apps
  HMC offers. What travels is the summary, its facts and the links to the sources, never the articles.

## On your home screen and the TV

The HMC widget shows five headlines in the order of Now: burning topics first, then the newest,
without what your rules mute. Each of your threads with news has a card of its own.

## Read in another RSS reader

Copy the digest feed address, or a rule's or a thread's feed address, into any RSS reader at home. These feeds
work on the home network only.

## Add or import feeds as an administrator

1. Open **Follow**, press the plus button and choose **Add a feed**.
2. Paste an RSS address or a website address. HMNews looks for the site’s feed automatically.
3. Check the result. HMNews checks the feed immediately and reports how many articles it could read.

Use **Import and export** for OPML files. Select a feed to change its section or weight (0 to 3).

## Understand topic ranking

**Heat** increases when independent sources cover the same story close together. A topic
needs at least three sources and enough heat to qualify as **Burning**. By default, **Now**
shows those topics first, then sorts the remaining stories by their latest article.

## Troubleshoot missing stories or summaries

- **No articles from a feed**. Select the feed in **Follow**. Check the last fetch and the reason
  for rejection, such as a paywall, blocked page or article below the minimum length.
- **Stories appear separately**. Check that HMC has a local grouping model configured.
- **Only headlines and links appear**. Check the summary model in HMC.
- **Updates are slow**. Open **Dashboard** in Tools to check the queue, processing times,
  each feed’s readable article rate and topic activity over the last 48 hours.

## Settings (in HMC)

| Setting | What it changes |
|---|---|
| Poll interval | How often each feed is checked |
| Shortest article | Fewer words than this and an article does not count |
| Oldest article | Older articles are skipped |
| Days of text kept | After this the article text is dropped; the link stays |
| Time zone | Times on the pages |
| Dashboard sections, items per section | What the Home Assistant feed carries |
| Topic join, burning heat | How close an article must be to join a topic; when a topic burns |
| Rule subject match | How close a topic must be to a rule's About sentence |
| Digest language | The language summaries are written in |
| Models | Grouping (`embed.text`) and summaries (`text.extract`). Grouping runs on a local model only. Summaries take any model; a hosted one is sent short excerpts of the articles |

## Languages

The pages follow your browser's language: English, German or Russian. Summaries use the Digest
language setting.
