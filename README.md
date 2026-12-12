# KaramWS

**Karam Web Scraper.** Saves web articles, and Telegram channels, on your own computer. No cloud, no one else's
server. It has two tabs:

- **Articles**: give it the links of articles, one by one, and it saves each article as a Markdown file.
- **Telegram**: sign in to your Telegram account once, name a channel, and it saves the channel's messages into a text
  file and its photos and files into a folder.

## Articles

One link is one article: KaramWS does not search a site, a section or a category for articles. You decide which
articles to save by adding their links, and it saves exactly those.

Pages that only show their content after JavaScript runs are read with a real browser (Chromium, driven by Playwright),
which the installers carry. It follows `robots.txt`, pauses between requests, skips what it already saved, and can tell
you with a desktop notification when it is done.

Open **KaramWS** from your applications menu (or run `karamws-gui`). Paste the link of an article and press **Add**
(or Enter); add the next one the same way, and so on. The links are listed under the field, each with a button to
remove it, and you can paste several at once. Choose the folder (default `Documents/Articles`) and press **Start**:
the articles are saved in the order you added them, and a link that cannot be read does not stop the others.
**Stop** finishes the article being downloaded, then stops.

The articles are saved as `<folder>/<site>/<title>-<hash>.md`; running again skips what is already saved, so an
interrupted run can simply be started again. The pause between requests, `robots.txt` and the browser can be changed
in **Preferences**.

## Telegram

1. **Get an API ID and hash**, once. Telegram gives every user a pair for free: sign in at https://my.telegram.org and
   open *API development tools*. Type them in **Preferences, Telegram**. They stay on this computer.
2. In the **Telegram** tab, press **Sign In** and follow the steps: your phone number, the code Telegram sends to your
   Telegram app, and your password if the account has two-step verification. You stay signed in until you press
   **Sign Out**.
3. Press **Add Channel** and type the channel (`news_channel`, `@news_channel`, a `t.me` link, or its number). Every
   channel has settings of its own: what to save (text, files, or both), the time period, the limits below, and whether
   to continue from where it stopped. Add as many channels as you like. Choose the folder, and press **Start**.

**Start** saves the channels that are switched on, one after the other (so that Telegram's limits on one account are
respected), and shows which one is under way and, at the end, a line for each with its counts and a button for its
folder. A channel that cannot be opened is reported and the next one goes on. **Stop** ends the one under way, keeps
what it saved, and leaves the rest unstarted. The play button of a channel saves only that channel, even if it is
switched off. The channels and their settings are kept in `telegram_channels.json` in the data folder.

Every channel that ends is recorded in the **History** (main menu), next to the jobs of articles, with its counts, how
it ended and how it was set up. Its button *Use these settings again* opens the channel with the same settings (to
edit it if it is in the list, to add it if it is not). Preferences decide whether a history is kept and how long it is.

Each channel gets its own folder, `<folder>/<channel>/`, with `messages.txt` (every message with its views, reactions,
date and link) and `files/`. You can limit the files to some types, which you tick in a list (documents, images, video, audio, archives, programs;
with a search, and a box to add a type that is not in it, such as `djvu`), or to names that have one of some words.
The texts can be limited too: only the messages whose text has one of the words or phrases you type (separated by
commas) are written to `messages.txt`. The case of letters, the marks over Arabic letters and the shape of the alef
do not matter. The words of the texts do not decide which files are downloaded: files have their own filter.

The **time period** limits both the text and the files: all time, the last 24 hours, 7, 30 or 90 days or the last year,
or a custom range of days (counted on your computer's clock, the last day included). KaramWS starts at the first message
of the period and stops at its end, it does not read the whole channel. The dates in `messages.txt` stay in UTC.

- It **continues where it stopped**: stop it, close the program or lose the connection, and the next run does only what
  is left. Nothing is written twice and no file is lost; a file only has its real name once it is downloaded completely.
- It remembers where in time what it saved begins. A later period that starts after that, or the same one, goes on
  from where it stopped; one that starts **earlier** saves the text again from the new start (the files already in the
  folder are not downloaded again), and the program says so. The filters are remembered the same way (the types and
  name words of the files, the words of the texts): asking for **more** than last time looks at the older messages
  again (the text is written again with the new words), asking for the same or less just goes on.
- Two different files with the same name are both kept; the same file is never downloaded again.
- When Telegram asks it to slow down, it waits and goes on.
- The session (what keeps you signed in) is a file only you can read, in the program's data folder. It gives access to
  your account: do not share it. **Sign Out** removes it.

The first time it opens, a short **welcome guide** shows what it does, offers to download the browser (Chromium) when
the installation does not carry one, and lets you choose the folder.

## License

AGPL-3.0-or-later. See `LICENSE`. Copyright 2026 AbuKaram01.
