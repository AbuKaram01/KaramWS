# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The command line."""

import io

import pytest

import karamws
from karamws import cli
from karamws.core import ScrapeEvent, ScrapeStatus


def test_the_version_is_reported(capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--version"])
    assert stopped.value.code == 0
    assert capsys.readouterr().out.strip() == f"KaramWS {karamws.__version__}"


def test_a_link_is_required(capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main([])
    assert stopped.value.code == 2
    assert "URL" in capsys.readouterr().err


@pytest.mark.parametrize("option", [["--kind", "section"], ["--limit", "5"]])
def test_there_are_no_options_for_sections_or_sites_any_more(capsys, option):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["https://example.com/post/", *option])
    assert stopped.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err


def test_what_is_not_a_web_link_is_refused_before_anything_is_downloaded(capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["https://example.com/post/", "not a link"])
    assert stopped.value.code == 2
    assert "not a web link: 'not a link'" in capsys.readouterr().err


class RecordingScraper:
    """Stands in for the engine: records the links it is given and says it saved each one."""

    def __init__(self):
        self.asked = []

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def scrape(self, urls):
        self.asked = list(urls)
        for url in self.asked:
            yield ScrapeEvent(ScrapeStatus.SAVED, url, "/out/saved.md")


def test_several_links_are_saved_in_the_order_given_and_typed_the_way_people_type_them(monkeypatch, capsys, tmp_path):
    scraper = RecordingScraper()
    monkeypatch.setattr(cli, "build_scraper", lambda output, config: scraper)
    code = cli.main(["example.com/a", "https://example.org/b/", "-o", str(tmp_path)])
    assert code == 0
    assert scraper.asked == ["https://example.com/a", "https://example.org/b/"]
    out = capsys.readouterr().out
    assert "[saved] https://example.com/a" in out and "Saved 2, skipped 0, failed 0." in out


def test_a_console_that_cannot_show_arabic_letters_does_not_stop_the_program(monkeypatch):
    """A Windows pipe is cp1252: the name of a file saved from an Arabic title must not raise after it was saved."""
    pipe = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict", write_through=True)
    monkeypatch.setattr(cli.sys, "stdout", pipe)
    monkeypatch.setattr(cli.sys, "stderr", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    cli._make_output_safe()
    event = ScrapeEvent(ScrapeStatus.SAVED, "https://موقع.مصر/مقال", "/home/me/مقال-one-1234567890.md")
    print(cli._describe(event), flush=True)
    written = pipe.buffer.getvalue().decode("ascii")
    assert "\\u0645" in written and "one-1234567890.md" in written


def test_output_is_left_alone_when_there_is_no_console(monkeypatch):
    monkeypatch.setattr(cli.sys, "stdout", None)
    monkeypatch.setattr(cli.sys, "stderr", None)
    cli._make_output_safe()  # pythonw has no streams: nothing to do, and no error
