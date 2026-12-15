// Dialogs: SSH key, database access, servers, identity cards, snippets, terminal menu, settings, help, palette.
import { html, useEffect, useMemo, useRef, useState } from "./vendor/preact-htm.module.js";
import { applyTheme, emit, isMac, rpc, store, t } from "./core.js";
import { Button, Icon, Modal, confirmDialog, openDialog, toast, toastError } from "./ui.js";
import { closeScope, closeSession, newSession, scopeSessions } from "./terminal.js";
import { closeFiles } from "./files.js";

const status = (state) => state && state.text ? html`<div class=${"status-line " + (state.level || "")}>${state.text}</div>` : html`<div class="status-line" />`;
const hostLabel = (name) => ((store.get().hosts || []).find((h) => h.name === name) || { label: name }).label;

/** The tabs changed on the Python side (a host added or removed): show the new state. */
export function applyTabs(result) {
  const patch = {};
  if (result.hosts) patch.hosts = result.hosts;
  if (result.open) patch.open = result.open;
  if (result.active) patch.active = result.active;
  store.set(patch);
}

// ---- add the SSH key with the password, once ---------------------------------------------------------

export async function addKeyDialog(name) {
  let info;
  try { info = await rpc("host_info", { name }); } catch (e) { toastError(e); return; }
  return openDialog((close) => html`<${AddKey} info=${info} close=${close} />`);
}

function AddKey({ info, close }) {
  const [password, setPassword] = useState("");
  const [state, setState] = useState(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e && e.preventDefault();
    if (!password) { setState({ level: "error", text: t("Type the password, or press Esc to skip.") }); return; }
    setBusy(true);
    setState({ text: t("Connecting to {target}…", { target: info.target }) });
    try {
      const message = await rpc("install_key", { name: info.name, password });
      toast(message, "ok", info.label, 6);
      close(true);
    } catch (err) {
      setState({ level: "error", text: err.message });
      setBusy(false);
    }
  };
  return html`<${Modal} title=${t("Add SSH key")} close=${close}
      footer=${html`<${Button} title=${t("Continue without adding the key")} onClick=${() => close(false)}>${t("Skip")}</${Button}>
        <${Button} kind="primary" icon="key" onClick=${submit} disabled=${busy}>${t("Add key")}</${Button}>`}>
    <div><b>${t("Connect ")}</b><b class="c">${info.target}</b></div>
    <div class="lead">${t("The server does not accept your SSH key yet. Enter its password once: Zir SSH will add ")}<b>${info.hint}</b>${t(" to ~/.ssh/authorized_keys there, and from then on log in without a password.")}</div>
    <div class="muted small">${t("The password is used for this one login and is not saved.")}</div>
    <form onSubmit=${submit}><input class="input" type="password" autofocus placeholder=${t("password for {target}", { target: info.target })}
      value=${password} onInput=${(e) => setPassword(e.target.value)} /></form>
    ${status(state)}
  </${Modal}>`;
}

// ---- database access ------------------------------------------------------------------------------------

export function dbAccessDialog(name) {
  return openDialog((close) => html`<${DbAccess} name=${name} close=${close} />`);
}

function DbAccess({ name, close }) {
  const [user, setUser] = useState("root");
  const [password, setPassword] = useState("");
  const [state, setState] = useState(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e && e.preventDefault();
    if (!user.trim() || !password) { setState({ level: "error", text: t("Enter the user and the password.") }); return; }
    setBusy(true);
    setState({ text: t("Checking…") });
    try {
      const message = await rpc("db_access", { name, user: user.trim(), password });
      toast(message, "ok", hostLabel(name), 6);
      close(true);
    } catch (err) {
      setState({ level: "error", text: err.message });
      setBusy(false);
    }
  };
  return html`<${Modal} title=${t("Database access on {host}", { host: hostLabel(name) })} close=${close}
      footer=${html`<${Button} onClick=${() => close(false)}>${t("Cancel")}</${Button}>
        <${Button} kind="primary" onClick=${submit} disabled=${busy}>${t("Check and save")}</${Button}>`}>
    <div class="lead">${t("MySQL / MariaDB asks for a password. Enter it once: Zir SSH checks it and saves it to ~/.my.cnf on the server (only readable by that user), the standard place the mysql client reads it from. Zir SSH itself does not store it.")}</div>
    <div class="muted small">${t("Zir SSH only reads statistics (SHOW STATUS, PROCESSLIST); a read-only user is enough.")}</div>
    <form onSubmit=${submit} class="form-grid">
      <label>${t("DB user")}</label><input class="input" value=${user} onInput=${(e) => setUser(e.target.value)} />
      <label>${t("Password")}</label><input class="input" type="password" autofocus value=${password} onInput=${(e) => setPassword(e.target.value)} />
      <button type="submit" hidden />
    </form>
    ${status(state)}
  </${Modal}>`;
}

