// Zir SSH desktop window: the tab bar, the views and the keyboard.
import { html, render, useEffect, useRef, useState } from "./vendor/preact-htm.module.js";
import { applyTheme, connect, emit, isMac, on, rpc, setLanguage, store, t, useStore } from "./core.js";
import { Button, Dialogs, Icon, Menu, Spans, Toasts, Tooltip, confirmDialog, dialogOpen, showMenu, toast, toastError } from "./ui.js";
import { HostView, setSection } from "./sections.js";
import { FleetView, hostMenu } from "./fleet.js";
import { TerminalSection, activeSession, closeAllTerminals, closeScope, setTerminalFontSize, useTerminalEvents } from "./terminal.js";
import { closeFiles, redrawFiles } from "./files.js";
import { addHostDialog, addKeyDialog, cardsDialog, helpDialog, mySnippetsDialog, paletteDialog, removeHostDialog, settingsDialog, terminalMenu } from "./dialogs.js";

// ---- tabs -----------------------------------------------------------------------------------------

const tabOrder = () => ["local", "fleet", ...(store.get().open || [])];

export async function activate(tab, section = null) {
  if (!tab) return;
  store.set({ active: tab });
  try {
    const result = await rpc("activate", { tab, section });
    const patch = { open: result.open, active: result.active };
    if (tab !== "local" && tab !== "fleet") patch.hostSections = { ...store.get().hostSections, [tab]: result.section };
    store.set(patch);
  } catch (e) {
    toast(e.message, "error");
  }
}

async function closeTab(name) {
  if (name === "local" || name === "fleet") return;
  const result = await rpc("close", { name });
  closeScope(name);
  closeFiles(name);
  store.set({ open: result.open, active: result.active });
}

function step(delta) {
  const order = tabOrder();
  const index = order.indexOf(store.get().active);
  activate(order[(index + delta + order.length) % order.length]);
}

function stepSection(host, delta) {
  const sections = store.get().init.sections.map((s) => s[0]);
  const current = (store.get().hostSections || {})[host] || "overview";
  const index = sections.indexOf(current);
  setSection(host, sections[(index + delta + sections.length) % sections.length]);
}

function Tab({ name, index, active, drag }) {
  const state = store.get();
  const info = (state.tabs || {})[name];
  const host = (state.hosts || []).find((h) => h.name === name);
  const label = info ? info.label : host ? host.label : name;
  const level = info ? (info.paused ? "paused" : info.level) : "pending";
  const flash = (state.flash || {})[name];
  // The dot already shows the level: the badge adds the number of findings, ~ (stale) and ‖ (paused).
  const badge = info && info.badge ? info.badge.map(([text, cls]) => [text.replace(/^[●▲■×·⊘]/, ""), cls]).filter(([text]) => text) : [];
  return html`<div class=${"tab " + (active ? "active " : "") + (flash ? "flash " : "") + (drag.dragging === name ? "dragging" : "")}
      draggable="true" title=${host ? host.target : ""}
      onMouseDown=${(e) => { if (e.button === 1) { e.preventDefault(); closeTab(name); } }}
      onClick=${() => activate(name)} onContextMenu=${(e) => hostMenu(e, name)}
      onDragStart=${(e) => { drag.start(name); e.dataTransfer.effectAllowed = "move"; }}
      onDragOver=${(e) => { e.preventDefault(); drag.over(name); }} onDragEnd=${() => drag.end()}>
    ${index < 9 && html`<span class="num">${index + 1}</span>`}
    <span class=${"dot " + level} />
    <span>${label}</span>
    ${badge.length > 0 && html`<${Spans} cls="badge" s=${badge} />`}
    <span class="x" title=${t("Close")} onClick=${(e) => { e.stopPropagation(); closeTab(name); }}><${Icon} name="x" size=${12} /></span>
  </div>`;
}

