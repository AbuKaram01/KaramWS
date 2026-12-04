# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The channel archiver, run against a fake Telegram: what it writes, what it skips, and how it goes on after a stop."""

import asyncio

import pytest
from telethon import errors

from karamws.telegram import Archiver, ArchiveSettings, EventKind, Outcome, SaveMode
from karamws.telegram.formatting import SEPARATOR_LINE
from karamws.telegram.state import StateStore
from telegram_support import FakeClient, FakeMessage, channel, document_media, photo_media, reactions


def settings(tmp_path, mode=SaveMode.BOTH, **overrides):
    values = {
        "channel": "@news_channel", "mode": mode,
        "text_path": tmp_path / "out" / "messages.txt", "files_dir": tmp_path / "out" / "files",
    }
    return ArchiveSettings(**{**values, **overrides})


def archive(tmp_path, client, *, stop=None, store=None, **overrides):
    """Run the archiver to its end; return (result, events)."""
    store = store or StateStore(tmp_path / "state")
    events = []

    async def go():
        archiver = Archiver(client, settings(tmp_path, **overrides), store, events.append, stop, message_delay=0)
        return await archiver.run()

    return asyncio.run(go()), events


def text_of(tmp_path):
    return (tmp_path / "out" / "messages.txt").read_text(encoding="utf-8")


def files_in(tmp_path):
    folder = tmp_path / "out" / "files"
    return sorted(path.name for path in folder.iterdir()) if folder.exists() else []


def numbered(count, **kwargs):
    return [FakeMessage(id=n, text=f"message {n}", **kwargs) for n in range(1, count + 1)]


# --- The text ---

def test_the_messages_are_written_in_order_with_their_details(tmp_path):
    client = FakeClient([
        FakeMessage(id=2, text="second", views=1500),
        FakeMessage(id=1, text="first", reactions=reactions(**{"👍": 3, "🔥": 1})),
    ])
    result, _events = archive(tmp_path, client, mode=SaveMode.TEXT)
    text = text_of(tmp_path)
    assert result.outcome is Outcome.DONE and result.stats.texts == 2
    assert text.index("first") < text.index("second")
    assert "👁️ Views: 1,500" in text and "👍×3, 🔥×1" in text
    assert "https://t.me/news_channel/1" in text and "📅 Date: 2026-01-02 03:04:05" in text
    assert text.count(SEPARATOR_LINE) == 2


def test_messages_without_text_are_counted_but_not_written(tmp_path):
    client = FakeClient([FakeMessage(id=1, text="hello"), FakeMessage(id=2), FakeMessage(id=3, media=photo_media())])
    result, _events = archive(tmp_path, client, mode=SaveMode.TEXT)
    assert (result.stats.messages, result.stats.texts) == (3, 1)
    assert text_of(tmp_path).count(SEPARATOR_LINE) == 1


def test_text_only_does_not_download_and_does_not_make_the_folder_of_files(tmp_path):
    client = FakeClient([FakeMessage(id=1, text="a", media=photo_media())])
    archive(tmp_path, client, mode=SaveMode.TEXT)
    assert client.downloaded == [] and not (tmp_path / "out" / "files").exists()


# --- The files ---

def test_photos_and_documents_are_downloaded_with_their_names_and_nothing_is_left_half_downloaded(tmp_path):
    client = FakeClient([
        FakeMessage(id=1, media=photo_media()),
        FakeMessage(id=2, media=document_media("report.pdf", size=120)),
    ])
    result, events = archive(tmp_path, client, mode=SaveMode.FILES)
    assert files_in(tmp_path) == ["photo_1.jpg", "report.pdf"]
    assert (tmp_path / "out" / "files" / "report.pdf").stat().st_size == 120
    assert result.stats.files == 2 and not (tmp_path / "out" / "messages.txt").exists()
    saved = [event for event in events if event.kind is EventKind.SAVED]
    assert [event.title for event in saved] == ["photo_1.jpg", "report.pdf"] or {e.title for e in saved} == {
        "photo_1.jpg", "report.pdf",
    }
    assert any(event.detail == "120 B" for event in saved)


def test_a_document_without_a_name_gets_one_from_its_message_number_and_type(tmp_path):
    client = FakeClient([FakeMessage(id=7, media=document_media(None, mime="video/mp4"))])
    archive(tmp_path, client, mode=SaveMode.FILES)
    assert files_in(tmp_path) == ["unnamed_file_7.mp4"]


