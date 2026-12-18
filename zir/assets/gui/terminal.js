// The built-in terminal: xterm.js sessions that survive switching tabs and sections.
import { html, useEffect, useReducer, useRef } from "./vendor/preact-htm.module.js";
import { currentTheme, emit, fire, isMac, on, rpc, store, t } from "./core.js";
import { Button, Icon, toastError } from "./ui.js";
import { pickCard, pickSnippet, terminalMenu } from "./dialogs.js";

// The same prompts as zir/widgets/terminal.py PASSWORD_PROMPT.
const PASSWORD_PROMPT = /(password|passphrase|пароль|парольна фраза)[^:\n]{0,60}:\s*$/i;

const THEMES = {
  dark: { background: "#0a0d13", foreground: "#dfe3ec", cursor: "#9aa8ff", cursorAccent: "#0a0d13",
    selectionBackground: "rgba(124,140,255,0.35)", black: "#1b2030", red: "#f2626b", green: "#3ecf8e", yellow: "#f5b84a",
    blue: "#7c8cff", magenta: "#c38bff", cyan: "#4cc3e8", white: "#d5dae5", brightBlack: "#5c6579", brightRed: "#ff8289",
    brightGreen: "#6ae0a9", brightYellow: "#ffd07a", brightBlue: "#a3afff", brightMagenta: "#d6adff", brightCyan: "#7fd9f3", brightWhite: "#ffffff" },
  light: { background: "#fbfcfe", foreground: "#1d2230", cursor: "#4f5bea", cursorAccent: "#fbfcfe",
    selectionBackground: "rgba(79,91,234,0.22)", black: "#1d2230", red: "#d93a45", green: "#12935f", yellow: "#a96f00",
    blue: "#3d48d6", magenta: "#9a3fd1", cyan: "#0f7fa5", white: "#c9cfdb", brightBlack: "#687186", brightRed: "#e5535d",
    brightGreen: "#1aae72", brightYellow: "#c58200", brightBlue: "#4f5bea", brightMagenta: "#b05ae0", brightCyan: "#1597c2", brightWhite: "#ffffff" },
};

// xterm.js measures a cell once, when it opens: with the web font still loading it measures an
// invisible fallback and draws tiny, spread-out letters. So it opens only after the font is in,
// and measures again whenever a font finishes loading later.
const FONT = '"JetBrains Mono", Menlo, Consolas, "DejaVu Sans Mono", monospace';
const fontsReady = Promise.all(["normal", "bold"].map((weight) =>
  document.fonts.load(`${weight} 13px "JetBrains Mono"`, "Aa Бб ─│"))).catch(() => {}).then(() => document.fonts.ready);
const FONT_MIN = 9;
const FONT_MAX = 28;
let fontSize = 13;

export function setTerminalFontSize(size, save = true) {
  fontSize = Math.max(FONT_MIN, Math.min(FONT_MAX, Math.round(size) || 13));
  for (const scope of scopes.values()) for (const s of scope.sessions) s.remeasure();
  if (save) rpc("set_pref", { key: "terminal_font_size", value: fontSize }).catch(() => {});
}
export const terminalFontSize = () => fontSize;

const scopes = new Map(); // scope ("local" or a host) -> {sessions: [], active: index, counter}
const byId = new Map(); // backend terminal id -> session
let globalListeners = false;

function scopeOf(name) {
  if (!scopes.has(name)) scopes.set(name, { sessions: [], active: -1, counter: 0 });
  return scopes.get(name);
}

function listen() {
  if (globalListeners) return;
  globalListeners = true;
  on("term", (m) => {
    const session = byId.get(m.id);
    if (session) session.output(m.data);
  });
  on("term_exit", (m) => {
    const session = byId.get(m.id);
    if (session) session.ended();
  });
  const remeasureAll = () => { for (const scope of scopes.values()) for (const s of scope.sessions) s.remeasure(); };
  document.fonts.addEventListener("loadingdone", remeasureAll);
  // Another screen or zoom: a different device pixel ratio needs new cell sizes.
  const watchScale = () => {
    const query = matchMedia(`(resolution: ${devicePixelRatio}dppx)`);
    query.addEventListener("change", () => { remeasureAll(); watchScale(); }, { once: true });
  };
  watchScale();
  on("theme", ({ theme }) => {
    for (const scope of scopes.values()) for (const s of scope.sessions) s.term.options.theme = THEMES[theme];
  });
}

