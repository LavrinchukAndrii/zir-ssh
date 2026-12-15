// Files: two panels like Midnight Commander — this computer on the left, the server on the right.
import { html, useEffect, useReducer, useRef, useState } from "./vendor/preact-htm.module.js";
import { humanBytes, on, rpc, t, tn } from "./core.js";
import { Button, Icon, Modal, askText, confirmDialog, dialogOpen, openDialog, showMenu, toast, toastError } from "./ui.js";
import { cardsDialog } from "./dialogs.js";

const UP = "..";
const SEARCH_RESET = 1500; // ms without typing start a new quick search
const KEY_BAR = [
  ["F3", "View", "view"], ["F4", "Edit", "edit"], ["F5", "Copy", "copy"], ["F6", "Move", "move"],
  ["F2", "Rename", "rename"], ["F7", "Folder", "mkdir"], ["F8", "Delete", "delete"], ["F9", "Run as", "run_as"],
];
const LABELS = () => ({ View: t("View"), Edit: t("Edit"), Copy: t("Copy"), Move: t("Move"), Rename: t("Rename"),
  Folder: t("Folder"), Delete: t("Delete"), "Run as": t("Run as") });

const HINTS = () => ({ view: t("Open the file for reading"), edit: t("Open the text file for editing"),
  copy: t("Copy the selected files to the other panel"), move: t("Move the selected files to the other panel"),
  rename: t("Rename the file or folder"), mkdir: t("Create a new folder here"),
  delete: t("Delete the selected files (asks first)"), run_as: t("Open the server files as another user, for example root") });

const sessions = new Map(); // host -> {sid, error, titles, panels: {left, right}, active, redraw}

function newPanel(side) {
  return { side, path: null, entries: [], parent: null, user: "", runAs: null, title: "", remote: false, sep: "/",
    loading: true, error: "", cursor: null, marked: new Set(), sort: "name", reverse: false, query: "", typedAt: 0, seq: 0 };
}

const otherSide = (side) => (side === "left" ? "right" : "left");
const join = (panel, name) => (!panel.path ? name : panel.path.endsWith(panel.sep) ? panel.path + name : panel.path + panel.sep + name);
function basename(panel, path) {
  const trimmed = path.length > 1 && path.endsWith(panel.sep) ? path.slice(0, -1) : path;
  return trimmed.slice(trimmed.lastIndexOf(panel.sep) + 1) || trimmed;
}

function sorted(panel) {
  const key = (e) => (panel.sort === "size" ? e.size : panel.sort === "mtime" ? e.mtime : e.name.toLowerCase());
  const cmp = (a, b) => {
    const x = key(a), y = key(b);
    return (x < y ? -1 : x > y ? 1 : 0) * (panel.reverse ? -1 : 1);
  };
  return [...panel.entries.filter((e) => e.dir).sort(cmp), ...panel.entries.filter((e) => !e.dir).sort(cmp)];
}

function rowsOf(panel) {
  const rows = sorted(panel);
  if (panel.path != null && panel.parent != null) rows.unshift({ name: UP, dir: true, kind: "dir", size: 0, mtime: 0, mode: "", owner: "" });
  return rows;
}

function selectedNames(panel) {
  if (panel.marked.size) return sorted(panel).filter((e) => panel.marked.has(e.name)).map((e) => e.name);
  const entry = cursorEntry(panel);
  return !entry || entry.name === UP || panel.path === "" ? [] : [entry.name];
}

function cursorEntry(panel) {
  const rows = rowsOf(panel);
  return rows.find((e) => e.name === panel.cursor) || rows[0] || null;
}

