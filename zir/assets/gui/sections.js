// A host tab: the section list on the left, the section on the right.
import { html, useEffect, useRef } from "./vendor/preact-htm.module.js";
import { rpc, store, t, useStore } from "./core.js";
import { Button, Chart, Gauge, Icon, Spans, Table, lines, toast, toastError } from "./ui.js";
import { TerminalSection } from "./terminal.js";
import { FilesSection } from "./files.js";
import { SnippetsSection } from "./snippets.js";
import { addKeyDialog, dbAccessDialog, removeHostDialog } from "./dialogs.js";

const ICONS = {
  overview: "overview", web: "web", db: "db", php: "php", attacks: "attacks", procs: "procs", disks: "disks",
  network: "network", services: "services", logs: "logs", terminal: "terminal", files: "files", snippets: "snippets",
};

export async function setSection(name, section) {
  store.set((s) => ({ hostSections: { ...s.hostSections, [name]: section } }));
  await rpc("section", { name, section });
}

export function HostView({ name, visible = true }) {
  const state = useStore();
  const info = (state.hostData || {})[name];
  const host = (state.hosts || []).find((h) => h.name === name) || { name, label: name, target: "" };
  const section = (state.hostSections || {})[name] || "overview";
  const tools = state.init.tool_sections;
  const tab = (state.tabs || {})[name];
  const hasData = !tab || !["pending", "error", "off"].includes(tab.level);
  const visited = useRef(new Set([section]));
  visited.current.add(section);

  const pause = async () => { try { const paused = await rpc("pause", { name }); toast(`${host.label}: ${paused ? t("paused") : t("resumed")}`, "info", "", 2); } catch (e) { toastError(e); } };
  const disable = async () => {
    try {
      const off = await rpc("disable", { name });
      toast(off ? t("{name}: disabled, not polled", { name }) : t("{name}: enabled", { name }), "info", "", 3);
    } catch (e) { toastError(e); }
  };
  const level = info ? info.level : "pending";
  return html`<div class="host">
    <nav class="side">
      <div class="head"><div class="name"><span class=${"dot " + level} />${host.label}</div><div class="target">${host.target}</div></div>
      ${state.init.sections.map(([key, title], i) => html`
        ${key === "terminal" && html`<div class="nav-sep" />`}
        <div key=${key} class=${"nav " + (key === section ? "active " : "") + (!hasData && !tools.includes(key) ? "dim" : "")}
          onClick=${() => setSection(name, key)} title=${title}><${Icon} name=${ICONS[key]} /><span>${title}</span></div>`)}
    </nav>
    <div class="host-main">
      <div class="host-bar">
        <h2>${(state.init.sections.find((s) => s[0] === section) || [0, ""])[1]}</h2>
        ${info && html`<span class=${"pill " + (info.paused ? "paused" : level)}>${info.paused ? t("paused") : t(levelName(level))}</span>`}
        <span class="grow" />
        <${Button} small kind="ghost" icon=${info && info.paused ? "play" : "pause"} onClick=${pause}
          title=${info && info.paused ? t("Resume polling this server") : t("Pause polling this server; the collected data stays")}>${info && info.paused ? t("Resume") : t("Pause")}</${Button}>
        <${Button} small kind="ghost" icon="power" onClick=${disable}
          title=${info && info.disabled ? t("Connect to this server again") : t("Stop connecting to this server until you enable it again")}>${info && info.disabled ? t("Enable") : t("Disable")}</${Button}>
        <${Button} small kind="ghost" icon="key" title=${t("Enter the server password once so Zir SSH adds your SSH key and logs in without it")} onClick=${() => addKeyDialog(name)}>${t("Add SSH key")}</${Button}>
        <${Button} small kind="ghost" icon="trash" title=${t("Remove server")} onClick=${() => removeHostDialog(name)} />
      </div>
      <div class="host-body">
        ${["terminal", "files"].map((tool) => visited.current.has(tool) && html`<div key=${tool} class="view" style=${section === tool ? "" : "display:none"}>
          ${tool === "terminal" ? html`<${TerminalSection} scope=${name} visible=${visible && section === "terminal"} />`
            : html`<${FilesSection} host=${name} visible=${visible && section === "files"} />`}</div>`)}
        ${section === "snippets" && html`<div class="view scroll"><${SnippetsSection} host=${name} /></div>`}
        ${!tools.includes(section) && html`<div class="view scroll">${renderData(name, section, info, host)}</div>`}
      </div>
    </div>
  </div>`;
}

function levelName(level) {
  return { ok: "ok", warn: "warn", crit: "crit", error: "down", pending: "pending", off: "disabled" }[level] || level;
}

function renderData(name, section, info, host) {
  if (!info || info.section !== section) return html`<div class="empty">${t("connecting…")}</div>`;
  if (info.message) {
    return html`<div class="message card"><${Spans} s=${info.message} />
      <div class="row" style="margin-top:18px">
        ${info.denied && html`<${Button} kind="primary" icon="key" title=${t("Enter the server password once so Zir SSH adds your SSH key and logs in without it")} onClick=${() => addKeyDialog(name)}>${t("Add SSH key")}</${Button}>`}
        ${info.disabled && html`<${Button} kind="primary" icon="power" title=${t("Connect to this server again")} onClick=${() => rpc("disable", { name }).catch(toastError)}>${t("Enable")}</${Button}>`}
        ${!info.disabled && html`<${Button} icon="refresh" title=${t("Connect and read the server again now")} onClick=${() => rpc("refresh")}>${t("Try again")}</${Button}>`}
      </div></div>`;
  }
  const c = info.content;
  if (!c) return null;
  const render = SECTIONS[section];
  return render ? html`<div class="page">${render(c, name)}</div>` : null;
}

