# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What an archive of a channel remembers between runs, so that the next run goes on from where this one stopped.

Each channel has its own small file. Two parts are remembered separately, because a user can change what to save
between runs (only text first, then text and files):

* the text part: where the messages are written, and the highest message number whose text is safely in that file;
* the files part: which folder the files go to, the highest message number up to which every file has been dealt
  with, and which message each downloaded file belongs to.
"""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class PartState:
    target: str = ""  # the file (text) or the folder (files) this part has been writing to
    done: int = 0  # every message up to this number is finished for this part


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
                    "text": {"target": state.text.target, "done": state.text.done},
                    "files": {"target": state.files.target, "done": state.files.done},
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


def _part(data) -> PartState:
    if not isinstance(data, dict):
        return PartState()
    target, done = data.get("target"), data.get("done")
    return PartState(
        target=target if isinstance(target, str) else "",
        done=done if isinstance(done, int) and not isinstance(done, bool) and done >= 0 else 0,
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