function when(mtime) {
  if (!mtime) return "";
  const d = new Date(mtime * 1000);
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

function shortSize(size) {
  if (size < 1024) return String(size);
  for (const [limit, unit] of [[1024 ** 4, "T"], [1024 ** 3, "G"], [1024 ** 2, "M"], [1024, "K"]]) {
    if (size >= limit) return (size / limit).toFixed(size / limit < 10 ? 1 : 0) + unit;
  }
  return String(size);
}

function globToRegex(mask) {
  const escaped = mask.replace(/[.+^${}()|\\]/g, "\\$&").replace(/\*/g, ".*").replace(/\?/g, ".");
  return new RegExp(`^${escaped.replace(/\[!/g, "[^")}$`, "i");
}

// ---- the section -------------------------------------------------------------------------------

export function FilesSection({ host, visible }) {
  const [, redraw] = useReducer((n) => n + 1, 0);
  const box = useRef();
  let fm = sessions.get(host);
  if (!fm) {
    fm = { sid: null, error: "", titles: {}, panels: { left: newPanel("left"), right: newPanel("right") }, active: "left", busy: false };
    sessions.set(host, fm);
  }
  fm.redraw = redraw;

  useEffect(() => {
    let alive = true;
    if (fm.sid == null && !fm.opening) {
      fm.opening = true;
      rpc("fs_open", { host }).then((result) => {
        fm.sid = result.sid;
        fm.error = result.error;
        fm.titles = result.titles;
        load(fm, "left", null);
        if (!result.error) load(fm, "right", null);
        if (alive) redraw();
      }).catch((e) => { fm.error = e.message; redraw(); });
    }
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    if (visible) setTimeout(() => focusPanel(box.current, fm.active), 30);
  }, [visible]);

  const keydown = (e) => onKey(e, fm, host, box.current);
  return html`<div class="files" ref=${box} onKeyDown=${keydown}>
    <div class="panels">
      <${Panel} fm=${fm} host=${host} side="left" />
      ${fm.error ? html`<div class="panel"><div class="panel-head"><span class="where">${host}</span></div>
          <div class="panel-error">${fm.error}</div></div>`
        : html`<${Panel} fm=${fm} host=${host} side="right" />`}
    </div>
    <div class="keybar">
      ${KEY_BAR.map(([key, label, op]) => html`<${Button} small kind="ghost" title=${`${HINTS()[op]} (${key})`}
          onClick=${() => { operation(fm, host, op); focusPanel(box.current, fm.active); }}>
        <span class="kbd">${key}</span>${LABELS()[label]}</${Button}>`)}
    </div>
  </div>`;
}

function focusPanel(root, side) {
  const el = root && root.querySelector(`.panel[data-side="${side}"]`);
  if (el && !dialogOpen()) el.focus({ preventScroll: true });
}

async function load(fm, side, path, select = null, keepMarks = false) {
  const panel = fm.panels[side];
  const seq = ++panel.seq;
  panel.loading = true;
  fm.redraw && fm.redraw();
  try {
    const result = await rpc("fs_list", { sid: fm.sid, side, path });
    if (seq !== panel.seq) return;
    const sameFolder = result.path === panel.path;
    Object.assign(panel, { path: result.path, parent: result.parent, entries: result.entries, user: result.user,
      runAs: result.run_as, title: result.title, remote: result.remote, sep: result.sep, error: "" });
    if (!keepMarks || !sameFolder) panel.marked = new Set();
    else panel.marked = new Set([...panel.marked].filter((n) => result.entries.some((e) => e.name === n)));
    const names = new Set(rowsOf(panel).map((e) => e.name));
    if (select && names.has(select)) panel.cursor = select;
    else if (!sameFolder || !names.has(panel.cursor)) panel.cursor = rowsOf(panel)[0]?.name ?? null;
    panel.query = "";
  } catch (e) {
    if (seq !== panel.seq) return;
    if (panel.path == null) panel.error = e.message;
    else toast(e.message, "error", t("Cannot open the folder"), 6);
  } finally {
    if (seq === panel.seq) panel.loading = false;
    fm.redraw && fm.redraw();
  }
}

const reload = (fm, side, select = null) => load(fm, side, fm.panels[side].path, select, true);
function reloadAll(fm) {
  reload(fm, "left");
  if (!fm.error) reload(fm, "right");
}

function goUp(fm, side) {
  const panel = fm.panels[side];
  if (panel.path == null || panel.parent == null) return;
  load(fm, side, panel.parent, panel.path ? basename(panel, panel.path) : null);
}

function openEntry(fm, host, side, entry) {
  const panel = fm.panels[side];
  if (!entry) return;
  if (entry.name === UP) goUp(fm, side);
  else if (entry.dir && panel.path != null) load(fm, side, join(panel, entry.name));
  else view(fm, side, false);
}

// ---- one panel ---------------------------------------------------------------------------------------

function Panel({ fm, host, side }) {
  const panel = fm.panels[side];
  const active = fm.active === side;
  const body = useRef();
  const anchor = useRef(null);
  const [dropping, setDropping] = useState(false);
  const rows = rowsOf(panel);

  useEffect(() => {
    const row = body.current && body.current.querySelector("tr.cur");
    if (row) row.scrollIntoView({ block: "nearest" });
  }, [panel.cursor, panel.path]); // only when the cursor moves: redraws must not undo the user's scrolling

  const activate = () => { if (fm.active !== side) { fm.active = side; fm.redraw(); } };
  const click = (e, entry) => {
    activate();
    if ((e.ctrlKey || e.metaKey) && entry.name !== UP) {
      panel.marked.has(entry.name) ? panel.marked.delete(entry.name) : panel.marked.add(entry.name);
    } else if (e.shiftKey && anchor.current) {
      const names = rows.map((r) => r.name);
      const [a, b] = [names.indexOf(anchor.current), names.indexOf(entry.name)].sort((x, y) => x - y);
      if (a >= 0) names.slice(a, b + 1).filter((n) => n !== UP).forEach((n) => panel.marked.add(n));
    } else {
      anchor.current = entry.name;
    }
    panel.cursor = entry.name;
    panel.query = "";
    fm.redraw();
  };
  const header = (key) => {
    if (panel.sort === key) panel.reverse = !panel.reverse;
    else { panel.sort = key; panel.reverse = key !== "name"; }
    fm.redraw();
  };
  const mark = (key) => (panel.sort === key ? (panel.reverse ? " ↓" : " ↑") : "");

  // drag and drop between the panels: drop copies, Shift+drop moves
  const dragStart = (e, entry) => {
    if (entry.name === UP) { e.preventDefault(); return; }
    if (!panel.marked.has(entry.name)) { panel.marked = new Set(); panel.cursor = entry.name; }
    const names = panel.marked.size ? selectedNames(panel) : [entry.name];
    e.dataTransfer.setData("application/x-zir-files", JSON.stringify({ host, side, names }));
    e.dataTransfer.effectAllowed = "copyMove";
  };
  const dragOver = (e) => {
    if (!e.dataTransfer.types.includes("application/x-zir-files")) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = e.shiftKey ? "move" : "copy";
    if (!dropping) setDropping(true);
  };
  const drop = (e) => {
    setDropping(false);
    const raw = e.dataTransfer.getData("application/x-zir-files");
    if (!raw) return;
    e.preventDefault();
    const data = JSON.parse(raw);
    if (data.host !== host || data.side === side) return;
    const source = fm.panels[data.side];
    source.marked = new Set(data.names);
    fm.active = data.side;
    transfer(fm, data.side, e.shiftKey, panel.path);
  };

  const menu = (e, entry) => {
    click(e, entry);
    const items = [
      { label: t("View"), icon: "eye", key: "F3", run: () => view(fm, side, false) },
      { label: t("Edit"), icon: "edit", key: "F4", run: () => view(fm, side, true) },
      "-",
      { label: t("Copy"), icon: "copy", key: "F5", run: () => transfer(fm, side, false) },
      { label: t("Move"), icon: "move", key: "F6", run: () => transfer(fm, side, true) },
      { label: t("Rename"), icon: "edit", key: "F2", run: () => rename(fm, side) },
      { label: t("New folder"), icon: "folder", key: "F7", run: () => mkdir(fm, side) },
      { label: t("Delete"), icon: "trash", key: "F8", danger: true, run: () => remove(fm, side) },
      "-",
      { label: t("Copy path"), icon: "link", run: () => entry.name !== UP && rpc("clipboard_set", { text: join(panel, entry.name) }) },
      { label: t("Refresh"), icon: "refresh", key: "Ctrl+R", run: () => reload(fm, side) },
    ];
    showMenu(e, items);
  };

  const crumbs = breadcrumbs(panel);
  const rootUser = panel.user === "root";
  return html`<div class=${"panel " + (active ? "active " : "") + (dropping ? "dropping" : "")} tabindex="0" data-side=${side}
      onFocus=${activate} onDragOver=${dragOver} onDragLeave=${() => setDropping(false)} onDrop=${drop}>
    <div class="panel-head">
      <span class="where">${fm.titles[side] || panel.title}</span>
      <div class="crumbs" title=${panel.path || ""}>
        ${panel.path === "" ? html`<span class="c-part">${t("Drives")}</span>` : crumbs.map(([label, path], i) => html`
          ${i > 0 && html`<span class="c-sep">›</span>`}
          <span class="c-part" onClick=${() => load(fm, side, path)}>${label}</span>`)}
      </div>
      ${panel.remote && panel.user && html`<span class=${"who " + (rootUser ? "root" : "")}
          title=${panel.runAs ? t("As user {user}", { user: panel.runAs }) : ""}>${panel.user}@${panel.title}</span>`}
      <${Button} small kind="ghost" icon="search" title=${t("Go to folder") + " (Ctrl+G)"} onClick=${() => goto(fm, side)} />
      <${Button} small kind="ghost" icon="refresh" title=${t("Refresh") + " (Ctrl+R)"} onClick=${() => reload(fm, side)} />
    </div>
    ${panel.error ? html`<div class="panel-error">${panel.error}
        <div style="margin-top:12px"><${Button} icon="refresh" title=${t("Load the folder again")} onClick=${() => load(fm, side, null)}>${t("Try again")}</${Button}></div></div>`
      : html`<div class="tbl-wrap" ref=${body}>
      <table class="tbl"><thead><tr>
        <th class="sortable" onClick=${() => header("name")}>${t("Name")}${mark("name")}</th>
        <th class="sortable num" style="width:72px" onClick=${() => header("size")}>${t("Size")}${mark("size")}</th>
        <th class="sortable" style="width:128px" onClick=${() => header("mtime")}>${t("Modified")}${mark("mtime")}</th>
        ${panel.remote && html`<th style="width:150px">${t("Rights")}</th>`}
      </tr></thead>
      <tbody>${rows.map((entry) => html`<tr key=${entry.name}
          class=${(entry.name === panel.cursor ? "cur " : "") + (panel.marked.has(entry.name) ? "marked" : "")}
          draggable=${entry.name !== UP} onDragStart=${(e) => dragStart(e, entry)}
          onMouseDown=${(e) => e.button === 0 && click(e, entry)} onDblClick=${() => openEntry(fm, host, side, entry)}
          onContextMenu=${(e) => menu(e, entry)}>
        <td><div class=${"fname " + (entry.dir ? "dir " : "") + (entry.exec ? "exec" : "")}>
          <${Icon} name=${entry.name === UP ? "up" : entry.dir ? "folder" : entry.kind === "link" ? "link" : "file"} size=${15} />
          <span class=${entry.name.startsWith(".") && entry.name !== UP ? "faint" : ""}>${entry.name}</span></div></td>
        <td class="num muted">${entry.name === UP ? t("UP") : entry.dir ? t("DIR") : shortSize(entry.size)}</td>
        <td class="muted">${when(entry.mtime)}</td>
        ${panel.remote && html`<td class="muted mono">${entry.mode ? `${entry.mode} ${entry.owner}` : ""}</td>`}
      </tr>`)}</tbody></table></div>`}
    <div class="panel-status">${status(panel)}</div>
  </div>`;
}

function breadcrumbs(panel) {
  const path = panel.path;
  if (!path) return [];
  const sep = panel.sep;
  const out = [];
  if (path.startsWith(sep)) {
    out.push(["/", sep]);
    let acc = "";
    for (const part of path.split(sep).filter(Boolean)) { acc += sep + part; out.push([part, acc]); }
    return out;
  }
  let acc = "";
  path.split(sep).filter(Boolean).forEach((part, i) => {
    acc = i === 0 ? part + sep : acc.endsWith(sep) ? acc + part : acc + sep + part;
    out.push([part, acc]);
  });
  return out;
}

function status(panel) {
  if (panel.loading) return html`<b>${t("Loading…")}</b>`;
  if (panel.query) return html`<b>${t("Search: ")}</b><span class="kbd">${panel.query}</span> <span class="faint">${t("Esc: clear")}</span>`;
  if (panel.marked.size) {
    const size = panel.entries.filter((e) => panel.marked.has(e.name) && !e.dir).reduce((a, e) => a + e.size, 0);
    return html`<span style="color:var(--warn);font-weight:600">${tn("{n} marked", "{n} marked", panel.marked.size)}${size ? ` · ${humanBytes(size)}` : ""}</span>`;
  }
  const folders = panel.entries.filter((e) => e.dir).length;
  const summary = tn("{n} folder", "{n} folders", folders) + ", " + tn("{n} file", "{n} files", panel.entries.length - folders);
  const entry = cursorEntry(panel);
  if (!entry || entry.name === UP) return summary;
  return html`<b>${entry.name}${entry.dir ? "" : ` · ${humanBytes(entry.size)}`}</b><span class="faint">  ${summary}</span>`;
}

// ---- keyboard -------------------------------------------------------------------------------------

function onKey(e, fm, host, root) {
  if (dialogOpen() || e.target.closest("input, textarea")) return;
  const side = fm.active;
  const panel = fm.panels[side];
  const rows = rowsOf(panel);
  const index = Math.max(0, rows.findIndex((r) => r.name === panel.cursor));
  const move = (to) => {
    const target = rows[Math.max(0, Math.min(rows.length - 1, to))];
    if (target) panel.cursor = target.name;
    fm.redraw();
  };
  const mod = e.ctrlKey || e.metaKey;
  const done = () => { e.preventDefault(); e.stopPropagation(); };
  const page = Math.max(5, Math.floor((root.querySelector(".tbl-wrap")?.clientHeight || 400) / 26) - 1);

  const fkeys = { F3: "view", F4: "edit", F5: "copy", F6: "move", F2: "rename", F7: "mkdir", F8: "delete", F9: "run_as", Delete: "delete" };
  if (e.key === "F6" && e.shiftKey) { done(); return operation(fm, host, "rename"); }
  if (fkeys[e.key] && !mod && !e.altKey) { done(); return operation(fm, host, fkeys[e.key]); }

  switch (e.key) {
    case "ArrowDown": done(); panel.query = ""; return move(index + 1);
    case "ArrowUp": done(); panel.query = ""; return move(index - 1);
    case "PageDown": done(); return move(index + page);
    case "PageUp": done(); return move(index - page);
    case "Home": done(); return move(0);
    case "End": done(); return move(rows.length - 1);
    case "Enter": done(); return openEntry(fm, host, side, cursorEntry(panel));
    case "ArrowLeft": if (mod) return; done(); return goUp(fm, side);
    case "ArrowRight": {
      if (mod) return;
      done();
      const entry = cursorEntry(panel);
      if (entry && entry.dir) openEntry(fm, host, side, entry);
      return;
    }
    case "Backspace":
      done();
      if (panel.query) { panel.query = panel.query.slice(0, -1); panel.typedAt = Date.now(); jump(panel); fm.redraw(); }
      else goUp(fm, side);
      return;
    case "Tab":
      if (mod) return;
      done();
      if (!fm.error) { fm.active = otherSide(side); focusPanel(root, fm.active); fm.redraw(); }
      return;
    case "Escape":
      if (panel.query) { done(); panel.query = ""; fm.redraw(); }
      else if (panel.marked.size) { done(); panel.marked = new Set(); fm.redraw(); }
      return;
    case "Insert": case " ": {
      done();
      const entry = cursorEntry(panel);
      if (entry && entry.name !== UP && panel.path !== "") {
        panel.marked.has(entry.name) ? panel.marked.delete(entry.name) : panel.marked.add(entry.name);
      }
      return move(index + 1);
    }
    case "+": done(); return mask(fm, side, true);
    case "-": done(); return mask(fm, side, false);
    case "*": {
      done();
      const files = panel.entries.filter((x) => !x.dir).map((x) => x.name);
      panel.marked = new Set([...files.filter((n) => !panel.marked.has(n)), ...[...panel.marked].filter((n) => !files.includes(n))]);
      return fm.redraw();
    }
  }
  if (mod && !e.shiftKey && (e.key === "r" || e.key === "R")) { done(); return reload(fm, side); }
  if (mod && !e.shiftKey && (e.key === "g" || e.key === "G")) { done(); return goto(fm, side); }
  if (mod && (e.key === "a" || e.key === "A")) {
    done();
    panel.marked = new Set(panel.entries.filter((x) => !x.dir).map((x) => x.name));
    return fm.redraw();
  }
  if (!mod && !e.altKey && e.key.length === 1 && /[\p{L}\p{N}._~@#]/u.test(e.key)) {
    done();
    const now = Date.now();
    if (now - panel.typedAt > SEARCH_RESET) panel.query = "";
    panel.typedAt = now;
    panel.query += e.key;
    if (!jump(panel)) panel.query = panel.query.slice(0, -1);
    fm.redraw();
  }
}

function jump(panel) {
  const needle = panel.query.toLowerCase();
  if (!needle) return true;
  const rows = rowsOf(panel).filter((r) => r.name !== UP);
  for (const test of [(n) => n.startsWith(needle), (n) => n.includes(needle)]) {
    const found = rows.find((r) => test(r.name.toLowerCase()));
    if (found) { panel.cursor = found.name; return true; }
  }
  return false;
}

// ---- operations ---------------------------------------------------------------------------------------

function operation(fm, host, op) {
  if (fm.sid == null) return;
  const side = fm.active;
  const run = {
    view: () => view(fm, side, false), edit: () => view(fm, side, true),
    copy: () => transfer(fm, side, false), move: () => transfer(fm, side, true),
    rename: () => rename(fm, side), mkdir: () => mkdir(fm, side), delete: () => remove(fm, side),
    run_as: () => runAs(fm, host),
  }[op];
  if (run) Promise.resolve(run()).catch((e) => toastError(e, t("Files")));
}

async function mask(fm, side, select) {
  const panel = fm.panels[side];
  const value = await askText(select ? t("Select files") : t("Unselect files"), t("Mask, e.g. *.log or *.jpg,*.png:"), "*", t("OK"));
  if (value == null) return;
  const masks = value.split(",").map((m) => m.trim()).filter(Boolean).map(globToRegex);
  if (!masks.length) masks.push(/.*/);
  for (const entry of panel.entries) {
    if (entry.dir || !masks.some((m) => m.test(entry.name))) continue;
    select ? panel.marked.add(entry.name) : panel.marked.delete(entry.name);
  }
  fm.redraw();
}

async function goto(fm, side) {
  const panel = fm.panels[side];
  const path = await askText(t("Go to folder"), t("Path:"), panel.path || "", t("Open"));
  if (path && path.trim()) load(fm, side, path.trim());
}

async function view(fm, side, edit) {
  const panel = fm.panels[side];
  const entry = cursorEntry(panel);
  if (!entry || panel.path == null) return;
  if (entry.name === UP || entry.dir) return openEntry(fm, null, side, entry);
  if (entry.kind === "other") throw new Error(t("“{name}” is not a regular file", { name: entry.name }));
  let file;
  try {
    file = await rpc("fs_read", { sid: fm.sid, side, folder: panel.path, name: entry.name, size: entry.size, edit });
  } catch (e) {
    toastError(e, edit ? t("Files") : t("Cannot read the file"));
    return;
  }
  const save = edit ? async (text) => {
    await rpc("fs_write", { sid: fm.sid, side, path: file.path, text });
    reload(fm, side, entry.name);
  } : null;
  await openDialog((close) => html`<${Viewer} file=${file} save=${save} close=${close} />`);
}

function Viewer({ file, save, close }) {
  const [text, setText] = useState(file.text);
  const [state, setState] = useState({ level: "", text: "" });
  const [warned, setWarned] = useState(false);
  const area = useRef();
  const saved = useRef(file.text);
  const dirty = save && text !== saved.current;
  const hint = save ? t("Ctrl+S: save · Esc: close") : t("Esc / F3: close");
  useEffect(() => {
    if (!area.current) return;
    area.current.focus();
    area.current.setSelectionRange(0, 0);
    area.current.scrollTop = 0;
  }, []);
  const doSave = async () => {
    setState({ level: "", text: t("Saving…") });
    try {
      await save(text);
      saved.current = text;
      setState({ level: "ok", text: t("Saved") });
    } catch (e) {
      setState({ level: "error", text: t("Not saved: {error}", { error: e.message }) });
    }
  };
  const leave = () => {
    if (dirty && !warned) {
      setWarned(true);
      setState({ level: "warn", text: t("There are unsaved changes: Ctrl+S saves, Esc again closes without saving") });
      return;
    }
    close(null);
  };
  const onKey = (e) => {
    if (save && (e.ctrlKey || e.metaKey) && (e.key === "s" || e.key === "S")) { e.preventDefault(); doSave(); return true; }
    if (e.key === "Escape" || (!save && e.key === "F3")) { e.preventDefault(); e.stopPropagation(); leave(); return true; }
    if (e.key === "Tab" && save) {
      e.preventDefault();
      const el = area.current;
      const start = el.selectionStart;
      el.setRangeText("\t", start, el.selectionEnd, "end");
      setText(el.value);
      return true;
    }
    return false;
  };
  return html`<${Modal} title=${(save ? t("Editing") + ": " : "") + file.title} size="huge" close=${leave} onKey=${onKey} sticky
      footer=${html`<div class="left"><span class=${"status-line " + state.level}>${state.text || [file.note, hint].filter(Boolean).join(" · ")}</span></div>
        ${save && html`<${Button} kind="primary" icon="check" title=${t("Save the changes to the file")} onClick=${doSave} disabled=${!dirty}>${t("Save")}</${Button}>`}
        <${Button} title=${t("Close the viewer (Esc)")} onClick=${leave}>${t("Close")}</${Button}>`}>
    <textarea class="viewer code" ref=${area} readonly=${!save} spellcheck="false" value=${text}
      onInput=${(e) => { setText(e.target.value); setWarned(false); }} />
  </${Modal}>`;
}

async function transfer(fm, side, move, destination = null) {
  const source = fm.panels[side];
  const target = fm.panels[otherSide(side)];
  if (fm.error || target.path == null || source.path == null) throw new Error(t("The other panel is not ready"));
  const names = selectedNames(source);
  if (!names.length) return;
  const what = names.length === 1 ? `“${names[0]}”` : tn("{n} item", "{n} items", names.length);
  const verb = move ? t("Move") : t("Copy");
  if (destination == null) {
    const prompt = (move ? t("Move {what} to:", { what }) : t("Copy {what} to:", { what }))
      + "  " + (target.remote ? `(${target.title})` : `(${t("this computer")})`);
    destination = await askText(verb, prompt, target.path, verb);
    if (destination == null) return;
    destination = destination.trim() || target.path;
  }
  let result;
  try {
    result = await rpc("fs_transfer", { sid: fm.sid, side, folder: source.path, names, destination, move });
  } catch (e) {
    toastError(e, t("Files"));
    reload(fm, side);  // part of it may have been copied or moved already: show both folders as they are now
    reload(fm, otherSide(side));
    return;
  }
  if (result.ok) source.marked = new Set();
  reload(fm, side);
  load(fm, otherSide(side), target.path, destination === target.path ? names[0] : null, true);
  toast(result.text, result.level === "info" && result.ok ? "ok" : result.level, result.title || "", result.ok ? 4 : 10);
}

async function rename(fm, side) {
  const panel = fm.panels[side];
  const entry = cursorEntry(panel);
  if (!entry || entry.name === UP || panel.path === "") return;
  const dot = entry.dir ? -1 : entry.name.lastIndexOf(".");
  const end = dot > 0 ? dot : entry.name.length;
  const name = await askText(t("Rename"), t("New name for “{name}”:", { name: entry.name }), entry.name, t("Rename"), [0, end]);
  if (!name || name === entry.name) return;
  try {
    const renamed = await rpc("fs_rename", { sid: fm.sid, side, folder: panel.path, old: entry.name, new: name });
    panel.marked.delete(entry.name);
    reload(fm, side, renamed);
  } catch (e) {
    toastError(e, t("Cannot rename"));
    reload(fm, side, entry.name);
  }
}

async function mkdir(fm, side) {
  const panel = fm.panels[side];
  if (panel.path == null || panel.path === "") return;
  const name = await askText(t("New folder"), t("Folder name (a/b/c creates nested folders):"), "", t("Create"));
  if (!name) return;
  try {
    const first = await rpc("fs_mkdir", { sid: fm.sid, side, folder: panel.path, name });
    reload(fm, side, first);
  } catch (e) {
    toastError(e, t("Cannot create the folder"));
    reload(fm, side);  // a/b/c may have stopped half way: show the folders that were made
  }
}

async function remove(fm, side) {
  const panel = fm.panels[side];
  const names = selectedNames(panel);
  if (!names.length || panel.path == null) return;
  const dirs = new Set(panel.entries.filter((e) => e.dir).map((e) => e.name));
  const listed = names.slice(0, 8).map((n) => (dirs.has(n) ? "/" : " ") + n);
  if (names.length > listed.length) listed.push(tn("…and {n} more", "…and {n} more", names.length - listed.length));
  const lines = [...listed, ""];
  if (names.some((n) => dirs.has(n))) lines.push(t("Folders are deleted with everything inside."));
  lines.push(panel.remote ? `${panel.title}: ${panel.path}` : panel.path);
  if (panel.runAs) lines.push(t("As user {user}", { user: panel.runAs }));
  const ok = await confirmDialog(tn("Delete {n} item?", "Delete {n} items?", names.length), lines.join("\n"), t("Delete"));
  if (!ok) return;
  const rows = rowsOf(panel).map((e) => e.name);
  const index = rows.indexOf(panel.cursor);
  const rest = index >= 0 ? [...rows.slice(index), ...rows.slice(0, index).reverse()].filter((n) => !names.includes(n)) : [];
  panel.loading = true;
  fm.redraw();
  try {
    const text = await rpc("fs_delete", { sid: fm.sid, side, folder: panel.path, names });
    toast(text, "ok", "", 3);
  } catch (e) {
    toastError(e, t("Cannot delete"));
  }
  names.forEach((n) => panel.marked.delete(n));
  reload(fm, side, rest[0] || null);
}

async function runAs(fm, host) {
  if (fm.error) throw new Error(fm.error);
  const panel = fm.panels.right;
  const [{ login, current }, { cards }] = await Promise.all([rpc("fs_login", { sid: fm.sid }), rpc("cards")]);
  const choice = await openDialog((close) => html`<${Modal} title=${t("Open the server files as another user")} close=${close}>
    <div class="list">
      <div class=${"item " + (!current ? "sel" : "")} onClick=${() => close({ card: null })}>
        <${Icon} name="user" /><span class="grow">← ${t("Back to the SSH user")}</span><span class="meta">${login}</span></div>
      ${cards.map((card) => html`<div class=${"item " + (current && current === (card.login || "root") ? "sel" : "")} onClick=${() => close({ card })}>
        <${Icon} name="key" /><span class="grow">${card.name}</span><span class="meta">${card.login || "root"}</span></div>`)}
      <div class="item" onClick=${() => close({ manage: true })}><${Icon} name="settings" /><i class="grow">${t("Manage identity cards…")}</i></div>
    </div>
    <div class="note">${t("The card's login is the user (root if it is empty), its password is given to su. Changes are then made with that user's rights.")}</div>
  </${Modal}>`);
  if (!choice) return;
  if (choice.manage) { await cardsDialog(); return; }
  const user = choice.card ? choice.card.login.trim() || "root" : null;
  if (user) toast(t("Switching to {user}…", { user }), "info", "", 2);
  panel.loading = true;
  fm.redraw();
  try {
    const result = await rpc("fs_run_as", { sid: fm.sid, card_id: choice.card ? choice.card.id : null, path: panel.path || "" });
    await load(fm, "right", result.path);
  } catch (e) {
    panel.loading = false;
    fm.redraw();
    toastError(e);
  }
}

/** A host's tab was closed: forget its panels. */
export function redrawFiles(host) { // self test: a redraw must keep the user's scrolling
  const fm = sessions.get(host);
  if (fm && fm.redraw) fm.redraw();
}

export function closeFiles(host) {
  const fm = sessions.get(host);
  if (fm && fm.sid != null) rpc("fs_close", { sid: fm.sid }).catch(() => {});
  sessions.delete(host);
}

// ---- copying: progress and "overwrite?" -----------------------------------------------------------

const transfers = new Map(); // op -> progress state

on("xfer", (m) => {
  if (m.stage === "begin") {
    const state = { op: m.op, title: m.title, total: 0, files: 0, done: 0, name: "", speed: 0, phase: t("Preparing…"), stopping: false, listeners: new Set() };
    transfers.set(m.op, state);
    openDialog((close) => { state.close = close; return html`<${Progress} state=${state} />`; });
    return;
  }
  const state = transfers.get(m.op);
  if (!state) return;
  if (m.stage === "start") Object.assign(state, { total: m.total, files: m.files, phase: "" });
  else if (m.stage === "progress") Object.assign(state, { done: m.done, name: m.name, speed: m.speed });
  else if (m.stage === "phase") state.phase = m.text;
  else if (m.stage === "end") {
    transfers.delete(m.op);
    if (state.close) state.close(null);
    return;
  }
  state.listeners.forEach((fn) => fn());
});

on("ask_overwrite", async (m) => {
  const answer = await openDialog((close) => html`<${Overwrite} ask=${m} close=${close} />`);
  rpc("answer", { qid: m.qid, answer: answer || "cancel" }).catch(() => {});
  if (!answer || answer === "cancel") rpc("cancel", { op: m.op }).catch(() => {});
});

function Progress({ state }) {
  const [, redraw] = useReducer((n) => n + 1, 0);
  useEffect(() => { state.listeners.add(redraw); return () => state.listeners.delete(redraw); }, []);
  const stop = () => {
    if (state.stopping) return;
    state.stopping = true;
    rpc("cancel", { op: state.op }).catch(() => {});
    redraw();
  };
  const pct = state.total ? Math.min(100, (state.done / state.total) * 100) : 0;
  const eta = state.speed > 0 && state.total ? Math.max(0, (state.total - state.done) / state.speed) : null;
  const clock = (s) => (s >= 3600 ? `${Math.floor(s / 3600)}:` : "") + `${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  const onKey = (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); stop(); return true; } return false; };
  return html`<${Modal} title=${state.title} close=${stop} onKey=${onKey} sticky
      footer=${html`<${Button} kind="danger" title=${t("Stop copying or moving")} onClick=${stop} disabled=${state.stopping}>${t("Stop")}</${Button}>`}>
    <div class="mono" style="min-height:18px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">
      ${state.stopping ? html`<b style="color:var(--warn)">${t("Stopping…")}</b>` : state.phase || state.name}</div>
    <div class="progress"><i style=${`width:${pct}%`} /></div>
    <div class="row small muted">
      <span>${humanBytes(state.done)} / ${humanBytes(state.total)}${state.files ? " · " + tn("{n} file", "{n} files", state.files) : ""}</span>
      <span class="grow" />
      ${state.speed > 0 && html`<span>${humanBytes(state.speed)}/s</span>`}
      ${eta != null && html`<span>${t("left")} ${clock(eta)}</span>`}
    </div>
  </${Modal}>`;
}

const OVERWRITE_HINTS = () => ({ yes: t("Replace this file"), no: t("Keep the existing file and skip this one"),
  all: t("Replace this and every following file"), newer: t("Replace only files that are older than the copied ones"),
  none: t("Skip this and every following file that already exists") });
const OVERWRITE_ANSWERS = [["yes", "Overwrite", "y"], ["no", "Skip", "n"], ["all", "Overwrite all", "a"], ["newer", "All older ones", "o"], ["none", "Skip all", "s"]];

function Overwrite({ ask, close }) {
  const labels = { Overwrite: t("Overwrite"), Skip: t("Skip"), "Overwrite all": t("Overwrite all"), "All older ones": t("All older ones"), "Skip all": t("Skip all") };
  const onKey = (e) => {
    const found = OVERWRITE_ANSWERS.find(([, , key]) => key === e.key.toLowerCase());
    if (found && !e.ctrlKey && !e.metaKey) { e.preventDefault(); close(found[0]); return true; }
    return false;
  };
  const newer = ask.new.newer;
  return html`<${Modal} title=${t("The file already exists")} close=${close} cancelValue="cancel" onKey=${onKey} size="wide" sticky
      footer=${html`<${Button} kind="danger" title=${t("Cancel the whole operation (Esc)")} onClick=${() => close("cancel")}>${t("Cancel")}</${Button}>`}>
    <div class="row"><b class="mono grow" style="word-break:break-all">${ask.name}</b>
      <span class="muted small">${t("{number} of {total}", { number: ask.number, total: ask.total })}</span></div>
    <div class="muted small mono">→ ${ask.target}</div>
    <div class="kv-grid">
      <span class="k">${t("New:")}</span><span>${ask.new.size} · <span class=${newer ? "g" : ""}>${ask.new.when}</span></span>
      <span class="k">${t("Existing:")}</span><span>${ask.old.size} · <span class=${newer ? "" : "g"}>${ask.old.when}</span></span>
    </div>
    <div class="row" style="flex-wrap:wrap">
      ${OVERWRITE_ANSWERS.map(([answer, label, key], i) => html`<${Button} kind=${i === 0 ? "primary" : ""} title=${`${OVERWRITE_HINTS()[answer]} (${key})`} onClick=${() => close(answer)}>
        <span class="kbd">${key}</span> ${labels[label]}</${Button}>`)}
    </div>
  </${Modal}>`;
}
