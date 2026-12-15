"""zir/gui/backend.py: the window's Python side, called the way the page calls it (needs PySide6)."""

import asyncio
import json
import time

import pytest

from zir.gui import available

pytestmark = pytest.mark.skipif(not available(), reason="the desktop window (PySide6) is not installed")


@pytest.fixture
def backend():
    from zir.collector import build_collectors, demo_specs
    from zir.config import Settings
    from zir.gui.backend import Backend, GuiContext
    from zir.store import Session

    specs = demo_specs(2)
    context = GuiContext(specs, build_collectors(specs, 8.0, 5, demo=True), Settings(), Session(),
                         [s.name for s in specs], None, demo=True, demo_hosts=2, persist_session=False)
    instance = Backend(context)
    instance.sent = []
    instance.send = lambda message: instance.sent.append(json.loads(json.dumps(message, default=str)))
    instance.start()
    yield instance
    instance.shutdown()


def call(backend, method, **params):
    """One RPC call as the page makes it; the result or RuntimeError with the shown message."""
    asyncio.run_coroutine_threadsafe(backend._dispatch(1, method, params), backend.loop).result(timeout=20)
    reply = [m for m in backend.sent if m.get("type") == "reply"][-1]
    backend.sent.remove(reply)
    if "error" in reply:
        raise RuntimeError(reply["error"])
    return reply["result"]