def test_a_name_that_tries_to_leave_the_folder_stays_inside_it(tmp_path):
    client = FakeClient([FakeMessage(id=1, media=document_media("../../evil.txt"))])
    result, _events = archive(tmp_path, client, mode=SaveMode.FILES)
    assert result.stats.files == 1 and len(files_in(tmp_path)) == 1 and "evil.txt" in files_in(tmp_path)[0]
    assert not (tmp_path / "evil.txt").exists() and not (tmp_path.parent / "evil.txt").exists()


def test_only_the_chosen_file_types_are_taken(tmp_path):
    client = FakeClient([
        FakeMessage(id=1, media=document_media("a.pdf")),
        FakeMessage(id=2, media=document_media("b.mp4", mime="video/mp4")),
        FakeMessage(id=3, media=photo_media()),
    ])
    archive(tmp_path, client, mode=SaveMode.FILES, extensions=frozenset({"pdf", "jpg"}))
    assert files_in(tmp_path) == ["a.pdf", "photo_3.jpg"]


def test_the_name_filter_applies_to_documents_and_never_to_photos(tmp_path):
    client = FakeClient([
        FakeMessage(id=1, media=document_media("invoice-march.pdf")),
        FakeMessage(id=2, media=document_media("holiday.pdf")),
        FakeMessage(id=3, media=photo_media()),
    ])
    archive(tmp_path, client, mode=SaveMode.FILES, name_contains="invoice")
    assert files_in(tmp_path) == ["invoice-march.pdf", "photo_3.jpg"]


def test_two_different_files_with_one_name_are_both_kept(tmp_path):
    client = FakeClient([
        FakeMessage(id=1, media=document_media("report.pdf", size=10)),
        FakeMessage(id=2, media=document_media("report.pdf", size=20)),
    ])
    result, _events = archive(tmp_path, client, mode=SaveMode.FILES)
    assert files_in(tmp_path) == ["report.pdf", "report_2.pdf"] and result.stats.files == 2


def test_a_file_already_in_the_folder_is_not_downloaded_again_even_without_remembered_progress(tmp_path):
    folder = tmp_path / "out" / "files"
    folder.mkdir(parents=True)
    (folder / "report.pdf").write_bytes(b"x" * 10)  # from an earlier tool: same name, same size
    client = FakeClient([FakeMessage(id=1, media=document_media("report.pdf", size=10))])
    result, _events = archive(tmp_path, client, mode=SaveMode.FILES)
    assert client.downloaded == [] and (result.stats.skipped, result.stats.files) == (1, 0)
    assert files_in(tmp_path) == ["report.pdf"]


def test_at_most_five_downloads_run_at_once(tmp_path):
    messages = [FakeMessage(id=n, media=document_media(f"f{n}.bin", mime="application/x-bin")) for n in range(1, 21)]
    client = FakeClient(messages)
    client.download_delay = 0.01
    result, _events = archive(tmp_path, client, mode=SaveMode.FILES)
    assert result.stats.files == 20 and 2 <= client.most_running <= 5


# --- Going on from where it stopped ---

def test_a_second_run_does_only_what_is_new(tmp_path):
    client = FakeClient([FakeMessage(id=1, text="one", media=photo_media()), FakeMessage(id=2, text="two")])
    archive(tmp_path, client)
    client.messages.append(FakeMessage(id=3, text="three", media=document_media("c.pdf")))
    result, _events = archive(tmp_path, client)
    text = text_of(tmp_path)
    assert [text.count(word) for word in ("one", "two", "three")] == [1, 1, 1]
    assert files_in(tmp_path) == ["c.pdf", "photo_1.jpg"] and result.stats.messages == 1 and result.stats.files == 1


def test_starting_over_rewrites_the_text_and_does_not_download_the_files_again(tmp_path):
    client = FakeClient([FakeMessage(id=1, text="one", media=photo_media())])
    archive(tmp_path, client)
    client.downloaded.clear()
    result, _events = archive(tmp_path, client, resume=False)
    assert text_of(tmp_path).count("one") == 1 and client.downloaded == [] and result.stats.skipped == 1


