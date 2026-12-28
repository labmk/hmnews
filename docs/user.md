# Using HMNews

HMNews runs under HMC, the control panel of the household's server. Words used below:

- **Topic**: one story, made of the articles about it from different feeds.
- **Heat**: how much attention a topic gets. More independent sources, and sooner, make it hotter.
- **Burning**: a topic that is hot enough and has at least three sources.
- **Feed**: a news site's RSS address, which HMNews reads.
- **Thread**: your own tab of the news, chosen by words and feeds.
- **Rule**: a standing choice to follow a subject or hide it.
- **Admin**: a person HMC gives the admin level for this app. Admins add feeds.

## Find your way

HMNews has two sections: **News** for reading and **Follow** for what you set up. On a phone they stand at the
bottom left, search at the bottom right and the tools above it. HMC's mark at the top left leads home; under the
app's name stands where you are and how much is new.

## Read the news

Open HMNews. **Now** shows the burning topics first, hottest on top, then every other topic by its
latest article. **More** at the end shows older ones. Each shows its summary, the number of sources
and the source links. Tap the headline to open the article itself; the topic then counts as read. Tap the
number of sources to open the topic: every article, how close each is to it, and the summary's facts with
the articles they came from. On a wide window the topic opens beside the list; Esc closes it.

The options button orders Now by heat or by time and can show unread topics only. HMNews remembers the choice in
this browser. **Muted topics** there lists what your rules hide.

When no model is set for grouping, Now lists single stories by time instead. When no model is set
for summaries, a topic shows its headlines and sources, and says why.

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

Open a topic and press **Follow** for a thread or **Mute** for a rule that hides it. Both open a form filled in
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
under **Send to apps**, an admin links a kind to the app it belongs in (events to HMBI, regulations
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

## Add and look after feeds (admins)

On **Follow**, press the plus and **Add a feed**: paste a feed URL or a site URL (its feed is found for you).
**Import and export** beside it reads and writes an OPML file.
The feed is read once at once, so you see straight away how many items it offered and how many
were readable. Tap a feed to set its section and weight (0 to 3) and to see its last fetch,
its counts, and why the last unreadable item failed (blocked, paywall, too short, not a web page).

## Dashboard

In the tools: burning topics with their heat line over 48 hours, the reading queue, model time per article and
per summary, and each feed's readable rate.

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