class Session {
  constructor(scope, title) {
    this.scope = scope; // "local" or a host name
    this.title = title;
    this.id = null;
    this.running = false;
    this.el = document.createElement("div");
    this.el.className = "term-el";
    this.term = new Terminal({
      macOptionIsMeta: true, allowProposedApi: true, scrollback: 5000, cursorBlink: true,
      fontFamily: FONT, fontSize, lineHeight: 1.12,
      customGlyphs: true, theme: THEMES[currentTheme()] || THEMES.dark, rightClickSelectsWord: false,
    });
    this.fit = new FitAddon.FitAddon();
    this.term.loadAddon(this.fit);
    this.term.loadAddon(new Unicode11Addon.Unicode11Addon());
    this.term.unicode.activeVersion = "11";
    this.opened = false;
    this.promptSeen = null;
    this.listeners = new Set();

    this.term.onData((data) => this.input(data));
    this.term.onBinary((data) => this.input(data));
    this.term.onSelectionChange(() => {
      const text = this.term.getSelection();
      if (text) rpc("clipboard_set", { text }).catch(() => {});
    });
    this.term.attachCustomKeyEventHandler((e) => this.key(e));
    this.el.addEventListener("contextmenu", async (e) => {
      e.preventDefault();
      try { this.paste(await rpc("clipboard_get")); } catch (err) { /* nothing to paste */ }
    });
  }

  changed() { this.listeners.forEach((fn) => fn()); }

  key(e) {
    if (e.type !== "keydown") return true;
    // Ctrl+] opens the Zir SSH menu; everything else belongs to the program in the terminal.
    if (e.ctrlKey && !e.altKey && !e.metaKey && (e.key === "]" || e.code === "BracketRight")) {
      e.preventDefault();
      emit("terminal_menu", { session: this });
      return false;
    }
    const zoom = isMac ? e.metaKey : e.ctrlKey;
    if (zoom && !e.altKey && ["=", "+", "-", "_", "0"].includes(e.key)) {
      e.preventDefault();
      setTerminalFontSize(e.key === "0" ? 13 : fontSize + (e.key === "-" || e.key === "_" ? -1 : 1));
      return false;
    }
    const mod = isMac ? e.metaKey : e.ctrlKey && e.shiftKey;
    if (mod && (e.key === "c" || e.key === "C") && this.term.hasSelection()) {
      rpc("clipboard_set", { text: this.term.getSelection() });
      return false;
    }
    if (mod && (e.key === "v" || e.key === "V")) {
      rpc("clipboard_get").then((text) => this.paste(text)).catch(() => {});
      e.preventDefault();
      return false;
    }
    if (!this.running && !this.starting && e.key === "Enter") {
      this.start();
      return false;
    }
    return true;
  }

  input(data) {
    if (this.running) fire("term_input", { id: this.id, data });
  }

  paste(text) {
    if (text) this.term.paste(text);
    this.term.focus();
  }

  attach(container) {
    if (this.el.parentNode !== container) container.appendChild(this.el);
    // The sessions of a scope share one container and lie on top of each other: only this one shows.
    for (const el of container.querySelectorAll(":scope > .term-el")) el.style.display = el === this.el ? "" : "none";
    if (!this.opened) {
      this.opened = true;
      // The DOM renderer: the WebGL one measures cells at the wrong scale on some Retina screens
      // inside Qt WebEngine (tiny, spread-out letters), and text output is fast enough without it.
      this.term.open(this.el);
    }
    this.resize();
  }

