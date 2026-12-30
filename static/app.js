"use strict";
const $ = (id) => document.getElementById(id),
  q = (s) => document.querySelector(s),
  qa = (s) => [...document.querySelectorAll(s)];
const esc = (x) =>
  String(x ?? "").replace(
    /[&<>"']/g,
    (k) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[k],
  );
const symbols = {
  home: "M3 10 12 3l9 7v11h-6v-7H9v7H3Z",
  terminal: "M4 6l6 6-6 6M12 18h8",
  clock: "M21 12a9 9 0 1 1-9-9 9 9 0 0 1 9 9M12 7v5l4 2",
  archive: "M3 4h18v5H3zM5 9v11h14V9M10 13h4",
  box: "M12 2 2 7v10l10 5 10-5V7zM2 7l10 5 10-5M12 12v10M7 4.5l10 5",
  sliders: "M3 6h5m4 0h9M3 12h10m4 0h4M3 18h4m4 0h10M8 4h4v4H8zM13 10h4v4h-4zM7 16h4v4H7z",
  server: "M3 4h18v6H3zM3 14h18v6H3zM6 7h1M6 17h1",
  gear: "M10 2h4l1 3 3 1 3-1 2 4-3 2v3l2 2-2 4-3-1-2 1-1 3h-4l-1-3-3-1-3 1-2-4 3-2v-3L1 9l2-4 3 1 3-1zM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  play: "M6 3 20 12 6 21Z",
  stop: "M5 5h14v14H5z",
  restart: "M3 4v6h6M3 10a9 9 0 1 1 1 7",
  save: "M4 3h13l4 4v14H3V3zM8 3v6h8V3m-9 18v-8h10v8",
  plus: "M12 4v16M4 12h16",
  download: "M12 3v12m-5-5 5 5 5-5M3 15v5h18v-5",
  upload: "M12 16V3m-5 5 5-5 5 5M3 15v5h18v-5",
  trash: "M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15m-7 4v7m4-7v7",
  search: "M18 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 5 6",
  close: "M5 5l14 14M5 19 19 5",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  check: "M4 12l5 5L20 6",
  pulse: "M2 12h5l3-8 4 16 3-8h5",
  pen: "M4 16 16 4l4 4L8 20H4zM13 7l4 4",
  folder: "M3 5h7l3 3h8v12H3z",
};
const icon = (k) =>
  `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="${symbols[k]}"/></svg>`;
const screens = {
  home: ["Overview", "home"],
  console: ["Live console", "terminal"],
  jobs: ["Schedules", "clock"],
  backups: ["Backups", "archive"],
  mods: ["Mod manager", "box"],
  config: ["Mod settings", "sliders"],
  server: ["Server settings", "server"],
  servers: ["Servers", "server"],
  setup: ["Wrapper settings", "gear"],
};
const button = (label, what, ic = "", cls = "", attr = "") =>
  `<button type="button" data-do="${esc(what)}" class="${cls}" ${attr}>${ic ? icon(ic) : ""}${esc(label)}</button>`;
const ib = (title, action, ic) =>
  button("", action, ic, "icon", `aria-label="${esc(title)}" title="${esc(title)}"`);
const search = (id, ph) =>
  `<label class="search">${icon("search")}<input id="${id}" type="search" aria-label="${esc(ph)}" placeholder="${esc(ph)}"></label>`;
const pretty = (x) =>
  String(x ?? "")
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/([A-Z])([A-Z][a-z])/g, "$1 $2")
    .replace(/[_-]/g, " ")
    .replace(/^\w/, (m) => m.toUpperCase());
