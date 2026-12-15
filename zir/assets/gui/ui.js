// Shared building blocks: icons, buttons, dialogs, toasts, tables, gauges, charts, menus.
import { html, useEffect, useLayoutEffect, useMemo, useRef, useState } from "./vendor/preact-htm.module.js";
import { currentTheme, formatValue, on, plain, rpc, store, t, useStore } from "./core.js";

// ---- icons (24x24 line icons) --------------------------------------------------------------

const PATHS = {
  overview: "M3 13h8V3H3zM13 21h8V11h-8zM3 21h8v-6H3zM13 3v6h8V3z",
  web: "M12 2a10 10 0 100 20 10 10 0 000-20zM2 12h20M12 2a15 15 0 014 10 15 15 0 01-4 10 15 15 0 01-4-10 15 15 0 014-10z",
  db: "M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3zM4 6v6c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6",
  php: "M8 9l-4 3 4 3M16 9l4 3-4 3M13.5 6l-3 12",
  attacks: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM12 8v5M12 16h.01",
  procs: "M4 6h16M4 12h16M4 18h10",
  disks: "M3 13h18l-2-8H5zM3 13v6h18v-6M7 16h.01M11 16h.01",
  network: "M5 12.5a10 10 0 0114 0M8.5 16a5 5 0 017 0M2 9a15 15 0 0120 0M12 19.5h.01",
  services: "M12 15a3 3 0 100-6 3 3 0 000 6zM19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z",
  logs: "M14 3H6a2 2 0 00-2 2v14a2 2 0 002 2h12a2 2 0 002-2V9zM14 3v6h6M8 13h8M8 17h6",
  terminal: "M4 17l6-5-6-5M12 19h8",
  files: "M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z",
  snippets: "M8 4H6a2 2 0 00-2 2v14a2 2 0 002 2h12a2 2 0 002-2V6a2 2 0 00-2-2h-2M9 2h6v4H9zM8 12h8M8 16h5",
  fleet: "M3 4h18v6H3zM3 14h18v6H3zM7 7h.01M7 17h.01",
  local: "M3 4h18v12H3zM8 20h8M12 16v4",
  plus: "M12 5v14M5 12h14",
  x: "M18 6L6 18M6 6l12 12",
  refresh: "M21 12a9 9 0 11-3-6.7L21 8M21 3v5h-5",
  pause: "M8 5v14M16 5v14",
  play: "M7 4l13 8-13 8z",
  power: "M12 2v10M18.4 6.6a9 9 0 11-12.8 0",
  key: "M15 7a4 4 0 11-3.9 4.9L3 20v-3l2-2h2v-2h2l1.1-1.1A4 4 0 0115 7zM16 6h.01",
  trash: "M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14",
  settings: "M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6",
  help: "M12 22a10 10 0 100-20 10 10 0 000 20zM9.1 9a3 3 0 015.8 1c0 2-3 3-3 3M12 17h.01",
  search: "M11 19a8 8 0 100-16 8 8 0 000 16zM21 21l-4.3-4.3",
  folder: "M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z",
  file: "M14 3H6a2 2 0 00-2 2v14a2 2 0 002 2h12a2 2 0 002-2V9zM14 3v6h6",
  link: "M10 13a5 5 0 007.5.5l3-3a5 5 0 00-7-7l-1.7 1.7M14 11a5 5 0 00-7.5-.5l-3 3a5 5 0 007 7l1.7-1.7",
  up: "M12 19V5M5 12l7-7 7 7",
  user: "M20 21v-2a4 4 0 00-4-4H8a4 4 0 00-4 4v2M12 11a4 4 0 100-8 4 4 0 000 8z",
  menu: "M4 6h16M4 12h16M4 18h16",
  more: "M12 13a1 1 0 100-2 1 1 0 000 2zM19 13a1 1 0 100-2 1 1 0 000 2zM5 13a1 1 0 100-2 1 1 0 000 2z",
  sun: "M12 17a5 5 0 100-10 5 5 0 000 10zM12 1v2M12 21v2M4.2 4.2l1.4 1.4M18.4 18.4l1.4 1.4M1 12h2M21 12h2M4.2 19.8l1.4-1.4M18.4 5.6l1.4-1.4",
  moon: "M21 12.8A9 9 0 1111.2 3a7 7 0 009.8 9.8z",
  copy: "M9 9h11v11H9zM5 15H4V4h11v1",
  check: "M20 6L9 17l-5-5",
  edit: "M12 20h9M16.5 3.5a2.1 2.1 0 013 3L7 19l-4 1 1-4z",
  eye: "M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8zM12 15a3 3 0 100-6 3 3 0 000 6z",
  move: "M5 9l-3 3 3 3M9 5l3-3 3 3M15 19l-3 3-3-3M19 9l3 3-3 3M2 12h20M12 2v20",
  arrowUp: "M18 15l-6-6-6 6",
  arrowDown: "M6 9l6 6 6-6",
};