// ---- servers: add, remove ------------------------------------------------------------------------------------

export async function removeHostDialog(name) {
  let info;
  try { info = await rpc("host_info", { name }); } catch (e) { toastError(e); return; }
  const body = `${info.target}\n\n` + (info.in_config
    ? t("It is removed from hosts.toml and its tab closes. Nothing changes on the server itself.")
    : t("This server is not in hosts.toml (opened from the command line): it is only closed now."));
  if (!(await confirmDialog(t("Remove server {name}?", { name: info.label }), body, t("Remove")))) return;
  try {
    const result = await rpc("remove_host", { name });
    closeScope(name);
    closeFiles(name);
    applyTabs(result);
  } catch (e) { toastError(e); }
}

export async function addHostDialog() {
  let aliases = [];
  try { aliases = await rpc("aliases"); } catch (e) { /* no ssh config */ }
  return openDialog((close) => html`<${AddHost} aliases=${aliases} close=${close} />`);
}

function AddHost({ aliases, close }) {
  const [form, setForm] = useState({ address: "", port: "", name: "", title: "", identity: "" });
  const [nameTouched, setNameTouched] = useState(false);
  const [state, setState] = useState({ level: "", text: t("Password-only server? Add it anyway: Zir SSH asks for the password once and installs your key.") });
  const [busy, setBusy] = useState(false);
  const set = (key) => (e) => {
    const value = e.target.value;
    setForm((f) => ({ ...f, [key]: value }));
    if (key === "name") setNameTouched(true);
    if (key === "address" && !nameTouched) {
      rpc("suggest_name", { address: value }).then((name) => setForm((f) => (f.address === value ? { ...f, name } : f))).catch(() => {});
    }
  };
  const pickAlias = (e) => {
    const alias = e.target.value;
    if (!alias) return;
    setForm((f) => ({ ...f, address: alias, name: nameTouched ? f.name : alias }));
  };
  const check = async () => {
    setBusy(true);
    setState({ text: t("Connecting to {target}…", { target: form.address }) });
    try { setState(await rpc("check_host", { form })); } catch (e) { setState({ level: "error", text: e.message }); }
    finally { setBusy(false); }
  };
  const add = async (e) => {
    e && e.preventDefault();
    try {
      const result = await rpc("add_host", { form });
      store.set({ hosts: result.hosts });
      emit("open_tab", { tab: result.name });
      close(result.name);
    } catch (err) { setState({ level: "error", text: err.message }); }
  };
  return html`<${Modal} title=${t("New server")} close=${close} size="wide"
      footer=${html`<div class="left"><${Button} icon="refresh" title=${t("Try to connect with these settings")} onClick=${check} disabled=${busy || !form.address.trim()}>${t("Check connection")}</${Button}></div>
        <${Button} onClick=${() => close(null)}>${t("Cancel")}</${Button}>
        <${Button} kind="primary" icon="plus" onClick=${add} disabled=${!form.address.trim()}>${t("Add")}</${Button}>`}>
    <form onSubmit=${add} class="form-grid">
      ${aliases.length > 0 && html`<label>${t("From ~/.ssh/config")}</label>
        <select class="input" onChange=${pickAlias}><option value="">${t("pick an alias (optional)")}</option>
          ${aliases.map((a) => html`<option value=${a.name}>${a.name}  ·  ${a.detail}</option>`)}</select>`}
      <label>${t("Address")}</label>
      <div class="row"><input class="input grow mono" autofocus placeholder="root@203.0.113.10" value=${form.address} onInput=${set("address")} />
        <input class="input mono" style="width:80px" placeholder="22" inputmode="numeric" value=${form.port} onInput=${set("port")} /></div>
      <label>${t("Name (no spaces)")}</label><input class="input mono" placeholder="shop-1" value=${form.name} onInput=${set("name")} />
      <label>${t("Human name")}</label><input class="input" placeholder=${t("e.g. Shop (production)")} value=${form.title} onInput=${set("title")} />
      <label>${t("SSH key (optional)")}</label><input class="input mono" placeholder="~/.ssh/id_ed25519" value=${form.identity} onInput=${set("identity")} />
      <button type="submit" hidden />
    </form>
    ${status(state)}
  </${Modal}>`;
}

