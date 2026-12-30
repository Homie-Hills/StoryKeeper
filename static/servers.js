"use strict";

function selectServer(id) {
  if (dirty && !confirm("Discard unsaved settings and switch servers?")) {
    $("switcher").value = state.id;
    return;
  }
  dirty = false;
  sessionStorage.setItem("server:" + token, id);
  location.reload();
}

function renderSwitcher() {
  const el = $("switcher");
  $("fleetNum").textContent = state.servers.length;
  el.hidden = !state.servers.length;
  const markup = state.servers
    .map((s) => `<option value="${esc(s.id)}">${esc(s.name)} · ${esc(s.port)}</option>`)
    .join("");
  if (el.dataset.snapshot !== markup) {
    el.innerHTML = markup;
    el.dataset.snapshot = markup;
  }
  if (document.activeElement !== el) el.value = state.id;
  el.onchange = () => selectServer(el.value);
}

function forwardingButton(server) {
  if (!server?.available) return "Network settings unavailable";
  const { id, ip, port, localOnly } = server;
  if (!Number.isInteger(port) || port < 1 || port > 65535) return "Check the game port in Server settings";
  return `${localOnly ? "Local only · " : ""}${esc(ip)} &nbsp; ${button(
    `Port forwarding · ${port} TCP + UDP`,
    "forward:" + id, "arrow", "link forward",
  )}`;
}
handle.forward = (id) => {
  const s = state.servers.find((server) => server.id === id);
  if (!s?.available) return toast("Network settings unavailable.", true);
  const port = esc(s.port);
  $("content").innerHTML = `
    <div class="row"><h2>Port forwarding</h2>${ib("Close", "cancel", "close")}</div>
    <p><b>${esc(s.name)}</b> · ${esc(s.ip)}</p>
    ${s.localOnly ? `<div class="note"><b>Local only.</b> Forwarding alone won’t let others connect. To host for other players, stop this server and set <b>Ip</b> under <b>Server settings → Network &amp; access</b> to this PC’s LAN address. Review your whitelist and authentication before restarting.</div>` : ""}
    <div class="forwardRule"><span>External <b>${port}</b></span>${icon("arrow")}<span>Internal <b>${port}</b></span><strong>TCP + UDP</strong></div>
    <p>For internet play behind a router, forward both protocols to the server PC’s LAN address. Use one rule per protocol if needed. Allow inbound game traffic on this port in the host firewall.</p>
    ${s.upnp ? "<p>UPnP is enabled. Check for an existing mapping before adding a manual rule.</p>" : ""}
    <p>LAN play needs no router forwarding. Keep the StoryKeeper dashboard private. These instructions don’t change or test your network.</p>
    <div class="tools end">${button("Done", "cancel", "", "primary")}</div>`;
  $("modal").showModal();
};
function serversView() {
  const actions =
    button("Connect existing", "setup", "folder") +
    button("Create new server", "newserver", "plus", "primary");
  $("page").innerHTML = state.servers.length
    ? heading("Servers", "Switch servers without interrupting players or schedules.", actions) +
      '<div id="serverCards"></div>'
    : `<div class="hero welcome"><div class="badge">STORYKEEPER</div>
    <h1>Set up your first server</h1>
    <p>Start with your installed copy of Vintage Story or connect an existing world.</p>
    <div class="tools">${button("Create new server", "newserver", "plus", "sun")}${button("Connect existing", "setup", "folder")}</div></div>
    <div class="settingsgrid intro"><article class="panel form"><h2>${icon("server")}Separate worlds</h2><p>Each new server gets a private folder for the game, world and mods. Choose a different port for each server you host.</p></article>
    <article class="panel form"><h2>${icon("box")}Bring your mod list</h2><p>Paste project links into Mod manager to check dependencies and install the whole batch before the first launch.</p></article></div>`;
  renderServers();
}
function renderServers() {
  const el = $("serverCards");
  if (!el) return;
  const html = state.servers
    .map((s) => {
      const active = s.id === state.id,
        on = ["online", "starting"].includes(s.status);
      return `<article class="panel instance ${active ? "selected" : ""}">
    <div class="row"><span class="serverStatus"><span class="dot ${s.status}"></span>${esc(!s.available ? "Unavailable" : s.busy || pretty(s.status))}</span>
    ${active ? '<span class="pill">Current</span>' : ""}${ib("Disconnect from StoryKeeper", "forget:" + s.id, "close")}</div>
    <h2>${esc(s.name)}</h2><p>Vintage Story ${esc(s.version || "")}<br>${forwardingButton(s)}</p>
    <small>${esc(s.profile)}</small>
    ${s.updates ? `<small class="updateCount">${s.updates} mod update${s.updates === 1 ? "" : "s"} available</small>` : ""}
    <div class="tools">${button("Manage", "manage:" + s.id, "arrow", "primary", s.available ? "" : "disabled")}
    ${button(on ? "Stop server" : "Start server", "toggle:" + s.id, on ? "stop" : "play", "", !s.available || s.busy || (!on && s.status !== "offline") ? "disabled" : "")}</div>
    </article>`;
    })
    .join("");
  if (el.dataset.snapshot !== html) {
    el.innerHTML = html;
    el.dataset.snapshot = html;
  }
}
handle.manage = (id) => (id === state.id ? go("home") : selectServer(id));
handle.toggle = async (id) => {
  const server = state.servers.find((s) => s.id === id);
  const change = async (action) => {
    const result = await api("action", { action }, false, id);
    toast(server.name + " · " + result.message);
    await refresh();
  };
  if (server.status === "offline") return change("start");
  ask(
    "Stop " + server.name + "?",
    "This saves the world and disconnects its players.",
    "Stop server",
    () => change("stop"),
    true,
  );
};
handle.forget = (id) => {
  const server = state.servers.find((s) => s.id === id);
  ask(
    "Disconnect " + server.name + "?",
    "Remove this server from the dashboard. All game files, saves and backups will remain on disk.",
    "Disconnect",
    async () => {
      const r = await api("servers/forget", { id });
      if (id === state.id) selectServer(r.id);
      else {
        await refresh();
        serversView();
      }
    },
  );
};
handle.newserver = async () => {
  const { port } = await api("servers/port");
  modal(
    "Create new server",
    `<p>Copy the dedicated server from your game installation. Your single-player saves and mods stay separate.</p>
  <div class="two"><label>Server name<input id="newName" required maxlength="100" placeholder="Pine Valley"></label>
  <label>Game port (TCP + UDP)<input id="newPort" required type="number" min="1" max="65535" value="${port}"></label></div>
  <label>Vintage Story installation<input id="newGame" required value="${esc(state.windows ? state.source : state.game)}"></label>
  <label>Destination folder<input id="newFolder" required placeholder="${state.windows ? "D:&#92;Servers&#92;Pine Valley" : "/srv/pine-valley"}"></label>
  <p>Use a new or empty folder. StoryKeeper creates Server and Profile inside it. The server starts offline with local access only.</p>
  <div id="copyProgress" role="status" hidden><progress></progress>Copying game files and generating settings…</div>`,
    "Create server",
    async () => {
      const data = {
        name: $("newName").value,
        port: $("newPort").value,
        game: $("newGame").value,
        destination: $("newFolder").value,
      };
      $("copyProgress").hidden = false;
      $("modal").oncancel = (e) => e.preventDefault();
      qa("#prompt button").forEach((b) => (b.disabled = true));
      try {
        const r = await api("servers/create", data);
        selectServer(r.id);
      } finally {
        $("modal").oncancel = null;
        $("copyProgress").hidden = true;
        qa("#prompt button").forEach((b) => (b.disabled = false));
      }
    },
  );
};

