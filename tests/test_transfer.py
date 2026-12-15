"""zir/transfer.py: copy / move with "overwrite?" answers, shared by the TUI and the window."""

import asyncio
import os
import time

import pytest

from zir.filesystems import FsError, LocalFS
from zir.transfer import check_destination, transfer


class Ui:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []
        self.started = None
        self.progress = []
        self.phases = []

    async def ask_overwrite(self, conflict, number, total):
        self.asked.append((conflict.source.rel, number, total))
        return self.answers.pop(0)

    def start(self, total_bytes, files):
        self.started = (total_bytes, files)

    def advance(self, done, name):
        self.progress.append(done)

    def phase(self, text):
        self.phases.append(text)


def write(path, text, age=0.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    if age:
        stamp = time.time() - age
        os.utime(path, (stamp, stamp))


def run(source, target, names, move=False, ui=None, cancel=None, src_fs=None, dst_fs=None):
    ui = ui or Ui()
    src_fs = src_fs or LocalFS()
    dst_fs = dst_fs or LocalFS()  # another instance: copied, not renamed
    result = asyncio.run(transfer(src_fs, str(source), names, dst_fs, str(target), move, ui, cancel))
    return result, ui


def test_copies_files_and_folders(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    write(src / "a.txt", "привіт")
    write(src / "dir" / "b.txt", "bb")
    dst.mkdir()
    result, ui = run(src, dst, ["a.txt", "dir"])
    assert result.ok and result.copied == 2 and not result.skipped
    assert (dst / "a.txt").read_text(encoding="utf-8") == "привіт"
    assert (dst / "dir" / "b.txt").read_bytes() == b"bb"
    assert ui.started == (len("привіт".encode()) + 2, 2)
    assert ui.progress[-1] == ui.started[0]
    assert (src / "a.txt").exists()


def test_conflicts_ask_and_skip(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    write(src / "a.txt", "new")
    write(src / "b.txt", "new")
    write(dst / "a.txt", "old")
    write(dst / "b.txt", "old")
    result, ui = run(src, dst, ["a.txt", "b.txt"], ui=Ui("no", "yes"))
    assert [asked[1:] for asked in ui.asked] == [(1, 2), (2, 2)]
    assert result.skipped == 1 and result.copied == 1
    contents = sorted((dst / name).read_text() for name in ("a.txt", "b.txt"))
    assert contents == ["new", "old"]


def test_overwrite_all_older_ones(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    write(src / "older-there.txt", "new")
    write(dst / "older-there.txt", "old", age=3600)
    write(src / "newer-there.txt", "new", age=3600)
    write(dst / "newer-there.txt", "kept")
    result, ui = run(src, dst, ["newer-there.txt", "older-there.txt"], ui=Ui("newer"))
    assert len(ui.asked) == 1  # the answer covers the rest
    assert (dst / "older-there.txt").read_text() == "new"
    assert (dst / "newer-there.txt").read_text() == "kept"
    assert result.skipped == 1


def test_skip_everything_is_nothing(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    write(src / "a.txt", "new")
    write(dst / "a.txt", "old")
    result, _ui = run(src, dst, ["a.txt"], ui=Ui("none"))
    assert result.nothing and not result.ok
    assert (dst / "a.txt").read_text() == "old"


def test_cancel_in_the_question(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    write(src / "a.txt", "new")
    write(dst / "a.txt", "old")
    result, _ui = run(src, dst, ["a.txt"], ui=Ui("cancel"))
    assert result.cancelled
    assert (dst / "a.txt").read_text() == "old"


def test_move_between_file_systems_deletes_the_originals(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    write(src / "dir" / "b.txt", "bb")
    dst.mkdir()
    result, ui = run(src, dst, ["dir"], move=True)
    assert result.ok
    assert (dst / "dir" / "b.txt").read_bytes() == b"bb"
    assert not (src / "dir").exists()
    assert ui.phases  # "Deleting the originals…"


def test_move_on_one_file_system_renames(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    write(src / "a.txt", "a")
    dst.mkdir()
    fs = LocalFS()
    result, _ui = run(src, dst, ["a.txt"], move=True, src_fs=fs, dst_fs=fs)
    assert result.ok and result.copied == 1
    assert (dst / "a.txt").read_text() == "a" and not (src / "a.txt").exists()


def test_check_destination_refuses_copies_onto_themselves(tmp_path):
    fs = LocalFS()
    (tmp_path / "dir").mkdir()
    with pytest.raises(FsError):
        check_destination(fs, str(tmp_path), ["dir"], fs, str(tmp_path))
    with pytest.raises(FsError):
        check_destination(fs, str(tmp_path), ["dir"], fs, str(tmp_path / "dir" / "inner"))
    check_destination(fs, str(tmp_path), ["dir"], LocalFS(), str(tmp_path))  # another panel: fine