export function Icon({ name, size }) {
  const style = size ? `width:${size}px;height:${size}px` : "";
  return html`<svg class="i" viewBox="0 0 24 24" style=${style}><path d=${PATHS[name] || PATHS.file} /></svg>`;
}

// ---- text from the shared views ------------------------------------------------------------

export function Spans({ s, cls = "" }) {
  return html`<span class=${"spans " + cls}>${(s || []).map(([text, c]) => (c ? html`<span class=${c}>${text}</span>` : text))}</span>`;
}

/** Split spans into lines (the views use "\n"). */
export function lines(spans) {
  const out = [[]];
  for (const [text, cls] of spans || []) {
    const parts = text.split("\n");
    parts.forEach((part, index) => {
      if (index) out.push([]);
      if (part) out[out.length - 1].push([part, cls]);
    });
  }
  return out;
}

export function Button({ children, kind = "", icon, title, onClick, disabled, small, type = "button" }) {
  const classes = ["btn", kind, small ? "small" : "", icon && !children ? "icon" : ""].join(" ");
  return html`<button type=${type} class=${classes} title=${title} disabled=${disabled} onClick=${onClick}>
    ${icon && html`<${Icon} name=${icon} />`}${children}</button>`;
}

// ---- dialogs: openDialog(render) -> Promise of what the dialog closed with ------------------

let dialogCounter = 0;
export function openDialog(render) {
  return new Promise((resolve) => {
    const id = ++dialogCounter;
    const previous = document.activeElement;
    const dialog = { id, render, resolve, previous };
    store.set((s) => ({ dialogs: [...(s.dialogs || []), dialog] }));
  });
}

function closeDialog(id, value) {
  const dialogs = store.get().dialogs || [];
  const dialog = dialogs.find((d) => d.id === id);
  if (!dialog) return;
  store.set({ dialogs: dialogs.filter((d) => d.id !== id) });
  dialog.resolve(value);
  if (dialog.previous && dialog.previous.isConnected) setTimeout(() => dialog.previous.focus(), 0);
}

export const dialogOpen = () => (store.get().dialogs || []).length > 0;

export function Dialogs() {
  const state = useStore();
  return (state.dialogs || []).map((d) => html`<${DialogHost} key=${d.id} dialog=${d} />`);
}

function DialogHost({ dialog }) {
  return dialog.render((value) => closeDialog(dialog.id, value));
}

export function Modal({ title, close, children, footer, size = "", onKey, cancelValue = null, head, sticky = false }) {
  const ref = useRef();
  useEffect(() => {
    const first = ref.current && ref.current.querySelector("[autofocus], input, textarea, select, .btn.primary");
    if (first) first.focus();
  }, []);
  const keydown = (event) => {
    if (onKey && onKey(event) === true) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close(cancelValue);
    }
  };
  return html`<div class="overlay" onMouseDown=${(e) => !sticky && e.target === e.currentTarget && close(cancelValue)} onKeyDown=${keydown}>
    <div class=${"modal " + size} ref=${ref} role="dialog">
      ${head || html`<div class="modal-head"><h3>${title}</h3>
        <${Button} kind="ghost" small icon="x" title=${t("Close")} onClick=${() => close(cancelValue)} /></div>`}
      <div class="modal-body">${children}</div>
      ${footer && html`<div class="modal-foot">${footer}</div>`}
    </div></div>`;
}

export function confirmDialog(title, body, yes, danger = true) {
  return openDialog((close) => html`<${Modal} title=${title} close=${close} cancelValue=${false}
      footer=${html`<${Button} onClick=${() => close(false)}>${t("Cancel")}</${Button}>
        <${Button} kind=${danger ? "danger" : "primary"} onClick=${() => close(true)}>${yes}</${Button}>`}>
      <div class="select-text" style="white-space:pre-wrap">${body}</div></${Modal}>`);
}

export function askText(title, prompt, value = "", ok = null, select = null) {
  return openDialog((close) => html`<${AskText} title=${title} prompt=${prompt} value=${value} ok=${ok || t("OK")}
      select=${select} close=${close} />`);
}

