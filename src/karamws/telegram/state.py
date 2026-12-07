# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What an archive of a channel remembers between runs, so that the next run goes on from where this one stopped.

Each channel has its own small file. Two parts are remembered separately, because a user can change what to save
between runs (only text first, then text and files):

* the text part: where the messages are written, and the highest message number whose text is safely in that file;
* the files part: which folder the files go to, the highest message number up to which every file has been dealt
  with, and which message each downloaded file belongs to.

Each part also remembers where in time what it saved begins, so that a later run knows whether a time period it is
asked for is already covered, can simply be continued, or needs the part to start over (see ``covers_from``).
"""

import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

# What ``PartState.since`` holds for a part that began at the very first message of the channel. It is also what a
# state file from before time periods existed means: every run then began there.
FROM_THE_BEGINNING = ""


@dataclass
class PartState:
    target: str = ""  # the file (text) or the folder (files) this part has been writing to
    done: int = 0  # every message up to this number is finished for this part
    since: str = FROM_THE_BEGINNING  # when the messages this part saved begin: an ISO moment, or from the beginning

    def covers_from(self, wanted: datetime | None) -> bool:
        """Whether what this part saved already reaches back as far as ``wanted`` (None: the first message)."""
        if self.since == FROM_THE_BEGINNING:
            return True
        if wanted is None:
            return False
        try:
            return datetime.fromisoformat(self.since) <= wanted
        except (ValueError, TypeError):
            return False  # a moment that cannot be read tells nothing: start over to be sure


@dataclass
class ChannelState:
    text: PartState = field(default_factory=PartState)
    files: PartState = field(default_factory=PartState)
    downloaded: dict[str, str] = field(default_factory=dict)  # message number -> file name in the folder


class StateStore:
    def __init__(self, directory: Path):
        self._directory = directory

    def load(self, key: str) -> ChannelState:
        """The state of the channel, or a fresh one when there is none or its file is damaged."""
        try:
            data = json.loads(self._path(key).read_text(encoding="utf-8"))
            return ChannelState(
                text=_part(data.get("text")),
                files=_part(data.get("files")),
                downloaded={
                    str(number): name
                    for number, name in (data.get("downloaded") or {}).items()
                    if isinstance(name, str)
                },
            )
        except (OSError, ValueError, AttributeError):
            return ChannelState()

    def save(self, key: str, state: ChannelState) -> None:
        """Write the state so that a crash while writing cannot leave half a file behind."""
        self._directory.mkdir(parents=True, exist_ok=True)
        path = self._path(key)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(
            json.dumps(
                {
                    "text": _saved(state.text),
                    "files": _saved(state.files),
                    "downloaded": state.downloaded,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        os.replace(temporary, path)

    def _path(self, key: str) -> Path:
        safe = "".join(character for character in key if character.isalnum() or character in "-_")
        return self._directory / f"{safe or 'channel'}.json"


def _saved(part: PartState) -> dict:
    return {"target": part.target, "done": part.done, "since": part.since}


def _part(data) -> PartState:
    if not isinstance(data, dict):
        return PartState()
    target, done = data.get("target"), data.get("done")
    since = data.get("since", FROM_THE_BEGINNING)  # a file from before time periods has none: it began at the start
    return PartState(
        target=target if isinstance(target, str) else "",
        done=done if isinstance(done, int) and not isinstance(done, bool) and done >= 0 else 0,
        since=since if isinstance(since, str) else "unknown",  # damaged: covers nothing, so the part starts over
    )


class Frontier:
    """The highest message number up to which every message has been completely dealt with.

    Messages are handed out in order, but their downloads finish in any order: the number may only go as far as
    the oldest message whose download is still running.
    """

    def __init__(self, start: int):
        self._seen = start
        self._pending: set[int] = set()

    def seen(self, message_id: int) -> None:
        """A message was looked at and needs no more work."""
        self._seen = max(self._seen, message_id)

    def begin(self, message_id: int) -> None:
        """A message started work that takes time (a download)."""
        self._pending.add(message_id)
        self._seen = max(self._seen, message_id)

    def finish(self, message_id: int) -> None:
        self._pending.discard(message_id)

    @property
    def value(self) -> int:
        return min(self._pending) - 1 if self._pending else self._seen
