"""The watched servers without any interface: polling, pause, add / remove, SSH key, DB access.

The TUI (zir/app.py) and the desktop window (zir/gui) both drive a `Fleet`; they
only decide how to ask the user and how to show the result.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, Callable, Coroutine

from .collector import Collector, ProbeError, build_collectors, interactive_command
from .config import DEFAULT_CONFIG, ConfigError, HostSpec, Settings
from .dbaccess import setup_access
from .filesystems import FileSystem, server_files
from .hosts_file import add_host, remove_host
from .i18n import _
from .keysetup import ensure_public_key, install_key, public_key_for
from .poller import HostWorker
from .prefs import load_prefs, save_prefs
from .snippets import DETECT_SCRIPT
from .store import HostState, HostStore, set_disabled

# spawn(coroutine, name) -> something with .cancel(): Textual's run_worker or loop.create_task.
Spawn = Callable[[Coroutine[Any, Any, None], str], Any]


class Fleet:
    def __init__(
        self,
        specs: list[HostSpec],
        collectors: dict,
        settings: Settings | None = None,
        store: HostStore | None = None,
        config_path: Path | None = None,
        on_bad: Callable[[str], None] | None = None,
    ) -> None:
        self.specs = list(specs)
        self.collectors = collectors
        self.settings = settings or Settings()
        self.config_path = config_path
        # A store from a previous run (language switch) keeps data and history.
        self.store = store or HostStore(self.specs)
        self.on_bad = on_bad
        self.workers: dict[str, HostWorker] = {}
        self.jobs: dict[str, Any] = {}
        self.spawn: Spawn | None = None
        self.semaphore: asyncio.Semaphore | None = None
        self.apply_titles()
        self.apply_disabled()

    # -- names and switches ------------------------------------------------------

    @property
    def hosts_path(self) -> Path:
        return self.config_path or DEFAULT_CONFIG

    @property
    def in_config(self) -> bool:
        return self.config_path is not None or DEFAULT_CONFIG.exists()

    def names(self) -> list[str]:
        return [spec.name for spec in self.specs]

    def apply_titles(self) -> None:
        """Human names: settings (prefs.json) win over `title` in hosts.toml."""
        titles = load_prefs().get("titles", {})
        titles = titles if isinstance(titles, dict) else {}
        for spec in self.specs:
            state = self.store[spec.name]
            title = titles.get(spec.name) or spec.title
            if title != state.title:
                state.title = title
                state.version += 1

    def apply_disabled(self) -> None:
        disabled = set(load_prefs().get("disabled_hosts", []))
        for spec in self.specs:
            off = not spec.enabled or spec.name in disabled
            if off != self.store[spec.name].disabled:
                set_disabled(self.store[spec.name], off)

    def interval_of(self, name: str) -> float:
        worker = self.workers.get(name)
        base = self.store[name].spec.interval or self.settings.interval
        if worker is not None and not worker.visible:
            return base * self.settings.hidden_interval_factor
        return base

    # -- polling -----------------------------------------------------------------

    def start(self, spawn: Spawn) -> None:
        """Start polling every host (inside the running event loop)."""
        self.spawn = spawn
        self.semaphore = asyncio.Semaphore(self.settings.max_parallel)
        for spec in self.specs:
            self.start_polling(spec)

    def start_polling(self, spec: HostSpec) -> None:
        assert self.spawn is not None and self.semaphore is not None
        worker = HostWorker(spec.name, self.collectors[spec.name], self.store, self.semaphore, self.settings,
                            on_bad=self.on_bad)
        self.workers[spec.name] = worker
        self.jobs[spec.name] = self.spawn(worker.run(), f"poll:{spec.name}")

    def stop(self) -> None:
        for job in self.jobs.values():
            job.cancel()
        self.jobs.clear()

    def set_visible(self, active: str | None) -> None:
        """The host on screen is polled at its interval, the others less often."""
        for name, worker in self.workers.items():
            was_visible = worker.visible
            worker.visible = name == active
            state = self.store[name]
            if worker.visible and not was_visible and not state.paused:
                last = state.reading.at if state.reading else 0
                if time.time() - last > worker.interval:
                    worker.poke()

    def poke(self, name: str) -> None:
        worker = self.workers.get(name)
        if worker is not None:
            worker.poke()

    def refresh_all(self) -> None:
        for name, worker in self.workers.items():
            if not self.store[name].paused:
                worker.poke()

    def set_paused(self, name: str, paused: bool) -> None:
        self.store[name].paused = paused
        self.store[name].version += 1  # re-render the paused marker
        if not paused:
            self.poke(name)

    def toggle_paused(self, name: str) -> bool:
        paused = not self.store[name].paused
        self.set_paused(name, paused)
        return paused

    def pause_all(self) -> bool:
        """Pause every host, or resume them all when all are paused; True: paused now."""
        paused = not all(state.paused for state in self.store)
        for state in self.store:
            self.set_paused(state.spec.name, paused)
        return paused

    def toggle_disabled(self, name: str) -> HostState:
        """Disable / enable polling; raises ConfigError for hosts disabled in hosts.toml."""
        state = self.store[name]
        if not state.spec.enabled:
            raise ConfigError(_("{name} is disabled in hosts.toml (enabled = false)", name=name))
        off = not state.disabled
        others = {s.spec.name for s in self.store if s.disabled and s.spec.name != name}
        # saved first: when it cannot be saved, the host stays as it was instead of looking switched
        save_prefs({"disabled_hosts": sorted(others | {name} if off else others)}, strict=True)
        set_disabled(state, off)
        if not state.disabled:
            self.poke(name)
        return state

    # -- talking to a host -------------------------------------------------------------

    async def check_connection(self, spec: HostSpec) -> tuple[bool, str]:
        collector = Collector(spec, timeout=self.settings.timeout, connect_timeout=self.settings.connect_timeout)
        try:
            out = await collector.run_script("hostname; uname -sr")
        except ProbeError as exc:
            return False, str(exc)
        return True, " · ".join(line.strip() for line in out.splitlines() if line.strip())

    def key_hint(self, name: str) -> str:
        """The public key that will be installed, as the password dialog names it."""
        key = public_key_for(self.store[name].spec)
        if key is None:
            return _("a new key ~/.ssh/id_ed25519.pub")
        if key.is_relative_to(Path.home()):
            return f"~/{key.relative_to(Path.home())}"
        return str(key)

    async def install_key(self, name: str, password: str) -> str:
        """Add our key to the host with its password; the message to show. Raises KeySetupError."""
        spec = self.store[name].spec
        public_key, created = await ensure_public_key(spec)
        await install_key(spec, password, public_key, connect_timeout=self.settings.connect_timeout)
        self.poke(name)
        if created:
            return _("{name}: key added (created {key}), connecting…", name=name, key=public_key.name)
        return _("{name}: key added, connecting…", name=name)

    async def setup_db_access(self, name: str, user: str, password: str) -> str:
        """Check the DB login and save it on the host. Raises DbAccessError / ProbeError."""
        message = await setup_access(self.collectors[name], user, password)
        self.poke(name)
        return message

    def terminal_command(self, name: str) -> list[str]:
        collector = self.collectors[name]
        if hasattr(collector, "terminal_command"):
            return collector.terminal_command()
        return interactive_command(self.store[name].spec, self.settings.connect_timeout)

    def files(self, name: str) -> FileSystem:
        """The server's file system (raises FsError when there is no ssh client)."""
        return server_files(self.store[name].spec, self.collectors[name], self.settings.connect_timeout)

    async def detect(self, name: str) -> str:
        """Run the read-only "what is installed" script for Snippets."""
        return await self.collectors[name].run_script(DETECT_SCRIPT)

    # -- adding / removing -------------------------------------------------------------

    def add_server(self, spec: HostSpec, save: bool = True) -> HostState:
        """Start watching `spec` (and write it to hosts.toml). Raises ConfigError / OSError."""
        if save:
            add_host(self.hosts_path, spec)
        self.specs.append(spec)
        state = self.store.add(spec)
        state.title = spec.title
        self.collectors[spec.name] = build_collectors(
            [spec], self.settings.timeout, self.settings.connect_timeout, False)[spec.name]
        if self.spawn is not None:
            self.start_polling(spec)
        return state

    def remove_from_config(self, name: str) -> bool:
        """Remove a host from hosts.toml; False: it was not there. Raises ConfigError / OSError."""
        return remove_host(self.hosts_path, name)

    def forget(self, name: str) -> None:
        """Stop polling a host and drop everything known about it."""
        job = self.jobs.pop(name, None)
        if job is not None:
            job.cancel()
        self.workers.pop(name, None)
        self.specs = [spec for spec in self.specs if spec.name != name]
        self.store.remove(name)
        self.collectors.pop(name, None)

    def remove_server(self, name: str) -> bool:
        """remove_from_config + forget; nothing changes when the file cannot be written."""
        removed = self.remove_from_config(name)
        self.forget(name)
        return removed