// ---- a filterable list (cards, snippets, palette) ---------------------------------------------------------

function PickList({ title, groups, empty, hint, onPick, close, footer, placeholder, wide, extraKey }) {
  const [filter, setFilter] = useState("");
  const [index, setIndex] = useState(0);
  const listRef = useRef();
  const needle = filter.trim().toLowerCase();
  const shown = useMemo(() => groups.map((g) => ({ ...g, items: g.items.filter((item) => !needle || item.search.toLowerCase().includes(needle)) }))
    .filter((g) => g.items.length), [groups, needle]);
  const flat = shown.flatMap((g) => g.items);
  useEffect(() => setIndex(0), [needle]);
  useEffect(() => {
    const el = listRef.current && listRef.current.querySelector(".item.sel");
    if (el) el.scrollIntoView({ block: "nearest" });
  }, [index, needle]);
  const onKey = (e) => {
    if (extraKey && extraKey(e) === true) return true;
    if (e.key === "ArrowDown") { e.preventDefault(); setIndex(Math.min(index + 1, flat.length - 1)); return true; }
    if (e.key === "ArrowUp") { e.preventDefault(); setIndex(Math.max(index - 1, 0)); return true; }
    if (e.key === "Enter" && flat[index]) { e.preventDefault(); onPick(flat[index]); return true; }
    return false;
  };
  let position = -1;
  return html`<${Modal} title=${title} close=${close} onKey=${onKey} size=${wide ? "wide" : ""} footer=${footer}>
    <input class="input" autofocus placeholder=${placeholder || t("filter…")} value=${filter} onInput=${(e) => setFilter(e.target.value)} />
    <div class="list" ref=${listRef} style="max-height:50vh">
      ${shown.map((g) => html`${g.title && html`<div class="group">${g.title}</div>`}
        ${g.items.map((item) => { position += 1; const mine = position; return html`<div class=${"item " + (mine === index ? "sel" : "")}
            onMouseEnter=${() => setIndex(mine)} onClick=${() => onPick(item)}>
          ${item.icon && html`<${Icon} name=${item.icon} />`}
          <div class="grow">${item.label}${item.sub && html`<div class="cmd">${item.sub}</div>`}</div>
          ${item.meta && html`<span class="meta">${item.meta}</span>`}</div>`; })}`)}
      ${!flat.length && html`<div class="item muted"><i>${needle ? t("Nothing matches the filter.") : empty}</i></div>`}
    </div>
    ${hint && html`<div class="muted small">${hint}</div>`}
  </${Modal}>`;
}

const refocus = (session) => setTimeout(() => session && session.term && session.term.focus(), 30);

// ---- the terminal's helpers ------------------------------------------------------------------------------------

