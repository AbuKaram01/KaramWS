# KaramWS

**Karam Web Scraper.** Give it the links of articles, one by one, and it saves each article as a Markdown file on your
own computer. No account, no cloud.

One link is one article: KaramWS does not search a site, a section or a category for articles. You decide which
articles to save by adding their links, and it saves exactly those.

Pages that only show their content after JavaScript runs are read with a real browser (Chromium, driven by Playwright),
which the installers carry. It follows `robots.txt`, pauses between requests, skips what it already saved, and can tell
you with a desktop notification when it is done.

## Use

Open **KaramWS** from your applications menu (or run `karamws-gui`). Paste the link of an article and press **Add**
(or Enter); add the next one the same way, and so on. The links are listed under the field, each with a button to
remove it, and you can paste several at once. Choose the folder (default `Documents/Articles`) and press **Start**:
the articles are saved in the order you added them, and a link that cannot be read does not stop the others.
**Stop** finishes the article being downloaded, then stops.

The first time it opens, a short **welcome guide** shows what it does, offers to download the browser (Chromium) when
the installation does not carry one, and lets you choose the folder.

From a terminal:

```bash
karamws "https://example.com/2026/some-post/"                                  # one article
karamws "https://example.com/a/" "https://example.org/b/" -o articles          # several, into ./articles
```

Options: `--delay SECONDS`, `--ignore-robots`, `--no-browser`, `--version`. The articles are saved as
`output/<site>/<title>-<hash>.md`; running again skips what is already saved, so an interrupted run can simply be
started again.

## License

AGPL-3.0-or-later. See `LICENSE`. Copyright 2026 AbuKaram01.
