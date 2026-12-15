"""Copying and moving between the two Files panels, for both interfaces.

The TUI (widgets/files_section.py) and the desktop window (zir/gui) differ only in
how they ask "overwrite?" and show progress: they pass a `TransferUI`.
"""

from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Protocol

from .filesystems import Cancelled, Conflict, FileSystem, FsError, copy_items, is_inside, plan_copy, removable
from .i18n import _

# Answers to "the file already exists": this one / skip it / all / none / only the older ones.
ANSWERS = ("yes", "no", "all", "none", "newer", "cancel")
PROGRESS_EVERY = 0.1  # seconds between progress updates


class TransferUI(Protocol):
    async def ask_overwrite(self, conflict: Conflict, number: int, total: int) -> str:
        """One of ANSWERS."""

    def start(self, total_bytes: int, files: int) -> None:
        """Copying starts (on the event loop)."""

    def advance(self, done_bytes: int, name: str) -> None:
        """Progress; called from the copying thread at most every PROGRESS_EVERY seconds."""

    def phase(self, text: str) -> None:
        """A step without a byte count: moving, deleting the originals (on the event loop)."""


@dataclass
class TransferResult:
    copied: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)
    cancelled: bool = False
    nothing: bool = False  # the user skipped every file

    @property
    def ok(self) -> bool:
        return not self.cancelled and not self.errors and not self.nothing


def check_destination(source: FileSystem, folder: str, names: list[str], target: FileSystem,
                      destination: str) -> None:
    """Raise FsError for a copy onto itself or a folder into itself."""
    if source is not target:
        return
    if destination.rstrip("/\\") == folder.rstrip("/\\"):
        raise FsError(_("Cannot copy a file onto itself"))
    if any(is_inside(source, folder, name, destination) for name in names):
        raise FsError(_("Cannot copy a folder into itself"))


async def transfer(source: FileSystem, folder: str, names: list[str], target: FileSystem, destination: str,
                   move: bool, ui: TransferUI, cancel: threading.Event | None = None,
                   to_thread: Callable[..., Awaitable] = asyncio.to_thread) -> TransferResult:
    """Copy (or move) `names` from `folder` of `source` into `destination` of `target`.

    FsError from planning is raised (nothing was copied yet); errors while copying
    end up in the result, as do a cancel and skipped files.
    """
    cancel = cancel or threading.Event()
    result = TransferResult()
    if move and source is target:
        ui.phase(_("Moving…"))
        for name in names:
            try:
                await to_thread(source.rename, source.join(folder, name), source.join(destination, name))
                result.copied += 1
            except FsError as exc:
                result.errors.append(f"{name}: {exc}")
        return result

    items, conflicts, problems, blocked = await to_thread(plan_copy, source, folder, names, target, destination)
    result.errors += problems
    skip: set[str] = set(blocked)
    decision = ""
    for number, conflict in enumerate(conflicts, 1):
        rel = conflict.source.rel
        older = conflict.source.mtime <= conflict.target.mtime
        if decision == "all":
            continue
        if decision == "none" or (decision == "newer" and older):
            skip.add(rel)
            continue
        if decision == "newer":
            continue
        answer = await ui.ask_overwrite(conflict, number, len(conflicts))
        if answer == "cancel":
            result.cancelled = True
            return result
        if answer == "no":
            skip.add(rel)
        elif answer in ("all", "none", "newer"):
            decision = answer
            if answer == "none" or (answer == "newer" and older):
                skip.add(rel)
    result.skipped = len(skip)
    chosen = [item for item in items if item.rel not in skip]
    files = [item for item in chosen if item.kind != "dir"]
    if not chosen:
        result.nothing = True
        return result

    total = sum(item.size for item in files)
    ui.start(total, len(files))
    state = {"done": 0, "shown": 0.0}

    def tick(count: int, name: str) -> None:
        state["done"] += count
        now = time.monotonic()
        if now - state["shown"] >= PROGRESS_EVERY:
            state["shown"] = now
            ui.advance(state["done"], name)

    try:
        result.errors += await to_thread(copy_items, source, folder, names, items, target, destination, skip,
                                         tick, cancel)
    except Cancelled:
        result.cancelled = True
    except FsError as exc:
        if cancel.is_set():
            result.cancelled = True
        else:
            result.errors.append(str(exc))
    if result.cancelled or cancel.is_set():
        result.cancelled = True
        return result
    ui.advance(total, "")
    result.copied = len(files)
    if move and not result.errors:
        ui.phase(_("Deleting the originals…"))
        try:
            await to_thread(source.remove, folder, removable(names, skip))
        except FsError as exc:
            result.errors.append(str(exc))
    return result