export async function pickCard(session) {
  let data;
  try { data = await rpc("cards"); } catch (e) { toastError(e); return; }
  const groups = [{ items: data.cards.map((c) => ({ id: c.id, label: c.name, meta: c.login || "root", icon: "key", search: `${c.name} ${c.login}` })) }];
  const choice = await openDialog((close) => html`<${PickList} title=${"🔑 " + t("Insert a password…").replace("…", "")} groups=${groups} close=${close}
      empty=${data.error || t("No identity cards yet.")} hint=${t("Enter: type the password and press Enter · Esc: close")}
      onPick=${(item) => close(item)} extraKey=${(e) => { if (e.key === "F6") { e.preventDefault(); close("manage"); return true; } return false; }}
      footer=${html`<div class="left"><${Button} small kind="ghost" icon="settings" onClick=${() => close("manage")}>${t("Manage identity cards… (F6)")}</${Button}></div>`} />`);
  if (choice === "manage") { await cardsDialog(); return pickCard(session); }
  if (choice && session.id != null && session.running) {
    try { await rpc("term_secret", { id: session.id, card_id: choice.id }); } catch (e) { toastError(e); }
  }
  refocus(session);
}

export async function pickSnippet(session) {
  const host = session.scope === "local" ? null : session.scope;
  let view;
  try { view = await rpc("snippets", { host }); } catch (e) { toastError(e); return; }
  const groups = view.groups.map((g) => ({ title: g.title, items: g.items.map((item) => ({
    label: html`<b>${item.title}</b>`, sub: "$ " + item.command, command: item.command, search: `${item.title}\n${item.command}\n${g.title}` })) }));
  const choice = await openDialog((close) => html`<${PickList} title=${"📋 " + t("Insert a snippet…").replace("…", "")} groups=${groups} close=${close} wide
      empty=${t("No snippets yet. Add your own below, or press “Check server” in the Snippets section.")}
      hint=${t("Enter: type the command (without running it) · ↑↓: choose · Esc: close")} onPick=${(item) => close(item)}
      footer=${html`<div class="left"><${Button} small kind="ghost" icon="edit" onClick=${() => close("manage")}>${t("Manage my snippets…")}</${Button}></div>`} />`);
  if (choice === "manage") { await mySnippetsDialog(host); return pickSnippet(session); }
  if (choice) session.paste(choice.command);
  refocus(session);
}

const MENU_ITEMS = [
  ["snippets", "s", "Insert a snippet…"], ["passwords", "p", "Insert a password…"],
  ["new", "n", "New terminal session"], ["close", "w", "Close this terminal session"],
  ["section-1", "←", "Previous section of the host"], ["section+1", "→", "Next section of the host"],
  ["tab-1", "[", "Previous server tab"], ["tab+1", "]", "Next server tab"],
  ["switch", "k", "Find a server…"], ["send", "Ctrl+]", "Send Ctrl+] to the terminal"],
];
const MENU_LABELS = () => ({
  "Insert a snippet…": t("Insert a snippet…"), "Insert a password…": t("Insert a password…"),
  "New terminal session": t("New terminal session"), "Close this terminal session": t("Close this terminal session"),
  "Previous section of the host": t("Previous section of the host"), "Next section of the host": t("Next section of the host"),
  "Previous server tab": t("Previous server tab"), "Next server tab": t("Next server tab"),
  "Find a server…": t("Find a server…"), "Send Ctrl+] to the terminal": t("Send Ctrl+] to the terminal"),
});

export async function terminalMenu(session) {
  const local = session.scope === "local";
  const items = MENU_ITEMS.filter(([id]) => !(local && id.startsWith("section")));
  const keyOf = { ArrowLeft: "←", ArrowRight: "→" };
  const choice = await openDialog((close) => {
    const onKey = (e) => {
      const key = e.ctrlKey && (e.key === "]" || e.code === "BracketRight") ? "Ctrl+]" : keyOf[e.key] || e.key.toLowerCase();
      const found = items.find(([, k]) => k === key);
      if (found) { e.preventDefault(); close(found[0]); return true; }
      return false;
    };
    const labels = MENU_LABELS();
    return html`<${Modal} title=${t("Zir SSH menu")} close=${close} onKey=${onKey}>
      <div class="list">${items.map(([id, key, label]) => html`<div class="item" onClick=${() => close(id)}>
        <span class="kbd" style="min-width:46px;text-align:center">${key}</span><span class="grow">${labels[label]}</span></div>`)}</div>
      <div class="muted small">${t("Press the key or choose with Enter · Esc: back to the terminal")}</div>
    </${Modal}>`;
  });
  const scope = session.scope;
  switch (choice) {
    case "snippets": return pickSnippet(session);
    case "passwords": return pickCard(session);
    case "new": newSession(scope); emit("terminal_changed", { scope }); return;
    case "close": {
      const index = scopeSessions(scope).indexOf(session);
      if (index >= 0) closeSession(scope, index);
      emit("terminal_changed", { scope });
      return;
    }
    case "section-1": case "section+1": emit("command", { name: choice, host: scope }); return;
    case "tab-1": case "tab+1": emit("command", { name: choice }); return;
    case "switch": emit("command", { name: "palette" }); return;
    case "send": session.input("\x1d"); refocus(session); return;
    default: refocus(session);
  }
}