function TopBar() {
  const state = useStore();
  const [dragging, setDragging] = useState(null);
  const order = useRef(null);
  const drag = {
    dragging,
    start: (name) => { setDragging(name); order.current = [...state.open]; },
    over: (name) => {
      if (!dragging || name === dragging || !order.current) return;
      const list = order.current.filter((n) => n !== dragging);
      list.splice(list.indexOf(name) + (order.current.indexOf(name) > order.current.indexOf(dragging) ? 1 : 0), 0, dragging);
      order.current = list;
      store.set({ open: list });
    },
    end: () => {
      setDragging(null);
      if (order.current) rpc("reorder", { names: order.current }).then((open) => store.set({ open }));
      order.current = null;
    },
  };
  const fleetBad = Object.values(state.fleet.rows || {}).filter((r) => r.level === "crit" || r.level === "error").length;
  const themeIcon = document.documentElement.dataset.theme === "light" ? "moon" : "sun";
  return html`<div class="topbar">
    <div class="brand"><img class="brand-mark" src="icon.png" alt="Zir SSH" draggable="false" /></div>
    <div class="tabs">
      <div class=${"tab " + (state.active === "local" ? "active" : "")} onClick=${() => activate("local")} title=${t("This computer")}>
        <span class="num">1</span><${Icon} name="local" size=${15} /><span>${t("Local")}</span></div>
      <div class=${"tab " + (state.active === "fleet" ? "active" : "")} onClick=${() => activate("fleet")}>
        <span class="num">2</span><${Icon} name="fleet" size=${15} /><span>${t("Fleet")}</span>
        ${fleetBad > 0 && html`<span class="badge r">${fleetBad}</span>`}</div>
      ${(state.open || []).map((name, i) => html`<${Tab} key=${name} name=${name} index=${i + 2} active=${state.active === name} drag=${drag} />`)}
      <${Button} small kind="ghost" icon="plus" title=${t("Add server") + " (Ctrl+N)"} onClick=${() => addHostDialog()} />
    </div>
    <div class="top-actions">
      <${Button} small kind="ghost" icon="search" title=${t("Find a server…") + " (Ctrl+K)"} onClick=${() => paletteDialog()} />
      <${Button} small kind="ghost" icon=${themeIcon} title=${t("Theme")} onClick=${toggleTheme} />
      <${Button} small kind="ghost" icon="key" title=${t("Identity cards")} onClick=${() => cardsDialog()} />
      <${Button} small kind="ghost" icon="settings" title=${t("Settings")} onClick=${() => settingsDialog()} />
      <${Button} small kind="ghost" icon="help" title=${t("Help") + " (F1)"} onClick=${() => helpDialog()} />
    </div>
  </div>`;
}

async function toggleTheme() {
  const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
  applyTheme(next);
  store.set({});
  try {
    const settings = await rpc("settings");
    await rpc("save_settings", { language: settings.language, theme: next, titles: Object.fromEntries(settings.hosts.map((h) => [h.name, h.title])) });
  } catch (e) { toastError(e, t("The theme applies now but was not saved")); }
}

function StatusBar() {
  const state = useStore();
  const info = state.active && !["local", "fleet"].includes(state.active) ? (state.tabs || {})[state.active] : null;
  return html`<div class="statusbar">
    <span>${state.fleet.summary || ""}</span>
    <span class="grow" />
    ${info && info.paused && html`<span class="y">${t("paused")}</span>`}
    ${state.init.demo && html`<span class="c">${t("demo")}</span>`}
    <span class="faint">Zir SSH ${state.init.version}</span>
  </div>`;
}

// ---- the window ------------------------------------------------------------------------------------

function App() {
  const state = useStore();
  useTerminalEvents();
  const visited = useRef(new Set());
  if (state.active) visited.current.add(state.active);
  for (const name of [...visited.current]) if (!["local", "fleet"].includes(name) && !(state.open || []).includes(name)) visited.current.delete(name);
  const hosts = [...visited.current].filter((n) => n !== "local" && n !== "fleet");
  return html`<div class="app">
    <${TopBar} />
    <main>
      ${visited.current.has("local") && html`<div class="view" style=${state.active === "local" ? "" : "display:none"}>
        <${TerminalSection} scope="local" visible=${state.active === "local"} /></div>`}
      ${state.active === "fleet" && html`<div class="view"><${FleetView} /></div>`}
      ${hosts.map((name) => html`<div key=${name} class="view" style=${state.active === name ? "" : "display:none"}>
        <${HostView} name=${name} visible=${state.active === name} /></div>`)}
    </main>
    <${StatusBar} />
    <${Dialogs} /><${Menu} /><${Toasts} /><${Tooltip} />
  </div>`;
}

// ---- events from Python ---------------------------------------------------------------------------------