def wait_for(backend, test, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        found = [m for m in backend.sent if test(m)]
        if found:
            return found[-1]
        time.sleep(0.05)
    raise AssertionError("no such message")


def test_init_and_fleet_frames(backend):
    init = call(backend, "init")
    assert [key for key, _title in init["sections"]][:2] == ["overview", "web"]
    assert init["demo"] and not init["welcome"]
    assert set(init["open"]) == {h["name"] for h in init["hosts"]}
    call(backend, "activate", tab="fleet")
    frame = wait_for(backend, lambda m: m["type"] == "fleet" and m["rows"])
    row = next(iter(frame["rows"].values()))
    assert len(row["cells"]) == len(init["columns"]["fleet"])
    assert wait_for(backend, lambda m: m["type"] == "tabs")["tabs"]


def test_host_frame_follows_the_section(backend):
    call(backend, "init")
    name = call(backend, "hosts")[0]["name"]
    call(backend, "activate", tab=name, section="procs")
    frame = wait_for(backend, lambda m: m["type"] == "host" and m["name"] == name and "content" in m and m["content"],
                     timeout=15)
    assert frame["section"] == "procs"
    assert frame["content"]["procs-table"]["k"] == "table"


def test_unknown_things_are_messages_not_crashes(backend):
    with pytest.raises(RuntimeError, match="nope"):
        call(backend, "activate", tab="nope")
    with pytest.raises(RuntimeError, match="unknown method"):
        call(backend, "no_such_method")


def test_files_copy_asks_before_overwriting(backend, tmp_path):
    left, right = tmp_path / "left", tmp_path / "right"
    left.mkdir()
    right.mkdir()
    (left / "a.txt").write_bytes(b"new")
    (right / "a.txt").write_bytes(b"old")
    call(backend, "init")
    name = call(backend, "hosts")[0]["name"]
    opened = call(backend, "fs_open", host=name)
    sid = opened["sid"]
    listing = call(backend, "fs_list", sid=sid, side="left", path=str(left))
    assert [e["name"] for e in listing["entries"]] == ["a.txt"]

    def answer_when_asked():
        question = wait_for(backend, lambda m: m["type"] == "ask_overwrite")
        assert question["name"] == "a.txt" and question["total"] == 1
        asyncio.run_coroutine_threadsafe(backend._dispatch(None, "answer", {"qid": question["qid"], "answer": "yes"}),
                                         backend.loop)

    import threading

    helper = threading.Thread(target=answer_when_asked)
    helper.start()
    result = call(backend, "fs_transfer", sid=sid, side="left", folder=str(left), names=["a.txt"],
                  destination=str(right), move=False)
    helper.join(10)
    assert result["ok"], result
    assert (right / "a.txt").read_bytes() == b"new"
    stages = [m["stage"] for m in backend.sent if m["type"] == "xfer"]
    assert stages[0] == "begin" and stages[-1] == "end" and "start" in stages


def test_cards_and_snippets(backend, tmp_path, monkeypatch):
    from zir import credentials

    keys = tmp_path / "ssh"  # the cards are encrypted with an SSH key; CI machines have none
    keys.mkdir()
    (keys / "id_ed25519").write_bytes(b"-----BEGIN OPENSSH PRIVATE KEY-----\nfake-key\n")
    monkeypatch.setattr(credentials, "ssh_dir", lambda: keys)
    saved = call(backend, "save_card", name="root on web", login="root", password="secret")
    cards = call(backend, "cards")["cards"]
    assert [c["name"] for c in cards] == ["root on web"]
    assert "password" not in cards[0]  # the list never carries passwords
    assert call(backend, "card", card_id=saved["id"])["password"] == "secret"
    call(backend, "delete_card", card_id=saved["id"])
    assert call(backend, "cards")["cards"] == []

    mine = call(backend, "save_snippet", title="", command="systemctl restart nginx", scope="global")
    assert mine["global"][0]["title"] == "systemctl restart nginx"
    with pytest.raises(RuntimeError):
        call(backend, "save_snippet", title="x", command="  ", scope="global")


def test_cards_locked_by_another_key_can_start_over(backend, tmp_path, monkeypatch):
    from zir import credentials

    keys = tmp_path / "ssh"
    keys.mkdir()
    (keys / "id_ed25519").write_bytes(b"-----BEGIN OPENSSH PRIVATE KEY-----\nold-key\n")
    monkeypatch.setattr(credentials, "ssh_dir", lambda: keys)
    path = tmp_path / "credentials.enc"
    credentials.save([credentials.Credential("old", "root", "x")], path)
    (keys / "id_ed25519").write_bytes(b"-----BEGIN OPENSSH PRIVATE KEY-----\nnew-key\n")
    backend.vault = credentials.Vault(path)

    view = call(backend, "cards")
    assert view["locked"] and "another SSH key" in view["error"] and view["cards"] == []
    for _ in range(2):  # a failed save leaves no ghost card behind
        with pytest.raises(RuntimeError, match="another SSH key"):
            call(backend, "save_card", name="r_site", login="root", password="secret")
    assert call(backend, "cards")["cards"] == []

    assert "credentials.enc.bak" in call(backend, "reset_cards")
    assert not call(backend, "cards")["locked"]
    saved = call(backend, "save_card", name="r_site", login="root", password="secret")
    call(backend, "delete_card", card_id=saved["id"])
    assert call(backend, "cards")["cards"] == []

    (keys / "id_ed25519").unlink()  # any failed save, not only a locked file, leaves the list as it was
    with pytest.raises(RuntimeError, match="No private SSH key"):
        call(backend, "save_card", name="r_site", login="root", password="secret")
    assert call(backend, "cards")["cards"] == []


def test_first_start_shows_welcome_then_demo():
    from zir.config import Settings
    from zir.gui.backend import Backend, GuiContext
    from zir.store import Session

    empty = Backend(GuiContext([], {}, Settings(), Session(), [], None, demo_hosts=2))
    empty.sent = []
    empty.send = lambda message: empty.sent.append(json.loads(json.dumps(message, default=str)))
    empty.start()
    try:
        assert call(empty, "init")["welcome"]
        with pytest.raises(RuntimeError):
            call(empty, "add_hosts", names=[])
        result = call(empty, "start_demo")
        assert len(result["hosts"]) >= 2 and result["active"] == "fleet"
        assert not call(empty, "init")["welcome"]
    finally:
        empty.shutdown()