// ---- identity cards ----------------------------------------------------------------------------------------------

export function cardsDialog() {
  return openDialog((close) => html`<${Cards} close=${close} />`);
}

function Cards({ close }) {
  const [cards, setCards] = useState([]);
  const [error, setError] = useState("");
  const [current, setCurrent] = useState(null); // card id or null (new)
  const [form, setForm] = useState({ name: "", login: "", password: "" });
  const [state, setState] = useState(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [locked, setLocked] = useState(false);
  const [confirmReset, setConfirmReset] = useState(false);
  const [show, setShow] = useState(false);
  const load = async () => {
    const data = await rpc("cards");
    setCards(data.cards); setError(data.error || ""); setLocked(!!data.locked);
    return data.cards;
  };
  // The list always shows what is really stored, even after a failed save or delete.
  const reload = async (keep) => {
    const list = await load().catch((e) => { setError(e.message); return []; });
    if (keep != null && !list.some((c) => c.id === keep)) { setCurrent(null); setForm({ name: "", login: "", password: "" }); }
  };
  const fail = (e) => { if (e.message !== error) setState({ level: "error", text: e.message }); };
  useEffect(() => { load().catch((e) => setError(e.message)); }, []);
  const pick = async (id) => {
    setConfirmDelete(false);
    setState(null);
    setShow(false);
    if (id == null) { setCurrent(null); setForm({ name: "", login: "", password: "" }); return; }
    try { const card = await rpc("card", { card_id: id }); setCurrent(id); setForm({ name: card.name, login: card.login, password: card.password }); }
    catch (e) { setState({ level: "error", text: e.message }); }
  };
  const save = async () => {
    try {
      const result = await rpc("save_card", { ...form, card_id: current });
      await reload();
      setCurrent(result.id);
      setState({ level: "ok", text: result.text });
    } catch (e) { fail(e); await reload(current); }
  };
  const remove = async () => {
    if (!confirmDelete) { setConfirmDelete(true); return; }
    try {
      const text = await rpc("delete_card", { card_id: current });
      pick(null);
      setState({ level: "ok", text });
    } catch (e) { setConfirmDelete(false); fail(e); }
    await reload(current);
  };
  const reset = async () => {
    if (!confirmReset) { setConfirmReset(true); return; }
    setConfirmReset(false);
    try {
      const text = await rpc("reset_cards");
      await reload();
      pick(null);
      setState({ level: "ok", text });
    } catch (e) { fail(e); }
  };
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });
  return html`<${Modal} title=${t("Identity cards")} close=${close} size="wide"
      footer=${html`<div class="left">
          <${Button} icon="plus" onClick=${() => pick(null)}>${t("New")}</${Button}>
          ${current && html`<${Button} kind="danger" icon="trash" onClick=${remove}>${confirmDelete ? t("Really delete?") : t("Delete")}</${Button}>`}</div>
        <${Button} onClick=${() => close(null)}>${t("Close")}</${Button}>
        <${Button} kind="primary" icon="check" disabled=${locked} onClick=${save}>${t("Save")}</${Button}>`}>
    <div class="muted small">${t("Encrypted with your SSH key, cannot be read on another computer. When the terminal asks for a password, pick a card: its password is typed and Enter pressed.")}</div>
    ${error && html`<div class="status-line error">${error}</div>`}
    ${locked && html`<div class="row"><span class="muted small grow">${t("Saved cards cannot be opened here. Start over: the old file is kept as a backup.")}</span>
      <${Button} small kind="danger" icon="trash" onClick=${reset}>${confirmReset ? t("Really start over?") : t("Start over")}</${Button}></div>`}
    <div class="split">
      <div class="list" style="min-height:220px">
        ${cards.map((c) => html`<div class=${"item " + (c.id === current ? "sel" : "")} onClick=${() => pick(c.id)}>
          <${Icon} name="key" /><span class="grow">${c.name}</span><span class="meta">${c.login || "root"}</span></div>`)}
        <div class=${"item " + (current == null ? "sel" : "")} onClick=${() => pick(null)}><i class="muted">${t("+ New card")}</i></div>
      </div>
      <form class="form-grid" onSubmit=${(e) => { e.preventDefault(); if (!locked) save(); }}>
        <label>${t("Name")}</label><input class="input" autofocus placeholder=${t("e.g. root on debian")} value=${form.name} onInput=${set("name")} />
        <label>${t("Login")}</label><input class="input mono" placeholder="root" value=${form.login} onInput=${set("login")} />
        <label>${t("Password")}</label>
        <div class="row"><input class="input grow mono" type=${show ? "text" : "password"} value=${form.password} onInput=${set("password")} />
          <${Button} small kind="ghost" icon="eye" title=${t("Show or hide the password")} onClick=${() => setShow(!show)} /></div>
        <button type="submit" hidden />
      </form>
    </div>
    ${status(state)}
  </${Modal}>`;
}

