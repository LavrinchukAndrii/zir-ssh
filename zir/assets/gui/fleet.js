// Fleet: every host in one table; the welcome screen when there are none yet.
import { html, useEffect, useMemo, useRef, useState } from "./vendor/preact-htm.module.js";
import { emit, plain, rpc, store, t, tn, useStore } from "./core.js";
import { Button, Spans, showMenu, toast, toastError } from "./ui.js";
import { addHostDialog, addKeyDialog, applyTabs, removeHostDialog } from "./dialogs.js";

function sortKey(cell) {
  const text = plain(cell).trim();
  const number = parseFloat(text.replace(/[^0-9.\-]/g, ""));
  return /^[-\d.]/.test(text) && !Number.isNaN(number) ? number : text.toLowerCase();
}

export function hostMenu(event, name) {
  const host = (store.get().hosts || []).find((h) => h.name === name) || { label: name };
  const row = (store.get().fleet.rows || {})[name] || {};
  showMenu(event, [
    { label: t("Open"), icon: "terminal", key: "Enter", run: () => emit("open_tab", { tab: name }) },
    "-",
    { label: row.paused ? t("Resume") : t("Pause"), icon: row.paused ? "play" : "pause",
      run: () => rpc("pause", { name }).catch(toastError) },
    { label: row.disabled ? t("Enable") : t("Disable"), icon: "power",
      run: () => rpc("disable", { name }).then((off) => toast(off ? t("{name}: disabled, not polled", { name: host.label }) : t("{name}: enabled", { name: host.label }), "info", "", 3)).catch(toastError) },
    { label: t("Add SSH key"), icon: "key", run: () => addKeyDialog(name) },
    "-",
    { label: t("Remove server"), icon: "trash", danger: true, run: () => removeHostDialog(name) },
  ]);
}

export function FleetView() {
  const state = useStore();
  return state.welcome ? html`<${Welcome} />` : html`<${FleetTable} state=${state} />`;
}

function FleetTable({ state }) {
  const fleet = state.fleet;
  const columns = state.init.columns.fleet;
  const [sort, setSort] = useState(null);
  const [selected, setSelected] = useState(null);
  const wrap = useRef();
  const order = useMemo(() => {
    const names = fleet.order.filter((n) => fleet.rows[n]);
    if (!sort) return names;
    return [...names].sort((a, b) => {
      const x = sortKey(fleet.rows[a].cells[sort.col]), y = sortKey(fleet.rows[b].cells[sort.col]);
      return (x < y ? -1 : x > y ? 1 : 0) * (sort.desc ? -1 : 1);
    });
  }, [fleet, sort]);
  useEffect(() => { if (wrap.current && !state.dialogs?.length) wrap.current.focus({ preventScroll: true }); }, []);

  const click = (col) => setSort(sort && sort.col === col ? (sort.desc ? null : { col, desc: true }) : { col, desc: col > 1 });
  const key = (e) => {
    const index = order.indexOf(selected);
    if (e.key === "ArrowDown") { e.preventDefault(); setSelected(order[Math.min(index + 1, order.length - 1)]); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setSelected(order[Math.max(index - 1, 0)]); }
    else if (e.key === "Enter" && selected) { e.preventDefault(); emit("open_tab", { tab: selected }); }
    else if ((e.key === "p" || e.key === " ") && selected) { e.preventDefault(); rpc("pause", { name: selected }).catch(toastError); }
    else if (e.key === "Delete" && selected) { e.preventDefault(); removeHostDialog(selected); }
  };
  return html`<div class="fleet-wrap">
    <div class="row">
      <h2 style="margin:0;font-size:18px">${t("Fleet")}</h2>
      <span class="muted small">${tn("{n} host", "{n} hosts", order.length)}</span>
      <span class="grow" />
      <${Button} small kind="ghost" icon="refresh" title="Ctrl+R" onClick=${() => rpc("refresh")}>${t("Refresh")}</${Button}>
      <${Button} small kind="ghost" icon="pause" title=${t("Pause or resume polling of all servers")} onClick=${() => rpc("pause", {}).then((p) => toast(p ? t("all hosts paused") : t("all hosts resumed"), "info", "", 2)).catch(toastError)}>${t("Pause all")}</${Button}>
      <${Button} small kind="primary" icon="plus" title=${t("Add a new server")} onClick=${() => addHostDialog()}>${t("Add server")}</${Button}>
    </div>
    <div class="card table-card">
      <div class="tbl-wrap" tabindex="0" ref=${wrap} onKeyDown=${key}>
        <table class="tbl fleet"><thead><tr>${columns.map((c, i) => html`<th class="sortable" onClick=${() => click(i)}>
          ${c}${sort && sort.col === i ? (sort.desc ? " ↓" : " ↑") : ""}</th>`)}</tr></thead>
        <tbody>${order.length ? order.map((name) => {
          const row = fleet.rows[name];
          return html`<tr key=${name} class=${(selected === name ? "sel " : "") + (row.disabled ? "off" : "")}
              onClick=${() => setSelected(name)} onDblClick=${() => emit("open_tab", { tab: name })}
              onContextMenu=${(e) => { setSelected(name); hostMenu(e, name); }}>
            ${row.cells.map((cell, i) => html`<td title=${plain(cell)}>${i === 0 ? html`<span class=${"dot " + (row.paused ? "paused" : row.level)} />` : html`<${Spans} s=${cell} />`}</td>`)}
          </tr>`;
        }) : html`<tr><td class="none" colspan=${columns.length}>${t("connecting…")}</td></tr>`}</tbody></table>
      </div>
    </div>
  </div>`;
}

