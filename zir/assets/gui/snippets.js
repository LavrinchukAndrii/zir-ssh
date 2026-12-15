// Snippets: ready commands for the software found on the server, plus your own.
import { html, useEffect, useState } from "./vendor/preact-htm.module.js";
import { rpc, t } from "./core.js";
import { Button, toastError } from "./ui.js";
import { typeInto } from "./terminal.js";
import { mySnippetsDialog } from "./dialogs.js";
import { setSection } from "./sections.js";

/** Put a command into the host's terminal without running it. */
export function insertCommand(host, command) {
  typeInto(host, command);
  setSection(host, "terminal");
}

export function SnippetsSection({ host }) {
  const [view, setView] = useState(null);
  const [filter, setFilter] = useState("");
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState("");

  const load = () => rpc("snippets", { host }).then(setView).catch((e) => setError(e.message));
  useEffect(() => { load(); }, [host]);

  const check = async () => {
    setChecking(true);
    setError("");
    try { setView(await rpc("check_snippets", { host })); } catch (e) { setError(e.message); }
    finally { setChecking(false); }
  };
  const manage = async () => { await mySnippetsDialog(host); load(); };

  const needle = filter.trim().toLowerCase();
  const groups = (view ? view.groups : []).map((g) => ({
    title: g.title,
    items: g.items.filter((item) => !needle || `${item.title}\n${item.command}\n${g.title}`.toLowerCase().includes(needle)),
  })).filter((g) => g.items.length);
  const total = view ? view.groups.reduce((a, g) => a + g.items.length, 0) : 0;

  return html`<div class="page snippets">
    <div class="card">
      <div class="row">
        <${Button} kind="primary" icon="search" title=${t("Look at what is installed on the server (read-only) and prepare matching commands")} onClick=${check} disabled=${checking}>${t("Check server")}</${Button}>
        <${Button} icon="edit" title=${t("Create, edit and delete your own snippets")} onClick=${manage}>${t("Manage my snippets…")}</${Button}>
        <span class="grow" />
        <input class="input" style="width:240px" placeholder=${t("filter…")} value=${filter} onInput=${(e) => setFilter(e.target.value)} />
      </div>
      <div class=${"status-line " + (error ? "error" : "")} style="margin-top:10px">
        ${checking ? html`<b>${t("Checking installed services…")}</b>` : error || (view && view.status)}</div>
    </div>
    ${view && !view.checked && html`<div class="note">${t("Commands appear here after the check. Insert types a command into the Terminal tab without running it, so you can review it first.")}</div>`}
    ${total > 0 && !groups.length && html`<div class="empty" style="height:auto">${t("Nothing matches the filter.")}</div>`}
    ${groups.map((g) => html`<div class="card">
      <div class="card-title">${g.title}</div>
      <div class="list">${g.items.map((item) => html`<div class="item">
        <div class="grow"><div style="font-weight:600">${item.title}</div><div class="cmd">$ ${item.command}</div></div>
        <${Button} small icon="copy" title=${t("Copy")} onClick=${() => rpc("clipboard_set", { text: item.command }).catch(toastError)} />
        <${Button} small kind="primary" icon="terminal" title=${t("Type the command into the terminal without running it")} onClick=${() => insertCommand(host, item.command)}>${t("Insert")}</${Button}>
      </div>`)}</div>
    </div>`)}
  </div>`;
}