// ---- my snippets ----------------------------------------------------------------------------------------------------

export function mySnippetsDialog(host = null) {
  return openDialog((close) => html`<${MySnippets} host=${host} close=${close} />`);
}

function MySnippets({ host, close }) {
  const [data, setData] = useState({ global: [], host: [] });
  const [current, setCurrent] = useState(null);
  const [form, setForm] = useState({ title: "", command: "", scope: "global" });
  const [state, setState] = useState(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  useEffect(() => { rpc("my_snippets", { host }).then(setData).catch((e) => setState({ level: "error", text: e.message })); }, []);
  const all = [...data.global.map((s) => ({ ...s, scope: "global" })), ...data.host.map((s) => ({ ...s, scope: "host" }))];
  const pick = (item) => {
    setConfirmDelete(false);
    setState(null);
    if (!item) { setCurrent(null); setForm({ title: "", command: "", scope: "global" }); return; }
    setCurrent(item.id);
    setForm({ title: item.title, command: item.command, scope: item.scope });
  };
  const save = async () => {
    try {
      const result = await rpc("save_snippet", { title: form.title, command: form.command, scope: form.scope, snippet_id: current, host });
      setData(result);
      if (!current) {
        const list = form.scope === "global" ? result.global : result.host;
        const added = list[list.length - 1];
        if (added) setCurrent(added.id);
      }
      setState({ level: "ok", text: t("Saved “{name}”.", { name: form.title.trim() || form.command.trim().slice(0, 40) }) });
    } catch (e) { setState({ level: "error", text: t("Could not save: {error}", { error: e.message }) }); }
  };
  const remove = async () => {
    if (!confirmDelete) { setConfirmDelete(true); return; }
    try {
      setData(await rpc("delete_snippet", { snippet_id: current, host }));
      setState({ level: "ok", text: t("Deleted “{name}”.", { name: form.title }) });
      pick(null);
    } catch (e) { setState({ level: "error", text: e.message }); }
  };
  const move = async (delta) => {
    if (!current) return;
    try { setData(await rpc("move_snippet", { snippet_id: current, delta, host })); } catch (e) { toastError(e); }
  };
  const onKey = (e) => {
    if ((e.ctrlKey || e.metaKey) && (e.key === "ArrowUp" || e.key === "ArrowDown")) { e.preventDefault(); move(e.key === "ArrowUp" ? -1 : 1); return true; }
    return false;
  };
  const group = (title, list, scope) => html`<div class="group">${title}</div>
    ${list.length ? list.map((s) => html`<div class=${"item " + (s.id === current ? "sel" : "")} onClick=${() => pick({ ...s, scope })}>
      <div class="grow"><b>${s.title}</b><div class="cmd">$ ${s.command}</div></div></div>`)
      : html`<div class="item"><i class="muted">${t("(empty)")}</i></div>`}`;
  return html`<${Modal} title=${t("My snippets")} close=${close} size="wide" onKey=${onKey}
      footer=${html`<div class="left">
          <${Button} icon="plus" onClick=${() => pick(null)}>${t("New")}</${Button}>
          ${current && html`<${Button} kind="danger" icon="trash" onClick=${remove}>${confirmDelete ? t("Really delete?") : t("Delete")}</${Button}>
            <${Button} small kind="ghost" icon="arrowUp" title=${t("Up")} onClick=${() => move(-1)} />
            <${Button} small kind="ghost" icon="arrowDown" title=${t("Down")} onClick=${() => move(1)} />`}</div>
        <${Button} onClick=${() => close(null)}>${t("Close")}</${Button}>
        <${Button} kind="primary" icon="check" onClick=${save}>${t("Save")}</${Button}>`}>
    <div class="muted small">${t("Your own commands. Insert types them into the terminal without pressing Enter. Ctrl+↑ / Ctrl+↓ change the order.")}</div>
    <div class="split">
      <div class="list" style="min-height:260px;max-height:50vh">
        ${group(t("For all servers"), data.global, "global")}
        ${host && group(t("Only for {host}", { host }), data.host, "host")}
        <div class=${"item " + (current == null ? "sel" : "")} onClick=${() => pick(null)}><i class="muted">${t("+ New snippet")}</i></div>
      </div>
      <form class="form-grid" onSubmit=${(e) => { e.preventDefault(); save(); }}>
        <label>${t("Name")}</label><input class="input" autofocus placeholder=${t("e.g. Restart the queue")} value=${form.title}
          onInput=${(e) => setForm({ ...form, title: e.target.value })} />
        <label>${t("Command")}</label><textarea class="input code" rows="5" spellcheck="false" value=${form.command}
          onInput=${(e) => setForm({ ...form, command: e.target.value })} />
        ${host && html`<label>${t("Show for")}</label><div class="seg">
          <button type="button" class=${form.scope === "global" ? "on" : ""} onClick=${() => setForm({ ...form, scope: "global" })}>${t("all servers")}</button>
          <button type="button" class=${form.scope !== "global" ? "on" : ""} onClick=${() => setForm({ ...form, scope: "host" })}>${t("only {host}", { host })}</button></div>`}
      </form>
    </div>
    ${status(state)}
  </${Modal}>`;
}

// ---- settings ---------------------------------------------------------------------------------------------------------

export async function settingsDialog() {
  let data;
  try { data = await rpc("settings"); } catch (e) { toastError(e); return; }
  return openDialog((close) => html`<${Settings} data=${data} close=${close} />`);
}

function Settings({ data, close }) {
  const [language, setLanguage] = useState(data.language);
  const [theme, setTheme] = useState(data.theme);
  const [titles, setTitles] = useState(Object.fromEntries(data.hosts.map((h) => [h.name, h.title])));
  const [state, setState] = useState(null);
  const preview = (value) => { setTheme(value); applyTheme(value); };
  const cancel = () => { applyTheme(data.theme); close(null); };
  const save = async () => {
    try {
      const result = await rpc("save_settings", { language, theme, titles });
      store.set({ hosts: result.hosts });
      applyTheme(theme);
      close(true);
      if (result.reload) emit("reload");
    } catch (e) { setState({ level: "error", text: e.message }); }
  };
  const themes = [["system", t("Like the system")], ["light", t("Light")], ["dark", t("Dark")]];
  return html`<${Modal} title=${t("Settings")} close=${cancel} size="wide"
      footer=${html`<${Button} onClick=${cancel}>${t("Cancel")}</${Button}><${Button} kind="primary" icon="check" onClick=${save}>${t("Save")}</${Button}>`}>
    <div class="form-grid">
      <label>${t("Interface language")}</label>
      <div class="seg">${Object.entries(data.langs).map(([code, label]) => html`<button type="button" class=${language === code ? "on" : ""}
        onClick=${() => setLanguage(code)}>${label}</button>`)}</div>
      <label>${t("Theme")}</label>
      <div class="seg">${themes.map(([value, label]) => html`<button type="button" class=${theme === value ? "on" : ""}
        onClick=${() => preview(value)}>${label}</button>`)}</div>
    </div>
    ${data.hosts.length > 0 && html`<div class="field"><label>${t("Server names (empty = technical name)")}</label>
      <div class="form-grid">${data.hosts.map((h) => html`<label class="mono" title=${h.target}>${h.name}</label>
        <input class="input" placeholder=${t("e.g. Shop (production)")} value=${titles[h.name]}
          onInput=${(e) => setTitles({ ...titles, [h.name]: e.target.value })} />`)}</div></div>`}
    <div class="note">${t("Servers and polling: ")}<b>${data.config}</b><br />${data.polling}<br />${t("This window saves to: ")}${data.prefs}</div>
    ${status(state)}
  </${Modal}>`;
}

// ---- help ---------------------------------------------------------------------------------------------------------------

export function helpDialog() {
  const keys = store.get().init.keys;
  // The window's own shortcuts use ⌘ on a Mac (the terminal keeps Ctrl+] and Ctrl+Tab).
  const mac = (key) => (isMac ? key.replace(/^Alt\+/, "⌘").replace(/Ctrl\+(?![\]T])/g, "⌘") : key);
  return openDialog((close) => html`<${Modal} title=${t("Help")} close=${close} size="wide"
      footer=${html`<span class="muted small left">Zir SSH ${store.get().init.version}</span><${Button} kind="primary" onClick=${() => close(null)}>${t("Close")}</${Button}>`}>
    <div class="help-keys">${keys.map(([key, what]) => html`<span class="kbd">${mac(t(key))}</span><span>${what}</span>`)}</div>
    <div class="row" style="flex-wrap:wrap;gap:14px">
      <span>${t("Badges:")}</span>
      <span><span class="dot ok" /> ${t("ok")}</span><span><span class="dot warn" /> ${t("warn")}</span>
      <span><span class="dot crit" /> ${t("crit")}</span><span><span class="dot error" /> ${t("unreachable")}</span>
      <span><span class="dot pending" /> ${t("pending")}</span><span><span class="dot paused" /> ${t("paused")}</span>
    </div>
    <div class="muted small">${t("Alt is the Option key on a Mac. While you type in the terminal, every key goes to the shell, mc or vim; only Ctrl+] opens the Zir SSH menu. Esc closes this window.")}</div>
  </${Modal}>`);
}