// ---- pieces -------------------------------------------------------------------------------------

const cols = (id) => store.get().init.columns[id] || [];
const text = (value, cls = "text-block") => value && value.s && value.s.length ? html`<div class=${cls}><${Spans} s=${value.s} /></div>` : null;
const card = (title, body) => html`<div class="card">${title && html`<div class="card-title">${title}</div>`}${body}</div>`;
const table = (c, id, title, empty, extra = {}) => c[id] ? html`<${Table} title=${title} columns=${cols(id)} rows=${c[id].rows} empty=${empty || t("Nothing here right now.")} ...${extra} />` : null;
const chart = (c, id, palette) => c[id] ? html`<${Chart} spec=${c[id]} palette=${palette} />` : null;

function KeyValues({ spans }) {
  // "host        web-1  10.0.0.5": the first span of a line is its padded label.
  return html`<div class="kv-grid">${lines(spans).filter((l) => l.length).map((line) => html`
    <span class="k">${line[0][0].trim()}</span><span><${Spans} s=${line.slice(1)} /></span>`)}</div>`;
}

function Services({ value }) {
  if (!value.groups.length) return html`<div class="muted">${value.empty}</div>`;
  return html`<div>${value.groups.map((g) => html`<div class="svc-group"><div class="gl">${g.label}</div>
    <div class="chips">${g.chips.map((chip) => html`<span class="chip"><${Spans} s=${chip} /></span>`)}</div></div>`)}</div>`;
}

function Logs({ value }) {
  const ref = useRef();
  const follow = useRef(true); // keep to the newest lines only while the user is at the bottom
  useEffect(() => { if (ref.current && follow.current) ref.current.scrollTop = ref.current.scrollHeight; }, [value]);
  const onScroll = (e) => { const el = e.currentTarget; follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24; };
  return html`<div class="card"><div class="logs scroll" ref=${ref} onScroll=${onScroll} style="max-height:calc(100vh - 230px)">
    ${value.lines.map((line) => html`<div><${Spans} s=${line} /></div>`)}</div></div>`;
}

const SECTIONS = {
  overview: (c) => html`
    <div class="gauges">${c.gauges.items.map((g) => html`<${Gauge} ...${g} />`)}</div>
    <div class="charts">
      ${chart(c, "chart-cpu", "accent")}${chart(c, "chart-mem", "info")}${chart(c, "chart-load", "warn")}
      ${chart(c, "chart-net", "good")}${chart(c, "chart-rps", "accent")}${chart(c, "chart-qps", "info")}
    </div>
    <div class="cols-2">
      ${card(t("Host"), html`<${KeyValues} spans=${c.hostinfo.s} />`)}
      ${card(t("Attention"), text(c.attention))}
    </div>
    ${card(t("Services"), html`<${Services} value=${c["svc-panel"]} />`)}`,
  web: (c) => html`
    ${card(null, text(c["web-head"]))}
    ${chart(c, "chart-web-rps", "accent")}
    ${c["web-status"].s.length ? card(t("Responses"), text(c["web-status"])) : null}
    <div class="tables">
      ${table(c, "web-ips", t("Top IPs"))}${table(c, "web-paths", t("Top URLs"))}${table(c, "web-sites", t("Sites"))}
    </div>
    ${text(c["web-note"], "note")}`,
  db: (c, name) => html`
    ${card(null, html`${text(c["db-head"])}${c["db-setup"].v && html`<div style="margin-top:12px">
      <${Button} kind="warn" icon="key" title=${t("Set up access so Zir SSH can read database statistics")} onClick=${() => dbAccessDialog(name)}>${t("Set up database access")}</${Button}></div>`}`)}
    <div class="charts two">${chart(c, "chart-db-qps", "accent")}${chart(c, "chart-db-conn", "info")}</div>
    ${c["db-stats"].s.length ? card(t("Statistics"), text(c["db-stats"])) : null}
    ${table(c, "db-queries", t("Running queries"), t("No running queries right now."), { wrapLast: true })}`,
  php: (c) => html`
    ${card(null, text(c["php-head"]))}
    ${chart(c, "chart-php", "accent")}
    ${table(c, "php-pools", t("Pools"))}
    ${text(c["php-note"], "note")}`,
  attacks: (c) => html`
    ${card(t("Verdict"), text(c["atk-verdict"]))}
    ${card(t("Connections"), text(c["atk-stats"]))}
    <div class="tables">${table(c, "atk-peers", t("Connections per IP"))}${table(c, "atk-ips", t("Requests per IP"))}</div>
    ${text(c["atk-note"], "note")}`,
  procs: (c) => html`${text(c["procs-summary"], "note")}${table(c, "procs-table", null, null, { wrapLast: false })}`,
  disks: (c) => html`${text(c["disks-summary"], "note")}${table(c, "disks-table")}`,
  network: (c) => html`
    ${text(c["network-summary"], "note")}${table(c, "iface-table", t("Interfaces"))}
    ${text(c["ports-summary"], "note")}${table(c, "ports-table", t("Listening sockets"))}${text(c["network-note"], "note")}`,
  services: (c) => html`
    ${text(c["services-summary"], "note")}${table(c, "key-services", t("Services"))}
    ${table(c, "failed-table", t("Failed units"), t("Everything is running."))}`,
  logs: (c) => html`${text(c["logs-summary"], "note")}<${Logs} value=${c["log-view"]} />`,
};
