"""The desktop window's Python side: everything the page asks for, over QWebChannel.

The page calls `backend.call(json)` with {id, method, params}; the answer and every
other message (new data, terminal output, copy progress, questions) come back as
JSON through the `event` signal. The work runs in an asyncio loop in its own
thread, like in the TUI: polling, terminals, file operations.
"""

from __future__ import annotations

import asyncio
import codecs
import inspect
import itertools
import json
import os
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, Qt, Signal, Slot

from .. import __version__, snippets, views
from ..collector import ProbeError, build_collectors, demo_specs, local_shell_command
from ..config import ConfigError, HostSpec, Settings
from ..controller import Fleet
from ..credentials import Credential, Vault, VaultError
from ..dbaccess import DbAccessError
from ..filesystems import EDIT_LIMIT, VIEW_LIMIT, FileSystem, FsError, LocalFS, ShellFS, check_name
from ..formatting import human_bytes
from ..hosts_file import spec_from_form, suggest_name
from ..i18n import LANGUAGES, _, _n, get_language, set_language
from ..keysetup import KeySetupError
from ..locale_uk import UK, UK_PLURAL
from ..paths import no_window
from ..prefs import load_prefs, prefs_path, save_prefs
from ..ptysession import BACKEND as PTY_BACKEND
from ..ptysession import PtySession
from ..snippets import GLOBAL, UserSnippets
from ..store import BAD_LEVELS, Session
from ..transfer import check_destination, transfer
from . import KEYS, serialize
from .serialize import spans

FRAME_SECONDS = 0.2
TERM_FLUSH = 0.008  # seconds: terminal output is sent in batches
SAVE_DELAY = 1.0



class RpcError(Exception):
    """Shown to the user as it is."""


@dataclass
class GuiContext:
    specs: list[HostSpec]
    collectors: dict
    settings: Settings = field(default_factory=Settings)
    session: Session = field(default_factory=Session)
    open_hosts: list[str] | None = None
    config_path: Path | None = None
    demo: bool = False
    demo_hosts: int = 6
    persist_session: bool = True


def _login_path(shell: str) -> str | None:
    """PATH of the user's login shell: apps started from the Dock get only /usr/bin:/bin."""
    if sys.platform == "win32":
        return None
    try:
        result = subprocess.run([shell, "-l", "-c", 'printf %s "$PATH"'], capture_output=True, text=True,
                                timeout=3, stdin=subprocess.DEVNULL, **no_window())
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None


def terminal_env() -> dict[str, str]:
    env = dict(os.environ)
    env["TERM"] = "xterm-256color"
    env["COLORTERM"] = "truecolor"
    env["TERM_PROGRAM"] = "zir"
    if sys.platform != "win32":
        if not env.get("LANG"):
            env["LANG"] = "en_US.UTF-8"
        shell = env.get("SHELL") or ("/bin/zsh" if sys.platform == "darwin" else "/bin/sh")
        env["SHELL"] = shell
        path = _login_path(shell)
        if path:
            env["PATH"] = path
    return env


class Terminal:
    def __init__(self, backend: "Backend", term_id: int, host: str | None) -> None:
        self.backend = backend
        self.id = term_id
        self.host = host
        self.session: PtySession | None = None
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.buffer: list[str] = []
        self.flush_handle = None

    def output(self, data: bytes) -> None:
        text = self.decoder.decode(data)
        if not text:
            return
        self.buffer.append(text)
        if self.flush_handle is None:
            self.flush_handle = self.backend.loop.call_later(TERM_FLUSH, self.flush)

    def flush(self) -> None:
        self.flush_handle = None
        if self.buffer:
            data, self.buffer = "".join(self.buffer), []
            self.backend.send({"type": "term", "id": self.id, "data": data})

    def ended(self, code: int | None) -> None:
        self.output(b"")
        self.flush()
        self.session = None
        self.backend.send({"type": "term_exit", "id": self.id, "code": code})


class FilesSession:
    def __init__(self, host: str, local: FileSystem, remote: FileSystem | None, error: str) -> None:
        self.host = host
        self.sides: dict[str, FileSystem | None] = {"left": local, "right": remote}
        self.error = error

    def fs(self, side: str) -> FileSystem:
        fs = self.sides.get(side)
        if fs is None:
            raise RpcError(self.error or _("The other panel is not ready"))
        return fs