// ---- Ctrl+K: find a host or a command -------------------------------------------------------------------------------------

export async function paletteDialog() {
  const state = store.get();
  const hosts = (state.hosts || []).map((h) => ({ kind: "host", name: h.name, label: h.label, icon: "web",
    meta: h.target, search: `${h.label} ${h.name} ${h.target} ${(h.tags || []).join(" ")}` }));
  const commands = [
    ["fleet", t("Fleet"), "fleet"], ["local", t("Local"), "local"], ["add", t("Add a server…"), "plus"],
    ["refresh", t("Poll every host now"), "refresh"], ["pause_all", t("Pause or resume all hosts"), "pause"],
    ["cards", t("Identity cards"), "key"], ["my_snippets", t("My snippets"), "snippets"],
    ["settings", t("Settings"), "settings"], ["help", t("Help"), "help"], ["quit", t("Quit"), "power"],
  ].map(([name, label, icon]) => ({ kind: "command", name, label, icon, search: label }));
  const groups = [{ title: t("Servers"), items: hosts }, { title: t("Commands"), items: commands }];
  const choice = await openDialog((close) => html`<${PickList} title=${t("Find a server…")} groups=${groups} close=${close}
      placeholder=${t("name, tag or address")} empty="—" onPick=${(item) => close(item)} />`);
  if (!choice) return;
  if (choice.kind === "host") emit("open_tab", { tab: choice.name });
  else emit("command", { name: choice.name });
}