function AskText({ title, prompt, value, ok, select, close }) {
  const [text, setText] = useState(value);
  const input = useRef();
  useLayoutEffect(() => {
    const el = input.current;
    if (!el) return;
    el.focus();
    if (select) el.setSelectionRange(select[0], select[1]);
    else el.select();
  }, []);
  const submit = (e) => { e.preventDefault(); close(text); };
  return html`<${Modal} title=${title} close=${close}
      footer=${html`<${Button} onClick=${() => close(null)}>${t("Cancel")}</${Button}>
        <${Button} kind="primary" onClick=${() => close(text)}>${ok}</${Button}>`}>
    <form onSubmit=${submit} class="field"><label>${prompt}</label>
      <input class="input mono" ref=${input} value=${text} onInput=${(e) => setText(e.target.value)} /></form>
  </${Modal}>`;
}

// ---- toasts ------------------------------------------------------------------------------------

let toastCounter = 0;
export function toast(text, level = "info", title = "", timeout = 4) {
  const id = ++toastCounter;
  store.set((s) => ({ toasts: [...(s.toasts || []), { id, text, level, title }].slice(-5) }));
  setTimeout(() => store.set((s) => ({ toasts: (s.toasts || []).filter((x) => x.id !== id) })), timeout * 1000);
}
export const toastError = (error, title = "") => toast(String(error && error.message ? error.message : error), "error", title, 8);

export function Toasts() {
  const state = useStore();
  return html`<div class="toasts">${(state.toasts || []).map((item) => html`<div key=${item.id} class=${"toast " + item.level}
      onClick=${() => store.set((s) => ({ toasts: s.toasts.filter((x) => x.id !== item.id) }))}>
    ${item.title && html`<div class="tt">${item.title}</div>`}${item.text}</div>`)}</div>`;
}

// ---- context menu -----------------------------------------------------------------------------

export function showMenu(event, items) {
  event.preventDefault();
  store.set({ menu: { x: event.clientX, y: event.clientY, items } });
}

export function Menu() {
  const state = useStore();
  const menu = state.menu;
  const ref = useRef();
  const [pos, setPos] = useState(null);
  useLayoutEffect(() => {
    if (!menu || !ref.current) return;
    const rect = ref.current.getBoundingClientRect();
    setPos({ x: Math.min(menu.x, innerWidth - rect.width - 8), y: Math.min(menu.y, innerHeight - rect.height - 8) });
  }, [menu]);
  useEffect(() => {
    if (!menu) return;
    const hide = () => store.set({ menu: null });
    const key = (e) => e.key === "Escape" && hide();
    setTimeout(() => { addEventListener("mousedown", hide); addEventListener("keydown", key); addEventListener("blur", hide); });
    return () => { removeEventListener("mousedown", hide); removeEventListener("keydown", key); removeEventListener("blur", hide); };
  }, [menu]);
  if (!menu) return null;
  const style = pos ? `left:${pos.x}px;top:${pos.y}px` : `left:${menu.x}px;top:${menu.y}px;visibility:hidden`;
  return html`<div class="menu" ref=${ref} style=${style} onMouseDown=${(e) => e.stopPropagation()}>
    ${menu.items.map((item, i) => item === "-" ? html`<div class="msep" key=${i} />` :
      html`<div key=${i} class=${"mi " + (item.danger ? "danger" : "")} onClick=${() => { store.set({ menu: null }); item.run(); }}>
        ${item.icon && html`<${Icon} name=${item.icon} />`}<span>${item.label}</span>${item.key && html`<span class="k">${item.key}</span>`}</div>`)}
  </div>`;
}

// ---- tables -------------------------------------------------------------------------------------

function sortKey(cell) {
  const text = plain(cell).trim();
  const number = parseFloat(text.replace(/[^0-9.\-]/g, ""));
  return /^[-\d.]/.test(text) && !Number.isNaN(number) ? number : text.toLowerCase();
}