  /** The font or its size changed: measure the cell again (a new fontFamily value forces it). */
  remeasure() {
    if (!this.opened) { this.term.options.fontSize = fontSize; return; }
    this.term.options.fontFamily = FONT + ", monospace";
    this.term.options.fontFamily = FONT;
    this.term.options.fontSize = fontSize;
    this.term.refresh(0, this.term.rows - 1);
    this.resize();
  }

  resize() {
    if (!this.el.isConnected || !this.el.clientWidth) return;
    try { this.fit.fit(); } catch (e) { return; }
    if (this.running && this.id != null) fire("term_resize", { id: this.id, cols: this.term.cols, rows: this.term.rows });
  }

  async start() {
    this.starting = true;
    try {
      this.resize();
      const result = await rpc("term_open", { host: this.scope === "local" ? null : this.scope,
        cols: this.term.cols || 80, rows: this.term.rows || 24 });
      this.id = result.id;
      byId.set(this.id, this);
      this.running = true;
      this.changed();
      if (this.pending) {
        const text = this.pending;
        this.pending = null;
        setTimeout(() => this.paste(text), 300);
      }
    } catch (e) {
      this.term.write(`\r\n\x1b[31m${e.message}\x1b[0m\r\n`);
    } finally {
      this.starting = false;
    }
  }

  output(data) {
    this.term.write(data, () => this.checkPrompt());
  }

  checkPrompt() {
    const buffer = this.term.buffer.active;
    const line = buffer.getLine(buffer.baseY + buffer.cursorY);
    const text = line ? line.translateToString(true).slice(0, buffer.cursorX) : "";
    if (!PASSWORD_PROMPT.test(text)) { this.promptSeen = null; return; }
    const seen = `${buffer.baseY + buffer.cursorY}:${text}`;
    if (seen === this.promptSeen) return;
    this.promptSeen = seen;
    emit("password_prompt", { session: this });
  }

  ended() {
    byId.delete(this.id);
    this.running = false;
    this.term.write(`\r\n\x1b[2m${t("[session ended — press Enter to reconnect]")}\x1b[0m\r\n`);
    this.changed();
  }

  close() {
    if (this.id != null) { rpc("term_close", { id: this.id }).catch(() => {}); byId.delete(this.id); }
    this.running = false;
    this.term.dispose();
    this.el.remove();
  }
}

export function newSession(scopeName) {
  const scope = scopeOf(scopeName);
  scope.counter += 1;
  const session = new Session(scopeName, t("Terminal {n}", { n: scope.counter }));
  scope.sessions.push(session);
  scope.active = scope.sessions.length - 1;
  return session;
}

/** Type text into the scope's current session (opened if needed) without pressing Enter. */
export function typeInto(scopeName, text) {
  const scope = scopeOf(scopeName);
  if (!scope.sessions.length) newSession(scopeName);
  const session = scope.sessions[scope.active];
  if (session.running) session.paste(text);
  else session.pending = text;
}

export function closeSession(scopeName, index) {
  const scope = scopeOf(scopeName);
  const session = scope.sessions[index];
  if (!session) return;
  session.close();
  scope.sessions.splice(index, 1);
  scope.active = Math.min(scope.active, scope.sessions.length - 1);
}

/** Close every session of a host (its tab was closed / the host removed). */
export function closeScope(scopeName) {
  const scope = scopes.get(scopeName);
  if (!scope) return;
  for (const session of scope.sessions) session.close();
  scopes.delete(scopeName);
}

export function closeAllTerminals() {
  for (const name of [...scopes.keys()]) closeScope(name);
}

export const scopeSessions = (scopeName) => (scopes.get(scopeName) || { sessions: [] }).sessions;

export function activeSession(scopeName) {
  const scope = scopes.get(scopeName);
  return scope ? scope.sessions[scope.active] : null;
}

export const runningSessions = () => [...byId.values()].filter((s) => s.running).length;