// ---- first start --------------------------------------------------------------------------------------

function Welcome() {
  const state = useStore();
  const [aliases, setAliases] = useState(null);
  const [picked, setPicked] = useState(new Set());
  const [other, setOther] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { rpc("aliases").then(setAliases).catch(() => setAliases([])); }, []);

  const toggle = (name) => {
    const next = new Set(picked);
    next.has(name) ? next.delete(name) : next.add(name);
    setPicked(next);
  };
  const done = (result) => {
    store.set({ welcome: false });
    applyTabs(result);
    emit("open_tab", { tab: result.active });
  };
  const connect = async () => {
    const names = [...picked, ...other.split(/[\s,]+/).filter(Boolean)];
    setBusy(true);
    setError("");
    try { done(await rpc("add_hosts", { names })); } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const demo = async () => {
    setBusy(true);
    try { done(await rpc("start_demo")); } catch (e) { setError(e.message); setBusy(false); }
  };
  const language = async () => {
    const next = state.init.lang === "uk" ? "en" : "uk";
    try {
      const settings = await rpc("settings");
      await rpc("save_settings", { language: next, theme: settings.theme, titles: {} });
      emit("reload");
    } catch (e) { setError(e.message); }
  };
  return html`<div class="view scroll"><div class="welcome">
    <div class="row"><img class="brand-mark" style="width:40px;height:40px" src="icon.png" alt="" draggable="false" />
      <h1>Zir SSH</h1><span class="grow" />
      <${Button} small kind="ghost" title=${t("Switch the interface language")} onClick=${language}>${state.init.langs[state.init.lang === "uk" ? "en" : "uk"]}</${Button}></div>
    <div class="lead"><b>${t("No servers configured yet.")}</b><br />${t("Pick hosts from your SSH config, type addresses, or try the demo.")}</div>
    <div class="muted small">${t("Zir SSH only reads: no sudo, no changes on the servers. If a server asks for a password, Zir SSH asks you once and adds your SSH key there (like ssh-copy-id).")}</div>
    <div class="card">
      <div class="card-title">${t("From ~/.ssh/config")}</div>
      ${aliases == null ? html`<div class="muted">…</div>` : aliases.length ? html`<div class="list" style="max-height:300px">
        ${aliases.map((a) => html`<label class=${"item " + (picked.has(a.name) ? "sel" : "")}>
          <input type="checkbox" checked=${picked.has(a.name)} onChange=${() => toggle(a.name)} />
          <b class="grow">${a.name}</b><span class="meta">${a.detail}</span></label>`)}</div>`
        : html`<div class="muted">${t("No Host entries found in ~/.ssh/config.")}</div>`}
      <input class="input mono" style="margin-top:12px" placeholder=${t("other hosts: user@ip[:port] or ssh alias, separated by spaces or commas")}
        value=${other} onInput=${(e) => setOther(e.target.value)} onKeyDown=${(e) => e.key === "Enter" && connect()} />
    </div>
    ${error && html`<div class="status-line error">${error}</div>`}
    <div class="row">
      <${Button} kind="primary" icon="plus" title=${t("Connect to the chosen servers")} onClick=${connect} disabled=${busy}>${t("Connect")}</${Button}>
      <${Button} icon="play" title=${t("Try Zir SSH with made-up servers, no SSH needed")} onClick=${demo} disabled=${busy}>${t("Demo (no SSH)")}</${Button}>
      <span class="grow" />
      <${Button} kind="ghost" icon="edit" title=${t("Enter a server address by hand")} onClick=${() => addHostDialog().then((name) => name && store.set({ welcome: false }))}>${t("Add server")}</${Button}>
    </div>
  </div></div>`;
}