function listen() {
  on("tabs", (m) => store.set({ tabs: Object.fromEntries(m.tabs.map((tab) => [tab.name, tab])) }));
  on("fleet", (m) => {
    const old = store.get().fleet;
    const rows = m.full ? m.rows : { ...old.rows, ...m.rows };
    for (const name of Object.keys(rows)) if (!m.order.includes(name)) delete rows[name];
    store.set({ fleet: { order: m.order, rows, summary: m.summary } });
  });
  on("host", (m) => store.set((s) => ({ hostData: { ...s.hostData, [m.name]: m } })));
  on("notify", (m) => toast(m.text, m.level === "warning" ? "warn" : m.level, m.title, m.timeout || 4));
  on("bad", (m) => {
    toast(m.text, "error", `${m.label}: ${m.title}`, 8);
    store.set((s) => ({ flash: { ...s.flash, [m.name]: true } }));
    setTimeout(() => store.set((s) => ({ flash: { ...s.flash, [m.name]: false } })), 2600);
  });
  const askedKeys = [];
  on("ask_key", async (m) => {
    askedKeys.push(m.name);
    if (askedKeys.length > 1) return;
    while (askedKeys.length) {
      await addKeyDialog(askedKeys[0]);
      askedKeys.shift();
    }
  });
  on("open_tab", (m) => activate(m.tab));
  on("command", (m) => command(m.name, m));
  on("close_requested", () => quit());
  on("reload", () => { closeAllTerminals(); location.reload(); });
}

async function command(name, detail = {}) {
  const active = store.get().active;
  const host = !["local", "fleet"].includes(active) ? active : null;
  switch (name) {
    case "settings": return settingsDialog();
    case "help": return helpDialog();
    case "quit": return quit();
    case "palette": return paletteDialog();
    case "add": return addHostDialog();
    case "cards": return cardsDialog();
    case "my_snippets": return mySnippetsDialog(host);
    case "refresh": rpc("refresh"); toast(t("Polling every host now"), "info", "", 2); return;
    case "pause_all": {
      const paused = await rpc("pause", {});
      toast(paused ? t("all hosts paused") : t("all hosts resumed"), "info", "", 2);
      return;
    }
    case "fleet": case "local": return activate(name);
    case "tab+1": return step(1);
    case "tab-1": return step(-1);
    case "section+1": case "section-1": {
      const target = detail.host || host;
      if (target && target !== "local") stepSection(target, name === "section+1" ? 1 : -1);
      return;
    }
    case "close_tab": if (host) closeTab(host); return;
    case "remove": if (host) removeHostDialog(host); return;
  }
}

let quitting = false;
async function quit() {
  if (quitting) return;
  quitting = true;
  try {
    const info = await rpc("quit_info");
    const reasons = [];
    if (info.copying) reasons.push(t("Files are being copied: the copy stops."));
    if (info.terminals) reasons.push(t("Open terminal sessions end: {n}", { n: info.terminals }));
    if (info.bad.length) reasons.push(t("Hosts need attention: {hosts}", { hosts: info.bad.join(", ") }));
    if (!reasons.length || (await confirmDialog(t("Quit Zir SSH?"), reasons.join("\n"), t("Quit")))) {
      closeAllTerminals();
      await rpc("quit");
    }
  } finally {
    quitting = false;
  }
}

// ---- keyboard -----------------------------------------------------------------------------------------------

function onKey(e) {
  if (e.defaultPrevented || dialogOpen()) return;
  const inTerminal = !!(document.activeElement && document.activeElement.closest(".xterm"));
  if (inTerminal) return; // every key belongs to the program in the terminal; Ctrl+] opens our menu
  const mod = isMac ? e.metaKey : e.ctrlKey;
  const typing = !!(e.target.closest && e.target.closest("input, textarea, select"));
  const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
  const done = () => { e.preventDefault(); e.stopPropagation(); };

  if (e.ctrlKey && e.key === "Tab") { done(); return step(e.shiftKey ? -1 : 1); }
  if ((isMac ? e.metaKey : e.altKey) && /^Digit[1-9]$/.test(e.code)) {
    done();
    const order = tabOrder();
    const target = order[Number(e.code.slice(5)) - 1];
    if (target) activate(target);
    return;
  }
  if (mod && !e.shiftKey && !e.altKey) {
    const map = { k: "palette", n: "add", w: "close_tab", r: "refresh", ",": "settings", q: isMac ? "quit" : null };
    if (map[key]) { done(); return command(map[key]); }
  }
  if (typing) return;
  if (e.key === "F1") { done(); return helpDialog(); }
}

// ---- self test (ZIR_SELF_TEST=1): walk through every view of a demo host ------------------------------------

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
async function until(test, ms = 15000, what = "") {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (test()) return;
    await sleep(100);
  }
  throw new Error(`timeout: ${what}`);
}

async function closeTopDialog() {
  const overlays = document.querySelectorAll(".overlay");
  const top = overlays[overlays.length - 1];
  const target = top.querySelector(":focus") || top.querySelector(".modal");
  target.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  await until(() => document.querySelectorAll(".overlay").length < overlays.length, 5000, "dialog closes");
}