const when = (t) =>
  t
    ? new Date(t * 1000).toLocaleString(undefined, {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "—";
const bytes = (n) =>
  n < 1024
    ? n + " B"
    : n < 1048576
      ? Math.round(n / 1024) + " KB"
      : n < 1073741824
        ? (n / 1048576).toFixed(1) + " MB"
        : (n / 1073741824).toFixed(2) + " GB";
const timefmt = (n) =>
  [Math.floor(n / 3600), Math.floor(n / 60) % 60, n % 60]
    .map((i) => String(i).padStart(2, "0"))
    .join(":");
const blank = (title, help) => `<div class="blank"><b>${esc(title)}</b><p>${esc(help)}</p></div>`;
const heading = (title, copy, actions = "") =>
  `<div class="heading"><div><h1>${title}</h1><p>${copy}</p></div><div class="tools">${actions}</div></div>`;
let token = location.hash.slice(1) || sessionStorage.getItem("sk") || "";
if (location.hash) {
  sessionStorage.setItem("sk", token);
  history.replaceState({}, "", location.pathname);
}
let page = "home",
  state,
  mods = [],
  configNames = [],
  logs = [],
  seq = 0,
  timer,
  dirty = false,
  polling = false,
  modFilter = "all";
const handle = {},
  commands = [];
let commandIndex = 0;
function toast(msg, error = false) {
  ($("modal").open ? $("modal") : document.body).append($("toast"));
  $("toast").hidden = false;
  $("toast").className = error ? "bad" : "";
  $("toast").textContent = msg;
  clearTimeout(timer);
  timer = setTimeout(() => ($("toast").hidden = true), error ? 8000 : 4000);
}
let serverId = sessionStorage.getItem("server:" + token) || "";
async function api(path, body, file = false, target = serverId) {
  const opt = { headers: { "X-StoryKeeper": token } };
  if (target) opt.headers["X-Server"] = target;
  if (body !== undefined) {
    opt.method = "POST";
    if (body instanceof FormData) opt.body = body;
    else {
      opt.headers["Content-Type"] = "application/json";
      opt.body = JSON.stringify(body);
    }
  }
  const r = await fetch("/api/" + path, opt);
  if (!r.ok) {
    const msg = (await r.json().catch(() => ({}))).error || "Request failed";
    if (msg.startsWith("Unknown server.") && path.startsWith("state?") && serverId) {
      sessionStorage.removeItem("server:" + token);
      location.reload();
    }
    throw Error(msg);
  }
  if (file) return r.blob();
  return r.json();
}
async function download(path, name) {
  saveBlob(await api(path, undefined, true), name);
}
function saveBlob(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}
function modal(title, body, ok, submit, danger = false) {
  $("content").innerHTML =
    `<form id="prompt"><div class="row"><h2>${esc(title)}</h2>${ib("Close", "cancel", "close")}</div>${body}<div class="tools end">${button("Cancel", "cancel")}<button class="${danger ? "danger" : "primary"}" type="submit">${esc(ok)}</button></div></form>`;
  $("modal").showModal();
  $("prompt").onsubmit = async (e) => {
    e.preventDefault();
    const b = e.submitter;
    if (b) b.disabled = true;
    try {
      await submit();
      $("modal").close();
    } catch (err) {
      toast(err.message, true);
    } finally {
      if (b) b.disabled = false;
    }
  };
}
handle.cancel = () => $("modal").close();
$("modal").onclose = () => document.body.append($("toast"));
function ask(title, body, action, fn, danger = false) {
  modal(title, `<p>${esc(body)}</p>`, action, fn, danger);
}
function nav() {
  $("links").innerHTML = Object.entries(screens)
    .slice(0, -2)
    .map(
      ([id, [title, k]], i) =>
        (i === 0 ? "<small>OPERATIONS</small>" : i === 4 ? "<small>CONFIGURATION</small>" : "") +
        `<button data-go="${id}">${icon(k)}${title}${id == "mods" ? '<span id="modcount"></span>' : ""}</button>`,
    )
    .join("");
  $("fleetLink").innerHTML = icon("server") + "Servers" + '<span id="fleetNum"></span>';
  $("gear").innerHTML = icon("gear") + "Wrapper settings";
}
async function refreshLists() {
  [mods, configNames] = await Promise.all([api("mods"), api("configs")]);
  $("modcount").textContent = mods.length;
}
async function refresh() {
  if (polling) return;
  polling = true;
  try {
    const r = await api("state?after=" + seq);
    if (state && (state.profile !== r.profile || r.seq < seq)) {
      logs = [];
      seq = 0;
      await refreshLists();
    }
    if (state && state.status !== r.status && ["online", "offline"].includes(r.status))
      await refreshLists();
    state = r;
    serverId = r.id;
    sessionStorage.setItem("server:" + token,serverId);
    renderSwitcher();
    renderUpdates();
    if (page==="servers" && $("serverCards")) renderServers();
    seq = r.seq;
    logs = logs.concat(r.logs).slice(-1200);
    $("connection").innerHTML =
      `<span class="dot ${r.status}"></span>${pretty(r.status)}<span class="sep"></span><span class="hosttime">${esc(r.hosttime)}</span>`;
    if (page === "home" && $("overview") && !q("#overview button:hover, #overview button:focus-visible"))
      dashboard();
    if ($("lines") && r.logs.length) renderLog();
    if (page === "backups" && $("archives")) archives();
    if (page === "jobs" && $("jobsList") && document.activeElement?.tagName !== "BUTTON") jobList();
    if ($("cfgSave")) cfgButtons();
  } catch (e) {
    $("connection").textContent = "Disconnected";
    if (!state) throw e;
  } finally {
    polling = false;
  }
}
function go(dest) {
  if (dirty && !confirm("Discard unsaved configuration changes?")) return;
  dirty = false;
  page = dest;
  document.body.classList.remove("menu");
  qa("[data-go]").forEach((b) => b.classList.toggle("active", b.dataset.go === dest));
  $("crumb").innerHTML =
    `<span>Server manager</span><span class="slash">/</span><b>${screens[dest][0]}</b>`;
  $("page").innerHTML = "";
  window.scrollTo(0, 0);
  ({
    servers: serversView,
    home: homeView,
    console: consoleView,
    backups: backupView,
    jobs: jobsView,
    mods: modView,
    setup: setupView,
    config: configView,
    server: configView,
  })[dest]();
}
async function act(action, command = "") {
  const r = await api("action", { action, command });
  toast(r.message);
  await refresh();
}
function controls() {
  const { status, busy } = state,
    on = status === "online",
    off = status === "offline",
    btn = (t, k, c, ok, kind = "") => button(t, "act:" + k, c, kind, ok ? "" : "disabled");
  return `${off ? btn("Start server", "start", "play", !busy, "sun") : btn(status === "starting" ? "Starting…" : "Stop server", "stop", "stop", on || status === "starting", "sun")}
 ${btn("Save", "save", "save", on && !busy)}${btn("Backup", "backup", "archive", (off || on) && !busy)}${btn("Restart", "restart", "restart", on && !busy)}`;
}
function homeView() {
  $("page").innerHTML =
    `<div id="overview"></div><div class="columns"><article class="terminal panel"><div class="row"><h2>${icon("terminal")}Live console</h2><button class="link" data-go="console">Expand ${icon("arrow")}</button></div>${terminal()}</article><div class="stack"><article class="panel"><div class="row"><h2>Up next</h2>${ib("New schedule", "newjob", "plus")}</div><div id="upcoming"></div></article><article class="panel"><div class="row"><h2>Recent activity</h2>${icon("pulse")}</div><div id="recent"></div></article></div></div>`;
  dashboard();
  wireConsole();
}
function dashboard() {
  const {
    status,
    world,
    uptime,
    memory,
    cpu,
    lastsave,
    backups,
    jobs,
    name,
    configured,
    busy,
  } = state;
  const cards = [
    ["clock", "Uptime", timefmt(uptime)],
    ["pulse", "Server CPU", cpu + "%"],
    ["server", "Memory", bytes(memory)],
    ["archive", "Last backup", when(backups[0]?.ts)],
  ];
  $("overview").innerHTML =
    `<div class="hero"><div class="badge"><span class="dot ${status}"></span>${esc(busy || pretty(status))}</div>
 <h1>${esc(configured ? name : "Welcome to StoryKeeper")}</h1><p>${configured ? esc(world) + " &nbsp; · &nbsp; " + forwardingButton(state.servers.find((s) => s.id === state.id)) : "Connect your Vintage Story server profile to get started."}</p>
 <div class="tools">${configured ? controls() : button("Create new server", "newserver", "plus", "sun") + button("Connect existing", "setup", "folder")}</div></div>
 <div class="metrics">${cards.map(([k, label, value]) => `<div class="metric"><div>${icon(k)}${label}</div><b>${esc(value)}</b></div>`).join("")}</div>`;
  const soon = jobs
    .filter((j) => j.enabled)
    .sort((a, b) => a.next - b.next)
    .slice(0, 3);
  $("upcoming").innerHTML = soon.length
    ? soon
        .map((j) => `<div class="listrow"><b>${esc(j.name)}</b><small>${when(j.next)}</small></div>`)
        .join("")
    : `<p class="muted">No upcoming events</p><button class="link" data-do="newjob">Schedule an action ${icon("arrow")}</button>`;
  $("recent").innerHTML = state.events
    .slice(0, 4)
    .map(
      (e) =>
        `<div class="listrow"><span>${esc(e.text)}</span><small>${new Date(e.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</small></div>`,
    )
    .join("");
}
function terminal() {
  return `<div id="lines" tabindex="0" aria-label="Console output"></div><form id="sendcmd"><span>›</span><input autocomplete="off" id="command" aria-label="Game command" placeholder="Enter a game command…"><button class="icon" aria-label="Send command">${icon("arrow")}</button></form>`;
}
function consoleView() {
  $("page").innerHTML =
    heading(
      "Live console",
      "Commands go directly to the game server.",
      button("Clear view", "clear") + button("Save world", "act:save", "save", "primary"),
    ) +
    `<article class="panel terminal full"><div class="row">${search("filter", "Filter output")}<label><input type="checkbox" id="follow" checked> Follow output</label></div>${terminal()}</article>`;
  $("filter").oninput = renderLog;
  wireConsole();
}
function renderLog() {
  const el = $("lines"),
    f = ($("filter")?.value || "").toLowerCase(),
    tail = $("follow")?.checked ?? true;
  const pos = el.scrollTop;
  const matches = logs
    .filter((l) => l.text.toLowerCase().includes(f))
    .slice(page === "home" ? -80 : -1000);
  el.innerHTML =
    matches
      .map(
        (l) =>
          `<div class="${/\b(error|fatal)\b/i.test(l.text) ? "red" : /warning/i.test(l.text) ? "gold" : l.text.startsWith("[StoryKeeper]") ? "teal" : ""}"><time>${new Date(l.ts * 1000).toTimeString().slice(0, 8)}</time>${esc(l.text.replace(/^\d+\.\d+\.\d+ \d+:\d+:\d+ /, ""))}</div>`,
      )
      .join("") || "<p>No matching log entries</p>";
  el.scrollTop = tail ? el.scrollHeight : pos;
}
function wireConsole() {
  renderLog();
  $("sendcmd").onsubmit = async (e) => {
    e.preventDefault();
    let c = $("command"),
      v = c.value.trim();
    if (!v) return;
    try {
      await act("command", v);
      commands.push(v);
      commandIndex = commands.length;
      c.value = "";
    } catch (err) {
      toast(err.message, true);
    }
  };
  $("command").onkeydown = (e) => {
    if (["ArrowUp", "ArrowDown"].includes(e.key)) {
      e.preventDefault();
      commandIndex = Math.max(
        0,
        Math.min(commands.length, commandIndex + (e.key === "ArrowUp" ? -1 : 1)),
      );
      e.target.value = commands[commandIndex] || "";
    }
  };
}
handle.clear = () => {
  logs = [];
  renderLog();
};
handle.setup = () => go("setup");
handle.act = (action) => {
  if (["stop", "restart"].includes(action))
    ask(
      pretty(action) + " server?",
      "The game will save and disconnect active players. " +
        (action === "restart" ? "StoryKeeper will start it again after a clean exit." : ""),
      pretty(action),
      () => act(action),
      true,
    );
  else return act(action);
};
