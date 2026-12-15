// Talking to Python (zir/gui/backend.py), translations, theme, small shared state.
import { useEffect, useReducer, useRef } from "./vendor/preact-htm.module.js";

let backend = null;
const pending = new Map();
let nextId = 1;
const bus = new EventTarget();

export function connect() {
  return new Promise((resolve) => {
    new QWebChannel(qt.webChannelTransport, (channel) => {
      backend = channel.objects.backend;
      backend.event.connect(receive);
      resolve();
    });
  });
}

function receive(text) {
  let message;
  try { message = JSON.parse(text); } catch (e) { return; }
  if (message.type === "reply") {
    const waiting = pending.get(message.id);
    if (!waiting) return;
    pending.delete(message.id);
    if ("error" in message) waiting.reject(new Error(message.error));
    else waiting.resolve(message.result);
    return;
  }
  bus.dispatchEvent(new CustomEvent(message.type, { detail: message }));
}

/** Call a backend method; resolves with its result, rejects with the message to show. */
export function rpc(method, params = {}) {
  const id = nextId++;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    backend.call(JSON.stringify({ id, method, params }));
  });
}

/** Fire and forget (terminal input): no answer comes back. */
export function fire(method, params = {}) {
  backend.call(JSON.stringify({ id: null, method, params }));
}

export function on(type, handler) {
  const listener = (event) => handler(event.detail);
  bus.addEventListener(type, listener);
  return () => bus.removeEventListener(type, listener);
}

export function emit(type, detail = {}) {
  bus.dispatchEvent(new CustomEvent(type, { detail }));
}

export function useEvent(type, handler, deps = []) {
  const ref = useRef(handler);
  ref.current = handler;
  useEffect(() => on(type, (detail) => ref.current(detail)), [type, ...deps]);
}

/** A tiny global store: set(patch) re-renders every component that used useStore(). */
const state = {};
const listeners = new Set();
export const store = {
  get: () => state,
  set(patch) {
    Object.assign(state, typeof patch === "function" ? patch(state) : patch);
    listeners.forEach((fn) => fn());
  },
};
export function useStore() {
  const [, force] = useReducer((n) => n + 1, 0);
  useEffect(() => { listeners.add(force); return () => listeners.delete(force); }, []);
  return state;
}

// ---- translations: the same catalog as the Python side (zir/locale_uk.py) ----

let LANG = "uk";
let UK = {};
let UK_PLURAL = {};

export function setLanguage(lang, uk, ukPlural) {
  LANG = lang;
  UK = uk || {};
  UK_PLURAL = ukPlural || {};
  document.documentElement.lang = lang;
}

function fill(text, values) {
  if (!values) return text;
  return text.replace(/\{(\w+)\}/g, (match, key) => (key in values ? String(values[key]) : match));
}

/** _() of zir/i18n.py. Source strings are English. */
export function t(text, values) {
  return fill(LANG === "uk" ? (UK[text] ?? text) : text, values);
}

function ukForm(n) {
  if (n % 10 === 1 && n % 100 !== 11) return 0;
  if (n % 10 >= 2 && n % 10 <= 4 && !(n % 100 >= 12 && n % 100 <= 14)) return 1;
  return 2;
}

/** _n() of zir/i18n.py. */
export function tn(singular, plural, n, values) {
  let text;
  if (LANG === "uk" && UK_PLURAL[singular]) text = UK_PLURAL[singular][ukForm(Math.abs(n))];
  else text = n === 1 ? singular : plural;
  return fill(text, { n, ...(values || {}) });
}

// ---- theme --------------------------------------------------------------------------

let themeChoice = "system";
const media = window.matchMedia("(prefers-color-scheme: light)");

export function applyTheme(choice) {
  themeChoice = choice || "system";
  const theme = themeChoice === "system" ? (media.matches ? "light" : "dark") : themeChoice;
  document.documentElement.dataset.theme = theme;
  emit("theme", { theme });
}
media.addEventListener("change", () => applyTheme(themeChoice));
export const currentTheme = () => document.documentElement.dataset.theme;

// ---- helpers ------------------------------------------------------------------------

export const isMac = navigator.platform.toLowerCase().includes("mac");
export const plain = (spans) => (spans || []).map((s) => s[0]).join("");

export function shortRate(value) {
  for (const [limit, suffix] of [[1e9, "G"], [1e6, "M"], [1e3, "k"]]) {
    if (value >= limit) return (value / limit).toFixed(1) + suffix;
  }
  if (value >= 10) return value.toFixed(0);
  return String(Number(value.toFixed(1)));
}

export function formatValue(fmt, value) {
  if (value == null || Number.isNaN(value)) return "—";
  if (fmt === "pct") return value.toFixed(0) + "%";
  if (fmt === "load") return value < 10 ? value.toFixed(1) : value.toFixed(0);
  return shortRate(value);
}

export function humanBytes(value) {
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let size = value;
  for (const unit of units) {
    if (Math.abs(size) < 1024 || unit === "TiB") return unit === "B" ? `${size} B` : `${size.toFixed(1)} ${unit}`;
    size /= 1024;
  }
  return `${size.toFixed(1)} PiB`;
}

export async function copyText(text) {
  await rpc("clipboard_set", { text });
}