class Backend(QObject):
    event = Signal(str)
    _post = Signal(str)

    def __init__(self, context: GuiContext, qt_actions: dict[str, Callable] | None = None) -> None:
        super().__init__()
        self.context = context
        self.qt_actions = qt_actions or {}
        self._post.connect(self._relay, Qt.ConnectionType.QueuedConnection)
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run_loop, name="zir-gui", daemon=True)
        self.fleet = Fleet(context.specs, context.collectors, context.settings, config_path=context.config_path,
                           on_bad=self._host_went_bad)
        self.session = context.session
        names = self.fleet.names()
        wanted = context.open_hosts if context.open_hosts is not None else names
        self.open_hosts = [name for name in wanted if name in names]
        active = self.session.active
        self.active = active if active in self.open_hosts else ("fleet" if names else "fleet")
        self.ready = False
        self.vault = Vault()
        self.user_snippets = UserSnippets()
        self.terminals: dict[int, Terminal] = {}
        self.files: dict[int, FilesSession] = {}
        self.questions: dict[int, asyncio.Future] = {}
        self.cancels: dict[int, threading.Event] = {}
        self._ids = itertools.count(1)
        self._tab_keys: dict[str, tuple] = {}
        self._fleet_keys: dict[str, tuple] = {}
        self._host_key: tuple | None = None
        self._fleet_order: list[str] | None = None
        self._summary_at = 0.0
        self._save_handle = None
        self._asked: set[str] = set()
        self._frame_task = None

    # ------------------------------------------------------------------
    # Plumbing
    # ------------------------------------------------------------------

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def start(self) -> None:
        self.thread.start()
        asyncio.run_coroutine_threadsafe(self._start(), self.loop).result(timeout=10)

    async def _start(self) -> None:
        self.fleet.start(lambda job, name: self.loop.create_task(job, name=name))
        self.fleet.set_visible(self.active if self.active in self.open_hosts else None)
        self._frame_task = self.loop.create_task(self._frames())

    def shutdown(self) -> None:
        """Stop everything (the window is closing)."""
        async def stop() -> None:
            self._save_session(now=True)
            self.fleet.stop()
            for terminal in list(self.terminals.values()):
                if terminal.session is not None:
                    terminal.session.stop()
            for cancel in self.cancels.values():
                cancel.set()
            if self._frame_task is not None:
                self._frame_task.cancel()

        if self.loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(stop(), self.loop).result(timeout=5)
            except Exception:  # noqa: BLE001 - closing anyway
                pass
            self.loop.call_soon_threadsafe(self.loop.stop)

    def send(self, message: dict) -> None:
        """Any thread: a message to the page."""
        self._post.emit(json.dumps(message, ensure_ascii=False, default=str))

    @Slot(str)
    def _relay(self, text: str) -> None:
        self.event.emit(text)

    @Slot(str)
    def call(self, text: str) -> None:
        try:
            message = json.loads(text)
            call_id, method, params = message.get("id"), message["method"], message.get("params") or {}
        except (ValueError, KeyError, AttributeError):
            return
        action = self.qt_actions.get(method)
        if action is not None:  # clipboard, quit: Qt objects live on this thread
            try:
                self.send({"type": "reply", "id": call_id, "result": action(**params)})
            except Exception as exc:  # noqa: BLE001
                self.send({"type": "reply", "id": call_id, "error": str(exc)})
            return
        asyncio.run_coroutine_threadsafe(self._dispatch(call_id, method, params), self.loop)

    async def _dispatch(self, call_id, method: str, params: dict) -> None:
        handler = getattr(self, f"rpc_{method}", None)
        try:
            if handler is None:
                raise RpcError(f"unknown method {method}")
            result = handler(**params)
            if inspect.isawaitable(result):
                result = await result
            reply = {"type": "reply", "id": call_id, "result": result}
        except (RpcError, ConfigError, FsError, VaultError, KeySetupError, DbAccessError, ProbeError, OSError) as exc:
            reply = {"type": "reply", "id": call_id, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001 - a bug: show it instead of hanging the page
            traceback.print_exc()
            reply = {"type": "reply", "id": call_id, "error": f"{type(exc).__name__}: {exc}"}
        if call_id is not None:
            self.send(reply)

    def notify(self, text: str, level: str = "info", title: str = "", timeout: float = 4) -> None:
        self.send({"type": "notify", "text": text, "level": level, "title": title, "timeout": timeout})

    # ------------------------------------------------------------------
    # Frames: what changed since the last one
    # ------------------------------------------------------------------

    async def _frames(self) -> None:
        while True:
            await asyncio.sleep(FRAME_SECONDS)
            if self.ready:
                try:
                    self._frame()
                except Exception:  # noqa: BLE001 - keep the window alive
                    traceback.print_exc()

    def _reset_frames(self) -> None:
        self._tab_keys.clear()
        self._fleet_keys.clear()
        self._host_key = None
        self._fleet_order = None

    def _frame(self) -> None:
        now = time.time()
        store = self.fleet.store
        tabs = []
        changed = False
        for name in self.open_hosts:
            if name not in store:
                continue
            state = store[name]
            interval = self.fleet.interval_of(name)
            key = (state.version, state.paused, state.disabled, state.title, state.is_stale(now, interval))
            if self._tab_keys.get(name) != key:
                self._tab_keys[name] = key
                changed = True
            tabs.append(self._tab(name, now))
        if changed or len(self._tab_keys) != len(tabs):
            self._tab_keys = {k: v for k, v in self._tab_keys.items() if k in self.open_hosts}
            self.send({"type": "tabs", "tabs": tabs, "fleet": len(store)})

        if self.active == "fleet":
            self._fleet_frame(now)
        elif self.active in self.open_hosts and self.active in store:
            self._host_frame(self.active)

    def _tab(self, name: str, now: float) -> dict:
        state = self.fleet.store[name]
        return {"name": name, "label": state.label, "level": state.level, "paused": state.paused,
                "disabled": state.disabled,
                "badge": spans(views.badge(state, now, self.fleet.interval_of(name)))}

    def _fleet_frame(self, now: float) -> None:
        store = self.fleet.store
        order = self.fleet.names()
        rows = {}
        for state in store:
            name = state.spec.name
            interval = self.fleet.interval_of(name)
            key = (state.version, state.paused, state.disabled, state.title, state.is_stale(now, interval))
            if self._fleet_keys.get(name) == key and self._fleet_order == order:
                continue
            self._fleet_keys[name] = key
            rows[name] = {"cells": [spans(cell) for cell in views.fleet_cells(state, now, interval)],
                          "level": state.level, "paused": state.paused, "disabled": state.disabled}
        if rows or self._fleet_order != order or now - self._summary_at >= 1:
            self._summary_at = now
            self.send({"type": "fleet", "order": order, "rows": rows, "full": self._fleet_order != order,
                       "summary": views.fleet_summary(store)})
            self._fleet_order = order

    def _host_frame(self, name: str) -> None:
        state = self.fleet.store[name]
        section = self.session.sections.get(name, "overview")
        key = (name, section, state.version, state.paused, state.disabled, state.title, get_language())
        if key == self._host_key:
            return
        self._host_key = key
        message = views.host_message(
            state,
            add_key_hint=_("Use “Add SSH key” to enter the server password once: Zir SSH adds your SSH key "
                           "and logs in without a password from then on."),
            enable_hint=_("Use “Enable” to watch it again."),
        )
        payload: dict[str, Any] = {"type": "host", "name": name, "section": section, "label": state.label,
                                   "target": state.spec.target, "paused": state.paused, "disabled": state.disabled,
                                   "level": state.level,
                                   "denied": "permission denied" in ((state.reading.error or "") if state.reading
                                                                     else "").lower()}
        if message is not None:
            payload["message"] = spans(message)
        else:
            content = views.section(section, state)
            payload["content"] = serialize.section(content, state) if content is not None else None
        self.send(payload)

    def _host_went_bad(self, name: str) -> None:
        if name not in self.fleet.store:
            return
        state = self.fleet.store[name]
        reading = state.reading
        if reading and "permission denied" in (reading.error or "").lower():
            if name not in self._asked:
                self._asked.add(name)
                self.send({"type": "ask_key", "name": name, "label": state.label, "target": state.spec.target,
                           "hint": self.fleet.key_hint(name), "error": ""})
            return
        detail = reading.error if reading and reading.error else _("critical findings")
        self.send({"type": "bad", "name": name, "label": state.label, "text": detail,
                   "title": _("Host needs attention"), "active": name == self.active})

    # ------------------------------------------------------------------
    # Session
    # ------------------------------------------------------------------

    def _save_session(self, now: bool = False) -> None:
        self.session.open = list(self.open_hosts)
        self.session.active = self.active if self.active in self.open_hosts else None
        if not self.context.persist_session:
            return
        if now:
            if self._save_handle is not None:
                self._save_handle.cancel()
                self._save_handle = None
            self.session.save()
        elif self._save_handle is None:
            def write() -> None:
                self._save_handle = None
                self.session.save()

            self._save_handle = self.loop.call_later(SAVE_DELAY, write)

    # ------------------------------------------------------------------
    # RPC: start, tabs, polling
    # ------------------------------------------------------------------

    def _hosts(self) -> list[dict]:
        return [{"name": s.spec.name, "label": s.label, "title": s.title or "", "target": s.spec.target,
                 "tags": list(s.spec.tags), "enabled": s.spec.enabled} for s in self.fleet.store]

    def rpc_init(self) -> dict:
        self.ready = True
        self._reset_frames()
        prefs = load_prefs()
        return {
            "version": __version__,
            "lang": get_language(),
            "langs": LANGUAGES,
            "uk": UK,
            "uk_plural": UK_PLURAL,
            "platform": sys.platform,
            "columns": serialize.columns(),
            "sections": [[key, _(title)] for key, title in views.SECTIONS],
            "tool_sections": sorted(views.TOOL_SECTIONS),
            "keys": [[key, _(what)] for key, what in KEYS],
            "hosts": self._hosts(),
            "open": self.open_hosts,
            "active": self.active,
            "host_sections": dict(self.session.sections),
            "theme": prefs.get("gui_theme", "system"),
            "demo": self.context.demo,
            "welcome": not self.fleet.specs and not self.context.demo,
            "terminal": PTY_BACKEND is not None,
            "home": str(Path.home()),
            "terminal_font_size": prefs.get("terminal_font_size", 13),
        }

    def rpc_hosts(self) -> list[dict]:
        return self._hosts()

    def rpc_activate(self, tab: str, section: str | None = None) -> dict:
        """Show a tab: "local", "fleet" or a host (opened if needed)."""
        if tab not in ("local", "fleet"):
            if tab not in self.fleet.store:
                raise RpcError(_("Unknown host {name}", name=tab))
            if tab not in self.open_hosts:
                self.open_hosts.append(tab)
            if section:
                self.session.sections[tab] = section
        self.active = tab
        self.fleet.set_visible(tab if tab in self.open_hosts else None)
        self._reset_frames()
        self._save_session()
        return {"open": self.open_hosts, "active": self.active,
                "section": self.session.sections.get(tab, "overview")}

    def rpc_close(self, name: str) -> dict:
        if name in self.open_hosts:
            index = self.open_hosts.index(name)
            self.open_hosts.remove(name)
            if self.active == name:
                self.active = self.open_hosts[min(index, len(self.open_hosts) - 1)] if self.open_hosts else "fleet"
        for term_id, terminal in list(self.terminals.items()):
            if terminal.host == name:
                self.rpc_term_close(term_id)
        self.fleet.set_visible(self.active if self.active in self.open_hosts else None)
        self._reset_frames()
        self._save_session()
        return {"open": self.open_hosts, "active": self.active}

    def rpc_reorder(self, names: list[str]) -> list[str]:
        if sorted(names) == sorted(self.open_hosts):
            self.open_hosts = list(names)
            self._save_session()
        return self.open_hosts

    def rpc_section(self, name: str, section: str) -> None:
        if section in dict(views.SECTIONS):
            self.session.sections[name] = section
            self._host_key = None
            self._save_session()

    def rpc_refresh(self) -> None:
        self.fleet.refresh_all()
        self._reset_frames()

    def rpc_pause(self, name: str | None = None) -> bool:
        paused = self.fleet.toggle_paused(name) if name else self.fleet.pause_all()
        return paused

    def rpc_disable(self, name: str) -> bool:
        return self.fleet.toggle_disabled(name).disabled

    def rpc_quit_info(self) -> dict:
        return {"bad": [s.label for s in self.fleet.store if s.level in BAD_LEVELS],
                "terminals": sum(1 for t in self.terminals.values() if t.session is not None),
                "copying": len(self.cancels)}

    # ------------------------------------------------------------------
    # RPC: servers
    # ------------------------------------------------------------------

    def _taken(self) -> set[str]:
        return set(self.fleet.names())

    def rpc_aliases(self) -> list[dict]:
        from ..sshconfig import ssh_aliases

        taken = self._taken()
        return [{"name": a.name, "detail": a.detail} for a in ssh_aliases() if a.name not in taken]

    def rpc_suggest_name(self, address: str) -> str:
        target = address.strip().split(":")[0]
        return suggest_name(target, self._taken()) if target else ""

    def _form(self, form: dict) -> HostSpec:
        return spec_from_form(form.get("address", ""), str(form.get("port", "") or ""), form.get("name", ""),
                              form.get("title", ""), form.get("identity", ""), self._taken())

    async def rpc_check_host(self, form: dict) -> dict:
        spec = self._form(form)
        ok, message = await self.fleet.check_connection(spec)
        if ok:
            return {"level": "ok", "text": _("Connected: {info}", info=message)}
        if "permission denied" in message.lower():
            return {"level": "warn", "text": _("The server answers but does not accept your key yet. Add it: "
                                               "Zir SSH will ask for the password once.")}
        return {"level": "error", "text": message}

    def rpc_add_host(self, form: dict) -> dict:
        spec = self._form(form)
        self._add(spec, save=True)
        label = self.fleet.store[spec.name].label
        self.notify(_("{name} added to {path}", name=label, path=self.fleet.hosts_path))
        return {"name": spec.name, "hosts": self._hosts()}

    def _add(self, spec: HostSpec, save: bool) -> None:
        self.fleet.add_server(spec, save)
        if spec.name not in self.open_hosts:
            self.open_hosts.append(spec.name)
        self.active = spec.name
        self.fleet.set_visible(spec.name)
        self._reset_frames()
        self._save_session()

    def rpc_add_hosts(self, names: list[str]) -> dict:
        """First start: SSH aliases or addresses picked on the welcome screen, saved to hosts.toml."""
        from ..config import hosts_from_args

        added = []
        for spec in hosts_from_args(names):
            if spec.name in self._taken():
                continue
            self._add(spec, save=True)
            added.append(spec.name)
        if not added:
            raise RpcError(_("Select at least one host (Space toggles) or type an address."))
        self.active = added[0]
        return {"hosts": self._hosts(), "open": self.open_hosts, "active": self.active}

    def rpc_start_demo(self) -> dict:
        """First start: watch the generated demo hosts instead (nothing is saved)."""
        specs = demo_specs(self.context.demo_hosts)
        collectors = build_collectors(specs, self.fleet.settings.timeout, self.fleet.settings.connect_timeout, True)
        for spec in specs:
            self.fleet.collectors[spec.name] = collectors[spec.name]
            self.fleet.specs.append(spec)
            self.fleet.store.add(spec)
            self.fleet.start_polling(spec)
        self.context.demo = True
        self.context.persist_session = False
        self.open_hosts = [spec.name for spec in specs]
        self.active = "fleet"
        self.fleet.set_visible(None)
        self._reset_frames()
        return {"hosts": self._hosts(), "open": self.open_hosts, "active": self.active}

    def rpc_host_info(self, name: str) -> dict:
        state = self.fleet.store[name]
        return {"name": name, "label": state.label, "target": state.spec.target, "in_config": self.fleet.in_config,
                "hint": self.fleet.key_hint(name), "paused": state.paused, "disabled": state.disabled}

    def rpc_remove_host(self, name: str) -> dict:
        label = self.fleet.store[name].label
        removed = self.fleet.remove_from_config(name)
        self.rpc_close(name)
        self.fleet.forget(name)
        self.session.sections.pop(name, None)
        self._reset_frames()
        self._save_session()
        self.notify(_("{name} removed", name=label) + ("" if removed else " · " + _("it was not in hosts.toml")))
        return {"hosts": self._hosts(), "open": self.open_hosts, "active": self.active}

    async def rpc_install_key(self, name: str, password: str) -> str:
        self._asked.add(name)
        message = await self.fleet.install_key(name, password)
        return message

    async def rpc_db_access(self, name: str, user: str, password: str) -> str:
        return await self.fleet.setup_db_access(name, user, password)

    # ------------------------------------------------------------------
    # RPC: settings
    # ------------------------------------------------------------------

    def rpc_settings(self) -> dict:
        prefs = load_prefs()
        saved = prefs.get("titles", {})
        saved = saved if isinstance(saved, dict) else {}
        settings = self.fleet.settings
        return {
            "language": get_language(),
            "langs": LANGUAGES,
            "theme": prefs.get("gui_theme", "system"),
            "hosts": [{"name": s.name, "target": s.target, "title": saved.get(s.name) or s.title or ""}
                      for s in self.fleet.specs],
            "config": str(self.fleet.hosts_path),
            "polling": _("interval {interval} s, timeout {timeout} s, up to {parallel} SSH sessions at once",
                         interval=f"{settings.interval:g}", timeout=f"{settings.timeout:g}",
                         parallel=settings.max_parallel),
            "prefs": str(prefs_path()),
        }

    def rpc_set_pref(self, key: str, value) -> None:
        """Small choices the page remembers (only these keys)."""
        if key == "terminal_font_size" and isinstance(value, int) and 9 <= value <= 28:
            save_prefs({key: value}, strict=True)
        else:
            raise RpcError(f"unknown preference {key}")

    def rpc_save_settings(self, language: str, theme: str, titles: dict) -> dict:
        prefs = load_prefs()
        saved = prefs.get("titles", {})
        saved = saved if isinstance(saved, dict) else {}
        config_titles = {s.name: s.title for s in self.fleet.specs}
        known = set(config_titles)
        mine = {name: value.strip() for name, value in titles.items()
                if name in known and value.strip() and value.strip() != config_titles.get(name)}
        merged = {k: v for k, v in saved.items() if k not in known} | mine
        save_prefs({"language": language, "titles": merged, "gui_theme": theme}, strict=True)
        self.fleet.apply_titles()
        reload = language != get_language()
        if reload:
            set_language(language)
        self._reset_frames()
        return {"reload": reload, "hosts": self._hosts()}

    # ------------------------------------------------------------------
    # RPC: identity cards
    # ------------------------------------------------------------------

    def _vault(self) -> Vault:
        self.vault.ensure_loaded()
        return self.vault

    def rpc_cards(self) -> dict:
        vault = self._vault()
        return {"cards": [{"id": c.id, "name": c.name, "login": c.login} for c in vault.cards],
                "error": vault.error, "locked": not vault.writable}

    def _writable_vault(self) -> Vault:
        vault = self._vault()
        if not vault.writable:  # check before touching the list: a failed save must leave no ghost card
            raise RpcError(vault.error)
        return vault

    @staticmethod
    def _save_cards(vault: Vault, cards: list[Credential]) -> None:
        """Save the new list; if saving fails, the cards on screen stay as they were."""
        before, vault.cards = vault.cards, cards
        try:
            vault.save()
        except VaultError:
            vault.cards = before
            raise

    def rpc_card(self, card_id: str) -> dict:
        for card in self._vault().cards:
            if card.id == card_id:
                return {"id": card.id, "name": card.name, "login": card.login, "password": card.password}
        raise RpcError(_("The card is gone"))

    def rpc_save_card(self, name: str, login: str, password: str, card_id: str | None = None) -> dict:
        vault = self._writable_vault()
        name, login = name.strip(), login.strip()
        if not name:
            raise RpcError(_("Type a name for the card."))
        if not password:
            raise RpcError(_("Type the password."))
        old = next((c for c in vault.cards if c.id == card_id), None) if card_id else None
        card = Credential(name, login, password, old.id) if old else Credential(name, login, password)
        self._save_cards(vault, [card if c is old else c for c in vault.cards] + ([] if old else [card]))
        return {"id": card.id, "text": _("Saved “{name}”.", name=name)}

    def rpc_delete_card(self, card_id: str) -> str:
        vault = self._writable_vault()
        card = next((c for c in vault.cards if c.id == card_id), None)
        if card is None:
            raise RpcError(_("The card is gone"))
        self._save_cards(vault, [c for c in vault.cards if c is not card])
        return _("Deleted “{name}”.", name=card.name)

    def rpc_reset_cards(self) -> str:
        backup = self.vault.reset()
        return _("Old cards moved to {path}. You can add new ones now.", path=backup)

    # ------------------------------------------------------------------
    # RPC: snippets
    # ------------------------------------------------------------------

    def _snippet_view(self, host: str | None) -> dict:
        from ..widgets.snippet_picker import snippet_groups

        data = snippets.load(host) if host else None
        self.user_snippets.load()
        groups = snippet_groups(host, data or {}, self.user_snippets)
        if host and not data:
            status = _("Not checked yet. Press “Check server”: Zir SSH looks at what is installed (read-only) "
                       "and prepares commands for it.")
        elif host:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(data.get("checked_at", 0)))
            status = _("Checked {when}", when=when) + " · " + _("found: ") + (snippets.found_summary(data["facts"]) or "—")
        else:
            status = ""
        return {"status": status, "checked": bool(data),
                "groups": [{"title": title, "items": [{"title": t, "command": c} for t, c in items]}
                           for title, items in groups]}

    def rpc_snippets(self, host: str | None = None) -> dict:
        return self._snippet_view(host)

    async def rpc_check_snippets(self, host: str) -> dict:
        try:
            raw = await self.fleet.detect(host)
        except Exception as exc:  # noqa: BLE001 - shown to the user
            raise RpcError(_("Check failed: {error}", error=exc)) from None
        snippets.save(host, snippets.parse_facts(raw))
        return self._snippet_view(host)

    def rpc_my_snippets(self, host: str | None = None) -> dict:
        self.user_snippets.load()
        own, for_host = self.user_snippets.lists(host)
        item = lambda s: {"id": s.id, "title": s.title, "command": s.command}  # noqa: E731
        return {"global": [item(s) for s in own], "host": [item(s) for s in for_host]}

    def rpc_save_snippet(self, title: str, command: str, scope: str, snippet_id: str | None = None,
                         host: str | None = None) -> dict:
        store = self.user_snippets
        store.load()
        scope = GLOBAL if scope == "global" or not host else host
        title, command = title.strip(), command.strip()
        if not command:
            raise RpcError(_("Type the command."))
        title = title or command[:40]
        if snippet_id and store.find(snippet_id):
            store.update(snippet_id, title, command, scope)
        else:
            store.add(scope, title, command)
        store.save()
        return self.rpc_my_snippets(host)

    def rpc_delete_snippet(self, snippet_id: str, host: str | None = None) -> dict:
        self.user_snippets.load()
        self.user_snippets.delete(snippet_id)
        self.user_snippets.save()
        return self.rpc_my_snippets(host)

    def rpc_move_snippet(self, snippet_id: str, delta: int, host: str | None = None) -> dict:
        self.user_snippets.load()
        if self.user_snippets.move(snippet_id, int(delta)):
            self.user_snippets.save()
        return self.rpc_my_snippets(host)

    # ------------------------------------------------------------------
    # RPC: terminals
    # ------------------------------------------------------------------

    def rpc_term_open(self, host: str | None, cols: int, rows: int) -> dict:
        if PTY_BACKEND is None:
            raise RpcError(_("The built-in terminal is not available on this system"))
        term_id = next(self._ids)
        terminal = Terminal(self, term_id, host)
        if host is None:
            command, cwd = local_shell_command(), str(Path.home())
        else:
            command, cwd = self.fleet.terminal_command(host), None
        self.terminals[term_id] = terminal
        try:
            terminal.session = PtySession(command, max(int(rows), 2), max(int(cols), 10), terminal_env(), cwd,
                                          terminal.output, terminal.ended)
        except Exception as exc:  # noqa: BLE001 - e.g. ssh missing: shown in the terminal
            self.terminals.pop(term_id, None)
            raise RpcError(f"[{command[0] if command else '?'}: {exc}]") from None
        return {"id": term_id}

    def rpc_term_input(self, id: int, data: str) -> None:  # noqa: A002 - the page's name
        terminal = self.terminals.get(int(id))
        if terminal is not None and terminal.session is not None:
            terminal.session.write(data)

    def rpc_term_resize(self, id: int, cols: int, rows: int) -> None:  # noqa: A002
        terminal = self.terminals.get(int(id))
        if terminal is not None and terminal.session is not None and cols > 0 and rows > 0:
            terminal.session.resize(int(rows), int(cols))

    def rpc_term_close(self, id: int) -> None:  # noqa: A002
        terminal = self.terminals.pop(int(id), None)
        if terminal is not None and terminal.session is not None:
            terminal.session.stop()
            terminal.session = None

    def rpc_term_secret(self, id: int, card_id: str) -> None:  # noqa: A002
        """Type a card's password and press Enter (the password never reaches the page)."""
        card = next((c for c in self._vault().cards if c.id == card_id), None)
        if card is None:
            raise RpcError(_("The card is gone"))
        self.rpc_term_input(id, card.password + "\r")

    # ------------------------------------------------------------------
    # RPC: files
    # ------------------------------------------------------------------

    def rpc_fs_open(self, host: str) -> dict:
        remote, error = None, ""
        try:
            remote = self.fleet.files(host)
        except Exception as exc:  # noqa: BLE001 - e.g. no ssh client: shown in the panel
            error = str(exc)
        sid = next(self._ids)
        self.files[sid] = FilesSession(host, LocalFS(), remote, error)
        return {"sid": sid, "error": error, "remote": remote is not None and remote.remote,
                "titles": {"left": _("this computer"), "right": remote.title if remote else host}}

    def rpc_fs_close(self, sid: int) -> None:
        self.files.pop(int(sid), None)

    def _session(self, sid: int) -> FilesSession:
        session = self.files.get(int(sid))
        if session is None:
            raise RpcError(_("The panel is closed"))
        return session

    async def rpc_fs_list(self, sid: int, side: str, path: str | None = None) -> dict:
        fs = self._session(sid).fs(side)
        target = fs.home() if path is None else path

        def read():
            real, entries = fs.list(target)
            user = fs.user() if isinstance(fs, ShellFS) else ""
            return real, entries, user

        real, entries, user = await asyncio.to_thread(read)
        return {
            "path": real,
            "parent": fs.parent(real) if real else None,
            "user": user,
            "run_as": getattr(fs, "run_as", None),
            "title": fs.title,
            "remote": fs.remote,
            "sep": "/" if isinstance(fs, ShellFS) else os.sep,
            "entries": [{"name": e.name, "kind": e.kind, "dir": e.is_dir, "size": e.size, "mtime": e.mtime,
                         "mode": e.mode, "owner": e.owner, "exec": e.executable,
                         "hsize": human_bytes(e.size) if not e.is_dir else ""} for e in entries],
        }

    def rpc_fs_join(self, sid: int, side: str, folder: str, name: str) -> str:
        return self._session(sid).fs(side).join(folder, name)

    async def rpc_fs_mkdir(self, sid: int, side: str, folder: str, name: str) -> str:
        fs = self._session(sid).fs(side)
        name = name.strip().strip("/")
        if not name:
            raise RpcError(_("Folder name (a/b/c creates nested folders):"))
        parts = [check_name(part) for part in name.split("/")]
        await asyncio.to_thread(fs.mkdir, fs.join(folder, "/".join(parts)))
        return parts[0]

    async def rpc_fs_rename(self, sid: int, side: str, folder: str, old: str, new: str) -> str:
        fs = self._session(sid).fs(side)
        new = check_name(new)
        await asyncio.to_thread(fs.rename, fs.join(folder, old), fs.join(folder, new))
        return new

    async def rpc_fs_delete(self, sid: int, side: str, folder: str, names: list[str]) -> str:
        fs = self._session(sid).fs(side)
        await asyncio.to_thread(fs.remove, folder, names)
        return _n("Deleted {n} item", "Deleted {n} items", len(names))

    async def rpc_fs_read(self, sid: int, side: str, folder: str, name: str, size: int, edit: bool) -> dict:
        from ..widgets.file_dialogs import hex_dump

        fs = self._session(sid).fs(side)
        path = fs.join(folder, name)
        if edit and size > EDIT_LIMIT:
            raise RpcError(_("The file is too big to edit here ({size})", size=human_bytes(size)))
        data = await asyncio.to_thread(fs.read_head, path, EDIT_LIMIT + 1 if edit else VIEW_LIMIT)
        binary = b"\x00" in data[:8192]
        title = f"{fs.title}: {path}" if fs.remote else path
        if edit:
            if binary:
                raise RpcError(_("This is a binary file: it cannot be edited as text"))
            return {"title": title, "path": path, "text": data.decode("utf-8", errors="replace"), "note": ""}
        if binary:
            text, note = hex_dump(data), _("binary file, hex view")
        else:
            text, note = data.decode("utf-8", errors="replace"), ""
        if size > len(data):
            note = " · ".join(filter(None, [note, _("first {size} shown", size=human_bytes(len(data)))]))
        return {"title": title, "path": path, "text": text, "note": note}

    async def rpc_fs_write(self, sid: int, side: str, path: str, text: str) -> None:
        fs = self._session(sid).fs(side)
        await asyncio.to_thread(fs.write_file, path, text.encode("utf-8", errors="surrogateescape"))

    async def rpc_fs_transfer(self, sid: int, side: str, folder: str, names: list[str], destination: str,
                              move: bool) -> dict:
        session = self._session(sid)
        source = session.fs(side)
        target = session.fs("right" if side == "left" else "left")
        check_destination(source, folder, names, target, destination)
        op = next(self._ids)
        cancel = threading.Event()
        self.cancels[op] = cancel
        backend = self
        started = time.monotonic()

        class Ui:
            async def ask_overwrite(self, conflict, number: int, total: int) -> str:
                qid = next(backend._ids)
                future = backend.loop.create_future()
                backend.questions[qid] = future
                src, dst = conflict.source, conflict.target
                when = lambda t: time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else "—"  # noqa: E731
                backend.send({"type": "ask_overwrite", "op": op, "qid": qid, "name": src.rel, "number": number,
                              "total": total, "target": destination,
                              "new": {"size": human_bytes(src.size), "when": when(src.mtime),
                                      "newer": src.mtime > dst.mtime},
                              "old": {"size": human_bytes(dst.size), "when": when(dst.mtime)}})
                try:
                    return await future
                finally:
                    backend.questions.pop(qid, None)

            def start(self, total_bytes: int, files: int) -> None:
                backend.send({"type": "xfer", "op": op, "stage": "start", "total": total_bytes, "files": files})

            def advance(self, done: int, name: str) -> None:
                elapsed = max(time.monotonic() - started, 0.001)
                backend.send({"type": "xfer", "op": op, "stage": "progress", "done": done, "name": name,
                              "speed": done / elapsed})

            def phase(self, text: str) -> None:
                backend.send({"type": "xfer", "op": op, "stage": "phase", "text": text})

        self.send({"type": "xfer", "op": op, "stage": "begin",
                   "title": f"{_('Move') if move else _('Copy')}: "
                            + (f"“{names[0]}”" if len(names) == 1 else _n("{n} item", "{n} items", len(names)))
                            + f" → {destination}"})
        try:
            result = await transfer(source, folder, names, target, destination, move, Ui(), cancel)
        except FsError as exc:
            raise RpcError(_("Cannot prepare the copy") + ": " + str(exc)) from None
        finally:
            self.cancels.pop(op, None)
            self.send({"type": "xfer", "op": op, "stage": "end"})
        if result.nothing:
            return {"ok": False, "level": "info", "text": _("Nothing to copy: every file was skipped")}
        if result.cancelled:
            return {"ok": False, "level": "warn", "text": _("Stopped. Files copied so far stay where they are.")}
        if result.errors:
            more = len(result.errors) - 6
            text = "\n".join(result.errors[:6]) + (
                "\n" + _n("…and {n} more", "…and {n} more", more) if more > 0 else "")
            return {"ok": False, "level": "warn", "title": _("Done with problems"), "text": text}
        message = f"{_('Moved') if move else _('Copied')}: " + _n("{n} file", "{n} files", result.copied)
        if result.skipped:
            message += " · " + _n("{n} skipped", "{n} skipped", result.skipped)
        return {"ok": True, "level": "info", "text": message}

    def rpc_answer(self, qid: int, answer: str) -> None:
        future = self.questions.get(int(qid))
        if future is not None and not future.done():
            future.set_result(answer)

    def rpc_cancel(self, op: int) -> None:
        cancel = self.cancels.get(int(op))
        if cancel is not None:
            cancel.set()
        for future in list(self.questions.values()):
            if not future.done():
                future.set_result("cancel")

    async def rpc_fs_login(self, sid: int) -> dict:
        fs = self._session(sid).sides.get("right")
        if not isinstance(fs, ShellFS):
            raise RpcError(_("Run as another user works for servers connected over SSH"))
        login = await asyncio.to_thread(fs.login)
        return {"login": login, "current": fs.run_as}

    async def rpc_fs_run_as(self, sid: int, card_id: str | None, path: str = "") -> dict:
        fs = self._session(sid).sides.get("right")
        if not isinstance(fs, ShellFS):
            raise RpcError(_("Run as another user works for servers connected over SSH"))
        previous = fs.su
        if card_id:
            card = next((c for c in self._vault().cards if c.id == card_id), None)
            if card is None:
                raise RpcError(_("The card is gone"))
            fs.switch_user(card.login.strip() or "root", card.password)
        else:
            fs.switch_user(None)
        try:
            try:
                await asyncio.to_thread(fs.list, path)
            except FsError:
                if not path:
                    raise
                path = ""  # that user cannot open this folder: its home instead
                await asyncio.to_thread(fs.list, path)
        except FsError as exc:
            fs.su = previous
            raise RpcError(_("Cannot open the files as another user") + ": " + str(exc)) from None
        return {"path": path}
