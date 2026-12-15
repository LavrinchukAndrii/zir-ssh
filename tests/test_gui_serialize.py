"""zir/gui/serialize.py: the shared views as JSON for the desktop window (no Qt needed)."""

import asyncio
import json

from rich.text import Text

from zir import views
from zir.collector import build_collectors, demo_specs
from zir.gui import serialize
from zir.store import HostStore


def demo_state():
    specs = demo_specs(1)
    collector = build_collectors(specs, 8.0, 5, demo=True)[specs[0].name]
    store = HostStore(specs)

    async def two_samples():
        store.update(specs[0].name, await collector.collect())
        store.update(specs[0].name, await collector.collect())

    asyncio.run(two_samples())
    return store[specs[0].name]


def test_spans_keep_meaning_not_colours():
    text = Text("ok", style="bold green")
    text.append(" 3", style="red")
    text.append(" note", style="grey50")
    assert serialize.spans(text) == [["ok", "b g"], [" 3", "b r"], [" note", "b d2"]]
    assert serialize.spans("plain") == [["plain", ""]]
    assert serialize.spans(None) == []


def test_every_section_becomes_json():
    state = demo_state()
    kinds = set()
    for name, _title in views.SECTIONS:
        content = views.section(name, state)
        if name in views.TOOL_SECTIONS:
            continue
        assert content, name
        data = serialize.section(content, state)
        json.dumps(data)
        kinds |= {value["k"] for value in data.values()}
    assert {"gauges", "services", "chart", "table", "text", "log"} <= kinds


def test_overview_gauges_and_charts():
    state = demo_state()
    data = serialize.section(views.section("overview", state), state)
    gauges = data["gauges"]["items"]
    assert [g["label"] for g in gauges][:2] and all(0 <= g["pct"] <= 100 for g in gauges)
    cpu = data["chart-cpu"]
    assert cpu["fmt"] == "pct" and cpu["data"]


def test_columns_cover_every_table():
    columns = serialize.columns()
    assert columns["fleet"][0] == "" and "HOST" in columns["fleet"]
    state = demo_state()
    for name, _title in views.SECTIONS:
        content = views.section(name, state) or {}
        for key, value in content.items():
            if isinstance(value, list) and key != "gauges":
                assert key in columns, key
                assert all(len(row) == len(columns[key]) for row in value), key