async function shot(name) {
  const toasts = document.querySelector(".toasts");
  if (toasts) toasts.style.visibility = "hidden"; // a "needs attention" toast is not part of the view
  await sleep(400);
  await rpc("self_test_shot", { name }).catch(() => {});
  if (toasts) toasts.style.visibility = "";
}

async function selfTest() {
  try {
    if (store.get().welcome) {
      const result = await rpc("start_demo");
      store.set({ welcome: false, hosts: result.hosts, open: result.open });
    }
    await activate("fleet");
    await until(() => Object.keys(store.get().fleet.rows).length > 0, 20000, "fleet rows");
    await sleep(2500);
    await shot("fleet");
    const name = store.get().fleet.order[0];
    await activate(name);
    for (const [section] of store.get().init.sections) {
      await setSection(name, section);
      if (store.get().init.tool_sections.includes(section)) {
        await sleep(section === "terminal" ? 1500 : 800);
        if (section === "files") {
          await until(() => document.querySelectorAll(".panel .tbl tbody tr").length > 0, 15000, "files");
          const wrap = document.querySelector(".panel .tbl-wrap");
          if (wrap && wrap.scrollHeight > wrap.clientHeight + 40) { // a redraw must not jump back to the cursor
            wrap.scrollTop = wrap.scrollHeight;
            await sleep(100);
            const scrolled = wrap.scrollTop;
            redrawFiles(name);
            await sleep(300);
            if (wrap.scrollTop < scrolled - 20) throw new Error("the file list jumped back to the cursor after a redraw");
            wrap.scrollTop = 0;
          }
        }
      } else {
        await until(() => { const d = store.get().hostData[name]; return d && d.section === section && (d.content || d.message); }, 15000, section);
        await sleep(150);
      }
      await shot(section);
    }
    // every dialog opens and closes with Esc
    const dialogs = [["settings", settingsDialog], ["help", helpDialog], ["palette", paletteDialog], ["add-host", addHostDialog],
      ["cards", cardsDialog], ["my-snippets", () => mySnippetsDialog(name)], ["add-key", () => addKeyDialog(name)]];
    for (const [label, open] of dialogs) {
      open();
      await until(() => document.querySelector(".modal"), 5000, `dialog ${label}`);
      await shot(`dialog-${label}`);
      await closeTopDialog();
    }
    await setSection(name, "terminal");
    await sleep(500);
    const session = activeSession(name);
    if (session) {
      // A cell measured before the font loaded is tiny with wide gaps: catch that here.
      await until(() => session.opened, 10000, "terminal opens");
      const cell = session.term._core._renderService.dimensions.css.cell;
      const probe = document.createElement("span");
      probe.style.cssText = 'font: 13px "JetBrains Mono"; position: absolute; visibility: hidden';
      probe.textContent = "M".repeat(10);
      document.body.appendChild(probe);
      const expected = probe.getBoundingClientRect().width / 10 * (session.term.options.fontSize / 13);
      probe.remove();
      if (!(cell.width > expected * 0.8 && cell.width < expected * 1.25)) {
        throw new Error(`terminal cell ${cell.width.toFixed(2)}px wide, the font needs ${expected.toFixed(2)}px`);
      }
    }
    if (session) {
      terminalMenu(session);
      await until(() => document.querySelector(".modal"), 5000, "terminal menu");
      await shot("dialog-terminal-menu");
      await closeTopDialog();
    }
    await activate("local");
    await sleep(800);
    await rpc("self_test_result", { ok: true, detail: `fleet, ${store.get().init.sections.length} sections of ${name}, local terminal` });
  } catch (e) {
    await rpc("self_test_result", { ok: false, detail: String(e && e.message ? e.message : e) });
  }
}

// ---- start ------------------------------------------------------------------------------------------------------

async function main() {
  await connect();
  const init = await rpc("init");
  setLanguage(init.lang, init.uk, init.uk_plural);
  applyTheme(init.theme);
  setTerminalFontSize(init.terminal_font_size || 13, false);
  document.title = "Zir SSH";
  if (isMac) document.documentElement.classList.add("mac");
  store.set({
    init, hosts: init.hosts, open: init.open, active: init.active || "fleet", hostSections: init.host_sections || {},
    hostData: {}, tabs: {}, fleet: { order: [], rows: {}, summary: "" }, welcome: init.welcome, flash: {},
    dialogs: [], toasts: [], menu: null,
  });
  listen();
  addEventListener("keydown", onKey);
  render(html`<${App} />`, document.getElementById("root"));
  if (!init.welcome && init.active) activate(init.active);
  if (location.hash === "#selftest") selfTest();
}

main().catch((e) => {
  console.error("start failed: " + (e && e.stack ? e.stack : e));
  document.getElementById("root").textContent = String(e);
});