/** A table of span cells from the shared views. Click a header to sort, Ctrl+C / right click to copy a row. */
export function Table({ title, columns, rows, empty, wrapLast = false, maxHeight, extra, sortable = true }) {
  const [sort, setSort] = useState(null);
  const [selected, setSelected] = useState(-1);
  const shown = useMemo(() => {
    if (!sort || !rows) return rows || [];
    const copy = [...rows];
    copy.sort((a, b) => {
      const x = sortKey(a[sort.col]), y = sortKey(b[sort.col]);
      return (x < y ? -1 : x > y ? 1 : 0) * (sort.desc ? -1 : 1);
    });
    return copy;
  }, [rows, sort]);
  const copyRow = (row) => copyTextRow(row);
  const click = (col) => sortable && setSort(sort && sort.col === col ? (sort.desc ? null : { col, desc: true }) : { col, desc: false });
  const key = (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "c" && shown[selected]) { copyRow(shown[selected]); e.preventDefault(); }
    if (e.key === "ArrowDown") { setSelected(Math.min(selected + 1, shown.length - 1)); e.preventDefault(); }
    if (e.key === "ArrowUp") { setSelected(Math.max(selected - 1, 0)); e.preventDefault(); }
  };
  const style = maxHeight ? `max-height:${maxHeight}` : "";
  return html`<div class="card table-card">
    ${(title || extra) && html`<div class="card-title"><span>${title}</span><span class="grow" />${extra}</div>`}
    <div class="tbl-wrap" style=${style} tabindex="0" onKeyDown=${key}>
      <table class="tbl"><thead><tr>${columns.map((c, i) => html`<th class=${sortable ? "sortable" : ""} onClick=${() => click(i)}>
        ${c}${sort && sort.col === i ? (sort.desc ? " ↓" : " ↑") : ""}</th>`)}</tr></thead>
      <tbody>${shown.length ? shown.map((row, r) => html`<tr class=${r === selected ? "sel" : ""} onClick=${() => setSelected(r)}
          onContextMenu=${(e) => { setSelected(r); showMenu(e, [{ label: t("Copy"), icon: "copy", run: () => copyRow(row) }]); }}>
          ${row.map((cell, i) => html`<td class=${wrapLast && i === row.length - 1 ? "wrap" : ""} title=${plain(cell)}><${Spans} s=${cell} /></td>`)}</tr>`)
        : html`<tr><td class="none" colspan=${columns.length}>${empty || "—"}</td></tr>`}</tbody></table>
    </div></div>`;
}

export async function copyTextRow(row) {
  const text = row.map((cell) => plain(cell)).join("\t");
  await rpc("clipboard_set", { text });
  toast(t("Copied: {text}", { text: text.length > 60 ? text.slice(0, 59) + "…" : text }), "ok", "", 2);
}

// ---- gauges and charts -----------------------------------------------------------------------------

const level = (pct) => (pct >= 85 ? "crit" : pct >= 70 ? "warn" : "ok");

export function Gauge({ label, pct, detail }) {
  return html`<div class="card gauge">
    <div class="top"><span class="label">${label}</span><span class="value">${pct.toFixed(1)}<small>%</small></span></div>
    <div class=${"meter " + level(pct)}><i style=${`width:${Math.max(0, Math.min(100, pct))}%`} /></div>
    <div class="detail" title=${detail}>${detail}</div></div>`;
}