let importTimer,
  pasted = "";
function panel(body) {
  const p = $("importPanel");
  if (!p) return;
  p.hidden = false;
  p.className = "panel importBox";
  p.innerHTML = body;
}
handle.paste = () => {
  if (!state.configured) return toast("Create or connect a server first.", true);
  if (state.status !== "offline" || state.busy)
    return toast("Stop this server before importing mods.", true);
  if ($("modLinks")) return $("modLinks").focus();
  if ($("importPanel").hidden) {
    panel(`<div class="row"><h2>${icon("box")}Import from ModDB</h2>${ib("Close import", "discard", "close")}</div>
      <p>Paste one project link or a whole list. StoryKeeper checks ZIPs for required mods and skips installed IDs.</p>
      <textarea id="modLinks" aria-label="ModDB links" rows="5" spellcheck="false" placeholder="https://mods.vintagestory.at/thievery&#10;https://mods.vintagestory.at/show/mod/26142">${esc(pasted)}</textarea>
      <div class="tools"><small>Target · Vintage Story ${esc(state.gameVersion || "unknown")}</small>${button("Check list", "checklist", "search", "primary")}</div>`);
    $("modLinks").oninput = (event) => { pasted = event.target.value; };
    $("modLinks").focus();
  } else $("importPanel").scrollIntoView({ block: "nearest" });
};
handle.checklist = async () => {
  pasted = $("modLinks").value;
  const b = q('[data-do="checklist"]');
  b.disabled = true;
  try {
    showPlan(await api("moddb/check", { text: pasted }));
  } finally {
    b.disabled = false;
  }
};
async function resumePlan() {
  clearTimeout(importTimer);
  const el = $("importPanel");
  try {
    const plan = await api("moddb/status");
    if (plan && el && $("importPanel") === el && !$("modLinks")) showPlan(plan);
  } catch (e) {
    toast(e.message, true);
  }
}
function showPlan(plan) {
  if (!$("importPanel")) return;
  if (!pasted) pasted = plan.links.map((s) => "https://mods.vintagestory.at/" + s).join("\n");
  const pending = plan.status === "checking";
  const count = (kind) => plan.items.filter((i) => i.kind === kind).length;
  const add = count("Dependency") + count("Requested");
  const fallback = plan.items.filter((i) => i.tag && i.tag !== plan.version).length;
  const issues = plan.errors.length;
  panel(`<div class="row"><h2>${icon("box")}${pending ? "Checking ModDB" : issues ? "Resolve before installing" : "Review mod list"}</h2>${ib("Discard this list", "discard:" + plan.token, "close")}</div>
  ${
    pending
      ? `<progress></progress><p role="status">${esc(plan.label)} · ${plan.items.length} checked · ${bytes(plan.total)}</p>`
      : `<p>${count("Requested")} requested · ${count("Dependency")} dependencies · ${count("Installed")} installed · ${bytes(plan.total)}</p>
  ${issues ? `<div class="issues"><b>Nothing installed</b>${plan.errors.map((e) => `<div>${esc(e)}</div>`).join("")}</div>` : ""}
  ${fallback ? `<p class="caution">${fallback} ${fallback === 1 ? "release lists" : "releases list"} an earlier game patch. Check the amber tags before installing on ${esc(plan.version)}.</p>` : ""}
  <div class="review"><div class="titles"><span>Mod</span><span>Version</span><span>Game tag</span><span>Source</span></div>${plan.items.map((i) => `<div>${i.asset ? `<a target="_blank" rel="noreferrer" href="https://mods.vintagestory.at/show/mod/${esc(i.asset)}">${esc(i.name)}</a>` : `<b>${esc(i.name)}</b>`}<span>${esc(i.version)}</span><span class="${i.tag && i.tag !== plan.version ? "earlier" : ""}">${esc(i.tag || "On disk")}</span><span class="pill">${esc(i.kind)}</span></div>`).join("")}</div>
  <div class="tools">${button("Edit list", "editlist:" + plan.token, "pen")}${add && !issues ? button("Install " + add + " mod" + (add === 1 ? "" : "s"), "accept:" + plan.token, "download", "primary") : ""}</div>
  <small>Install only trusted mods. They run code on your host. Check optional add-ons separately.</small>`
  }`);
  if (pending) importTimer = setTimeout(resumePlan, 850);
}
handle.discard = async (key) => {
  clearTimeout(importTimer);
  if (key) await api("moddb/cancel", { token: key });
  if ($("importPanel")) $("importPanel").hidden = true;
};
handle.editlist = async (key) => {
  await handle.discard(key);
  handle.paste();
};
handle.accept = async (key) => {
  const b = q('[data-do^="accept:"]');
  b.disabled = true;
  b.textContent = "Installing…";
  try {
    const r = await api("moddb/install", { token: key });
    pasted = "";
    await refreshLists();
    if (page === "mods") modView();
    toast(r.message);
  } catch (e) {
    await resumePlan();
    throw e;
  }
};