export function TerminalSection({ scope: scopeName, visible = true }) {
  listen();
  const [, redraw] = useReducer((n) => n + 1, 0);
  const box = useRef();
  const scope = scopeOf(scopeName);
  const session = scope.sessions[scope.active];
  const supported = store.get().init.terminal;

  useEffect(() => {
    if (supported && !scope.sessions.length) { newSession(scopeName); redraw(); }
    return on("terminal_changed", (d) => d.scope === scopeName && redraw());
  }, []);

  useEffect(() => {
    if (!session || !box.current || !visible) return;
    let alive = true;
    let timer = null;
    const container = box.current;
    const listener = () => redraw();
    session.listeners.add(listener);
    const observer = new ResizeObserver(() => session.resize());
    fontsReady.then(() => {
      if (!alive) return;
      session.attach(container);
      if (!session.running && !session.starting && session.id == null) session.start();
      timer = setTimeout(() => { session.resize(); session.term.focus(); }, 30);
      observer.observe(container);
    });
    return () => { alive = false; observer.disconnect(); clearTimeout(timer); session.listeners.delete(listener); };
  }, [session, visible]);

  const add = () => { newSession(scopeName); redraw(); };
  const close = (index) => { closeSession(scopeName, index); redraw(); };
  const select = (index) => { scope.active = index; redraw(); };
  const withSession = async (fn) => {
    const current = activeSession(scopeName);
    if (current) await fn(current);
  };

  if (!supported) return html`<div class="empty">${t("The built-in terminal is not available on this system")}</div>`;
  return html`<div class="term-wrap">
    <div class="term-bar">
      ${scope.sessions.map((s, i) => html`<div key=${i} class=${"term-tab " + (i === scope.active ? "active " : "") + (s.running || s.starting ? "" : "ended")}
          onClick=${() => select(i)}>
        <${Icon} name="terminal" size=${14} /><span>${s.title}</span>
        <span class="x" title=${t("Close")} onClick=${(e) => { e.stopPropagation(); close(i); }}><${Icon} name="x" size=${12} /></span></div>`)}
      <${Button} small kind="ghost" icon="plus" title=${t("New terminal")} onClick=${add} />
      <span class="grow" />
      <span class="term-zoom" title=${t("Terminal font size")}>
        <${Button} small kind="ghost" title=${t("Smaller text")} onClick=${() => { setTerminalFontSize(fontSize - 1); redraw(); }}>A−</${Button}>
        <span class="faint small">${fontSize}</span>
        <${Button} small kind="ghost" title=${t("Larger text")} onClick=${() => { setTerminalFontSize(fontSize + 1); redraw(); }}>A+</${Button}>
      </span>
      <${Button} small kind="ghost" icon="key" title=${t("Type a password from an identity card (Ctrl+] p)")} onClick=${() => withSession((s) => pickCard(s))}>${t("Passwords")}</${Button}>
      <${Button} small kind="ghost" icon="snippets" title=${t("Insert a prepared command (Ctrl+] s)")} onClick=${() => withSession((s) => pickSnippet(s))}>${t("Snippets")}</${Button}>
      <${Button} small kind="ghost" icon="menu" title="Ctrl+]" onClick=${() => withSession((s) => terminalMenu(s))} />
    </div>
    <div class="term-host" ref=${box}>
      ${!session && html`<div class="empty"><${Button} kind="primary" icon="plus" title=${t("Open a new terminal session (Ctrl+] n)")} onClick=${add}>${t("New terminal")}</${Button}></div>`}
    </div>
  </div>`;
}

export function useTerminalEvents() {
  useEffect(() => {
    const offMenu = on("terminal_menu", ({ session }) => terminalMenu(session).catch(toastError));
    const offPrompt = on("password_prompt", async ({ session }) => {
      if ((store.get().dialogs || []).length) return;
      try {
        const cards = await rpc("cards");
        if (cards.cards.length && session.el.isConnected && session.el.offsetParent) pickCard(session);
      } catch (e) { /* no cards */ }
    });
    return () => { offMenu(); offPrompt(); };
  }, []);
}