function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function rgba(hex, alpha) {
  const value = hex.replace("#", "");
  const n = parseInt(value.length === 3 ? value.split("").map((c) => c + c).join("") : value, 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${alpha})`;
}

export function Chart({ spec, palette = "accent" }) {
  const box = useRef();
  const plot = useRef(null);
  const [theme, setTheme] = useState(currentTheme());
  useEffect(() => on("theme", (d) => setTheme(d.theme)), []);
  const data = spec.data || [];
  const mirror = spec.mirror;
  const enough = data.length >= 2;

  useEffect(() => {
    if (!enough || !box.current) return;
    const colors = { accent: cssVar("--accent"), good: cssVar("--good"), info: cssVar("--info"), warn: cssVar("--warn") };
    const main = colors[palette] || colors.accent;
    const second = cssVar("--warn");
    const grid = cssVar("--chart-grid");
    const muted = cssVar("--faint");
    const fmt = (v) => formatValue(spec.fmt, v);
    const series = [{}, { stroke: main, width: 1.6, fill: rgba(main, 0.13), points: { show: false } }];
    if (mirror) series.push({ stroke: second, width: 1.4, fill: rgba(second, 0.08), points: { show: false } });
    const opts = {
      width: box.current.clientWidth, height: box.current.clientHeight,
      legend: { show: false }, cursor: { y: false, points: { size: 6 } }, padding: [6, 4, 0, 0],
      scales: { x: { time: false }, y: { range: (u, min, max) => [0, Math.max(spec.max || 0, max * 1.15, spec.fmt === "pct" ? 10 : 1)] } },
      axes: [
        { show: false },
        { stroke: muted, size: 44, gap: 4, font: "11px Inter", grid: { stroke: grid, width: 1 }, ticks: { show: false },
          values: (u, ticks) => ticks.map(fmt), splits: (u, axis, min, max) => [0, max / 2, max].map((v) => Math.round(v * 100) / 100) },
      ],
      series,
    };
    if (spec.alert != null) {
      opts.hooks = { draw: [(u) => {
        const y = u.valToPos(spec.alert, "y", true);
        if (y < u.bbox.top) return;
        const ctx = u.ctx;
        ctx.save(); ctx.strokeStyle = rgba(cssVar("--bad"), 0.55); ctx.setLineDash([4, 4]); ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(u.bbox.left, y); ctx.lineTo(u.bbox.left + u.bbox.width, y); ctx.stroke(); ctx.restore();
      }] };
    }
    plot.current = new uPlot(opts, toData(data, mirror), box.current);
    const resize = new ResizeObserver(() => {
      if (plot.current && box.current) plot.current.setSize({ width: box.current.clientWidth, height: box.current.clientHeight });
    });
    resize.observe(box.current);
    return () => { resize.disconnect(); plot.current && plot.current.destroy(); plot.current = null; };
  }, [enough, theme, !!mirror, spec.fmt, spec.max, spec.alert, palette]);

  useEffect(() => {
    if (plot.current && enough) plot.current.setData(toData(data, mirror));
  }, [data, mirror]);

  const now = data.length ? data[data.length - 1] : null;
  const avg = data.length ? data.reduce((a, b) => a + b, 0) / data.length : null;
  const top = data.length ? Math.max(...data) : null;
  const f = (v) => formatValue(spec.fmt, v);
  return html`<div class="card chart">
    <div class="head"><span class="title" title=${spec.title}>${spec.title}</span>
      ${now != null && html`<span class="now">${f(now)}${mirror && mirror.length ? html`<span class="sub"> / ${f(mirror[mirror.length - 1])}</span>` : ""}</span>`}</div>
    ${now != null && html`<div class="sub">${t("avg")} ${f(avg)} · ${t("max")} ${f(top)}</div>`}
    <div class="plot" ref=${box}>${!enough && html`<div class="note">${spec.note || t("collecting data…")}</div>`}</div>
  </div>`;
}

function toData(data, mirror) {
  const xs = data.map((_, i) => i);
  const out = [xs, data];
  if (mirror) out.push(xs.map((_, i) => mirror[i - (data.length - mirror.length)] ?? null));
  return out;
}

// ---- tooltips: every button (and anything with a title) gets a styled hint ------------------
// Native title tooltips look different on every OS and appear late, so titles are moved to
// data-tip and shown here. Buttons without a title fall back to their own text.

const TIP_TARGETS = "[title],[data-tip],button,.btn,.tab,.nav";

function tipText(el) {
  const title = el.getAttribute("title");
  if (title) { el.setAttribute("data-tip", title); el.removeAttribute("title"); }
  const tip = el.getAttribute("data-tip");
  if (tip) return tip;
  if (el.matches("button,.btn")) return (el.getAttribute("aria-label") || el.textContent || "").replace(/\s+/g, " ").trim();
  return "";
}

export function Tooltip() {
  const [tip, setTip] = useState(null);
  const ref = useRef(null);
  useEffect(() => {
    let timer = 0;
    let target = null;
    const hide = () => { clearTimeout(timer); target = null; setTip(null); };
    const over = (event) => {
      const el = event.target.closest && event.target.closest(TIP_TARGETS);
      if (el === target) return;
      hide();
      if (!el || el.closest(".xterm")) return;
      const text = tipText(el);
      if (!text) return;
      target = el;
      timer = setTimeout(() => {
        if (!target || !document.contains(target)) return;
        setTip({ text, rect: target.getBoundingClientRect() });
      }, 450);
    };
    const out = (event) => { if (target && !target.contains(event.relatedTarget)) hide(); };
    document.addEventListener("mouseover", over, true);
    document.addEventListener("mouseout", out, true);
    for (const name of ["mousedown", "keydown", "wheel", "blur"]) window.addEventListener(name, hide, true);
    document.addEventListener("scroll", hide, true);
    return () => {
      document.removeEventListener("mouseover", over, true);
      document.removeEventListener("mouseout", out, true);
      for (const name of ["mousedown", "keydown", "wheel", "blur"]) window.removeEventListener(name, hide, true);
      document.removeEventListener("scroll", hide, true);
    };
  }, []);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || !tip) return;
    const box = el.getBoundingClientRect();
    const gap = 6;
    let top = tip.rect.bottom + gap;
    if (top + box.height > window.innerHeight - 4) top = tip.rect.top - box.height - gap;
    let left = tip.rect.left + tip.rect.width / 2 - box.width / 2;
    left = Math.max(6, Math.min(left, window.innerWidth - box.width - 6));
    el.style.top = `${Math.max(4, top)}px`;
    el.style.left = `${left}px`;
    el.style.visibility = "visible";
  }, [tip]);
  if (!tip) return null;
  return html`<div ref=${ref} class="tooltip" role="tooltip" style="visibility:hidden">${tip.text}</div>`;
}