@pytest.mark.parametrize("stop_at", [1, 2, 9, 12, 23, 30])
def test_a_stopped_run_is_continued_without_repeating_or_losing_anything(tmp_path, stop_at):
    messages = [FakeMessage(id=n, text=f"message {n}", media=document_media(f"f{n}.pdf", size=n)) for n in range(1, 31)]
    client = FakeClient(messages)
    stop = asyncio.Event()
    client.on_download = lambda message_id: stop.set() if message_id == stop_at else None
    client.download_delay = 0.001
    first, _events = archive(tmp_path, client, stop=stop)
    assert first.outcome is Outcome.STOPPED

    second, _events = archive(tmp_path, client)
    assert second.outcome is Outcome.DONE
    text = text_of(tmp_path)
    assert all(text.count(f"message {n}\n") == 1 for n in range(1, 31))  # every text once
    assert files_in(tmp_path) == sorted(f"f{n}.pdf" for n in range(1, 31))  # every file, none half-done
    assert not [name for name in files_in(tmp_path) if name.endswith(".part")]


def test_the_progress_never_gets_past_a_download_that_did_not_finish(tmp_path):
    messages = [FakeMessage(id=n, media=document_media(f"f{n}.pdf")) for n in range(1, 6)]
    client = FakeClient(messages)
    client.download_errors[2] = [OSError("disk full")]
    store = StateStore(tmp_path / "state")
    result, events = archive(tmp_path, client, mode=SaveMode.FILES, store=store)
    assert result.stats.failed == 1 and result.stats.files == 4
    failed = [event for event in events if event.kind is EventKind.FAILED]
    assert failed[0].title == "f2.pdf" and "disk full" in failed[0].detail
    assert store.load(str(channel().id)).files.done == 1  # the next run starts after message 1

    retry, _events = archive(tmp_path, client, mode=SaveMode.FILES, store=store)
    assert files_in(tmp_path) == [f"f{n}.pdf" for n in range(1, 6)]
    assert (retry.stats.files, retry.stats.skipped) == (1, 3)


def test_adding_the_files_to_a_text_only_archive_downloads_the_old_files_and_does_not_repeat_the_text(tmp_path):
    client = FakeClient([FakeMessage(id=1, text="one", media=photo_media()), FakeMessage(id=2, text="two")])
    archive(tmp_path, client, mode=SaveMode.TEXT)
    result, _events = archive(tmp_path, client, mode=SaveMode.BOTH)
    assert text_of(tmp_path).count("one") == 1 and files_in(tmp_path) == ["photo_1.jpg"]
    assert result.stats.texts == 0 and result.stats.files == 1


def test_a_new_text_file_gets_the_whole_channel_and_the_old_one_is_left_alone(tmp_path):
    client = FakeClient(numbered(3))
    archive(tmp_path, client, mode=SaveMode.TEXT)
    other = tmp_path / "other.txt"
    result, _events = archive(tmp_path, client, mode=SaveMode.TEXT, text_path=other)
    assert result.stats.texts == 3 and other.read_text(encoding="utf-8").count(SEPARATOR_LINE) == 3
    assert text_of(tmp_path).count(SEPARATOR_LINE) == 3


def test_a_text_file_the_user_deleted_is_written_again(tmp_path):
    client = FakeClient(numbered(2))
    archive(tmp_path, client, mode=SaveMode.TEXT)
    (tmp_path / "out" / "messages.txt").unlink()
    archive(tmp_path, client, mode=SaveMode.TEXT)
    assert text_of(tmp_path).count(SEPARATOR_LINE) == 2


def test_each_channel_remembers_its_own_progress(tmp_path):
    store = StateStore(tmp_path / "state")
    archive(tmp_path, FakeClient(numbered(3), channel("first_channel", 111)), mode=SaveMode.TEXT, store=store,
            channel="first_channel")
    other = FakeClient(numbered(5), channel("second_channel", 222))
    result, _events = archive(tmp_path, other, mode=SaveMode.TEXT, store=store, channel="second_channel",
                              text_path=tmp_path / "second.txt")
    assert result.stats.messages == 5


# --- Telegram asking to wait ---

def test_a_request_to_wait_while_reading_is_waited_out_and_nothing_is_written_twice(tmp_path):
    client = FakeClient(numbered(6))
    client.flood_waits[4] = 0
    result, events = archive(tmp_path, client, mode=SaveMode.TEXT)
    assert result.outcome is Outcome.DONE and text_of(tmp_path).count(SEPARATOR_LINE) == 6
    assert any(event.kind is EventKind.NOTICE and "wait" in event.title for event in events)


