"""zir/controller.py: what the TUI and the desktop window both do with the servers."""

import asyncio

import pytest

from zir.collector import build_collectors, demo_specs
from zir.config import ConfigError, HostSpec, load_config
from zir.controller import Fleet
from zir.prefs import load_prefs


def make_fleet(tmp_path, count=2):
    specs = demo_specs(count)
    return Fleet(specs, build_collectors(specs, 8.0, 5, demo=True), config_path=tmp_path / "hosts.toml")


def test_add_and_remove_a_server_in_hosts_toml(tmp_path):
    fleet = make_fleet(tmp_path)
    spec = HostSpec(name="shop-1", target="root@203.0.113.10", title="Shop")
    state = fleet.add_server(spec)
    assert state.title == "Shop"
    assert "shop-1" in fleet.names() and "shop-1" in fleet.collectors
    hosts, _settings = load_config(tmp_path / "hosts.toml")
    assert [h.name for h in hosts] == ["shop-1"]

    assert fleet.remove_server("shop-1") is True
    assert "shop-1" not in fleet.store and "shop-1" not in fleet.collectors
    assert load_config(tmp_path / "hosts.toml")[0] == []
    assert fleet.remove_from_config("shop-1") is False  # already gone


def test_pause_all_toggles(tmp_path):
    fleet = make_fleet(tmp_path)
    assert fleet.pause_all() is True
    assert all(state.paused for state in fleet.store)
    assert fleet.pause_all() is False
    name = fleet.names()[0]
    assert fleet.toggle_paused(name) is True and fleet.store[name].paused


def test_disable_is_remembered(tmp_path):
    fleet = make_fleet(tmp_path)
    name = fleet.names()[0]
    assert fleet.toggle_disabled(name).disabled
    assert load_prefs()["disabled_hosts"] == [name]
    again = make_fleet(tmp_path)  # the next start
    assert again.store[name].disabled
    assert not fleet.toggle_disabled(name).disabled
    assert load_prefs()["disabled_hosts"] == []


def test_hosts_disabled_in_the_config_stay_off(tmp_path):
    spec = HostSpec(name="off", target="off", enabled=False)
    fleet = Fleet([spec], {}, config_path=tmp_path / "hosts.toml")
    with pytest.raises(ConfigError):
        fleet.toggle_disabled("off")


def test_polling_fills_the_store(tmp_path):
    fleet = make_fleet(tmp_path, count=1)

    async def main():
        loop = asyncio.get_running_loop()
        fleet.start(lambda job, name: loop.create_task(job, name=name))
        name = fleet.names()[0]
        for _ in range(100):
            if fleet.store[name].reading is not None:
                break
            await asyncio.sleep(0.05)
        fleet.stop()
        return fleet.store[name].reading

    assert asyncio.run(main()) is not None


def test_prefs_that_cannot_be_saved_are_reported_when_strict(tmp_path):
    from zir.config import ConfigError
    from zir.prefs import save_prefs

    blocked = tmp_path / "not-a-folder"
    blocked.write_text("x")
    path = blocked / "prefs.json"  # its folder is a file: writing must fail
    save_prefs({"a": 1}, path)  # quiet by default (window position and the like)
    with pytest.raises(ConfigError, match="prefs.json"):
        save_prefs({"a": 1}, path, strict=True)