def test_a_request_to_wait_while_downloading_is_waited_out_and_the_download_retried(tmp_path):
    client = FakeClient([FakeMessage(id=1, media=document_media("a.pdf"))])
    client.download_errors[1] = [errors.FloodWaitError(request=None, capture=0)]
    result, events = archive(tmp_path, client, mode=SaveMode.FILES)
    assert files_in(tmp_path) == ["a.pdf"] and result.stats.failed == 0
    assert any(event.kind is EventKind.NOTICE for event in events)


def test_a_download_that_keeps_being_told_to_wait_is_reported_as_failed(tmp_path):
    client = FakeClient([FakeMessage(id=1, media=document_media("a.pdf"))])
    client.download_errors[1] = [errors.FloodWaitError(request=None, capture=0) for _ in range(10)]
    result, _events = archive(tmp_path, client, mode=SaveMode.FILES)
    assert result.stats.failed == 1 and files_in(tmp_path) == []


def test_an_expired_file_reference_is_renewed_and_the_download_retried(tmp_path):
    client = FakeClient([FakeMessage(id=1, media=document_media("a.pdf"))])
    client.download_errors[1] = [errors.FileReferenceExpiredError(request=None)]
    result, _events = archive(tmp_path, client, mode=SaveMode.FILES)
    assert files_in(tmp_path) == ["a.pdf"] and result.stats.failed == 0


# --- Stopping and failing ---

def test_stopping_before_it_starts_does_nothing_and_says_so(tmp_path):
    stop = asyncio.Event()
    stop.set()
    result, _events = archive(tmp_path, FakeClient(numbered(5)), stop=stop)
    assert result.outcome is Outcome.STOPPED and result.stats.messages == 0


@pytest.mark.parametrize(
    ("typed", "expected"),
    [("@no_such_channel", "no channel called"), ("not a channel!", "does not look like"), ("", "Type the channel")],
)
def test_a_channel_that_cannot_be_found_is_explained(tmp_path, typed, expected):
    result, _events = archive(tmp_path, FakeClient(numbered(1)), channel=typed)
    assert result.outcome is Outcome.FAILED and expected in result.error


def test_a_private_channel_is_explained(tmp_path):
    client = FakeClient(numbered(1))

    async def refuse(reference):
        raise errors.ChannelPrivateError(request=None)

    client.get_entity = refuse
    result, _events = archive(tmp_path, client)
    assert result.outcome is Outcome.FAILED and "private" in result.error


def test_settings_that_cannot_be_run_are_explained_before_anything_happens(tmp_path):
    result, _events = archive(tmp_path, FakeClient(numbered(1)), mode=SaveMode.TEXT, text_path=None)
    assert result.outcome is Outcome.FAILED and "where to save" in result.error


def test_a_place_that_cannot_be_written_is_explained(tmp_path):
    blocked = tmp_path / "blocked"
    blocked.mkdir()
    result, _events = archive(tmp_path, FakeClient(numbered(1)), mode=SaveMode.TEXT, text_path=blocked)
    assert result.outcome is Outcome.FAILED and "Cannot write there" in result.error


def test_a_failure_in_the_middle_keeps_what_was_done_and_says_what_happened(tmp_path):
    client = FakeClient(numbered(5))

    async def breaking(entity, reverse=True, min_id=0):
        for message in client.messages:
            if message.id > min_id:
                if message.id == 4:
                    raise ConnectionError("network down")
                yield message

    client.iter_messages = breaking
    result, _events = archive(tmp_path, client, mode=SaveMode.TEXT)
    assert result.outcome is Outcome.FAILED and "Could not reach Telegram" in result.error
    assert text_of(tmp_path).count(SEPARATOR_LINE) == 3 and result.stats.texts == 3
    result, _events = archive(tmp_path, FakeClient(numbered(5)), mode=SaveMode.TEXT)  # and it can be continued
    assert result.stats.texts == 2 and text_of(tmp_path).count(SEPARATOR_LINE) == 5


def test_the_counts_in_every_event_are_the_counts_at_that_moment(tmp_path):
    client = FakeClient([FakeMessage(id=n, text="t", media=photo_media()) for n in range(1, 4)])
    _result, events = archive(tmp_path, client)
    saved = [event for event in events if event.kind is EventKind.SAVED]
    assert [event.stats.files for event in saved] == [1, 2, 3]
    assert events[-1].kind is EventKind.PROGRESS and events[-1].stats.files == 3
