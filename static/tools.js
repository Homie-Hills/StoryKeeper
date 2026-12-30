function backupView() {
  $("page").innerHTML =
    heading(
      "Backups",
      "Create a restore point or download an existing one.",
      button("Schedule", "newjob:backup", "clock") +
        button("Back up now", "act:backup", "archive", "primary"),
    ) +
    `<div class="note" id="backupNote"></div><article class="panel"><div class="row"><h2>Backup library</h2><span id="volume"></span></div><div id="archives"></div></article><details class="panel"><summary>How to restore</summary><p>Stop the server. Keep a separate copy of your current profile. For a world backup, place a copy of the .vcdbs file into a separate profile’s Saves directory with the filename expected by that profile. For a full ZIP, extract it into a new empty data directory. Verify mods and settings before starting the restored copy. StoryKeeper never automatically expires backups.</p></details>`;
  archives();
}
function archives() {
  const online = state.status !== "offline";
  $("backupNote").textContent = state.busy
    ? state.busy + " in progress…"
    : online
      ? "Online backups use the game’s backup command and contain the current world. Stop the server to create a full profile ZIP."
      : "Offline backups include saves, mods, player data and settings. Logs, caches, links and backup folders are excluded.";
  $("volume").textContent = bytes(state.backups.reduce((a, b) => a + b.size, 0)) + " total";
  $("archives").innerHTML =
    state.backups
      .map(
        (b, i) =>
          `<div class="item">${icon("archive")}<div class="grow"><b>${esc(b.name)}</b><p class="muted">${when(b.ts)} · ${bytes(b.size)} · ${esc(b.path)}</p></div><span class="pill">${b.type === "profile" ? "Profile" : "World"}</span>${ib("Download", "getbackup:" + i, "download")}</div>`,
      )
      .join("") || blank("No backups yet", "Create a backup now or add a schedule.");
}
handle.getbackup = (i) => {
  const b = state.backups[i];
  return download("backup?type=" + b.type + "&name=" + encodeURIComponent(b.name), b.name);
};
const shortDays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const actions = {
  start: "Start server",
  save: "Save world",
  backup: "Create backup",
  restart: "Restart server",
  stop: "Stop server",
  command: "Console event",
};
function frequency(j) {
  if (j.repeat === "once") return "Once · " + j.at.replace("T", " ");
  if (j.repeat === "interval") return "Every " + j.minutes + " min";
  return (j.days.length === 7 ? "Daily" : j.days.map((d) => shortDays[d]).join(", ")) + " · " + j.at;
}
function jobsView() {
  $("page").innerHTML =
    heading(
      "Schedules",
      "Automate tasks using the host’s local time.",
      button("New schedule", "newjob", "plus", "primary"),
    ) +
    `<div class="quick">${["backup", "save", "restart", "command"].map((k, i) => button(actions[k], "newjob:" + k, ["archive", "save", "restart", "terminal"][i])).join("")}</div>
 <article class="panel"><div class="row"><h2>Scheduled actions</h2><span class="muted">Host time · ${esc(state.hosttime)}</span></div><div id="jobsList"></div></article>
 <p class="muted">The scheduler runs while StoryKeeper is open. Jobs missed by more than 90 seconds are skipped. Schedule announcements before restarts as separate console events.</p>`;
  jobList();
}
function jobList() {
  $("jobsList").innerHTML =
    state.jobs
      .map(
        (j) => `<div class="item">
 <button class="switch ${j.enabled ? "on" : ""}" role="switch" aria-checked="${j.enabled}" aria-label="Enable ${esc(j.name)}" data-do="toggle:${j.id}"></button>
 <div class="grow"><b>${esc(j.name)}</b><p>${actions[j.action]} · ${esc(frequency(j))}</p>${j.result ? `<small>${when(j.last)} · ${esc(j.result)}</small>` : ""}</div>
 <div class="next">${j.enabled ? "Next run<br>" + when(j.next) : "Paused"}</div>
 ${ib("Edit", "edit:" + j.id, "pen")}${ib("Delete", "deljob:" + j.id, "trash")}</div>`,
      )
      .join("") ||
    blank("Your schedule is clear", "Choose a quick action above or create your own event.");
}
function byId(id) {
  return state.jobs.find((j) => j.id === id);
}
async function updateJob(job) {
  await api("jobs", job);
  await refresh();
  if (page === "jobs") jobList();
  toast("Schedule updated");
}
handle.toggle = (id) => updateJob({ ...byId(id), enabled: !byId(id).enabled });
handle.deljob = (id) =>
  ask("Delete schedule?", byId(id).name, "Delete", () => updateJob({ id, remove: true }), true);
handle.edit = (id) => jobForm(byId(id));
handle.newjob = (key) =>
  jobForm({
    action: key || "backup",
    days: [0, 1, 2, 3, 4, 5, 6],
    enabled: true,
    repeat: key === "save" ? "interval" : "weekly",
  });
function options(values, current) {
  return Object.entries(values)
    .map(
      ([key, name]) =>
        `<option value="${esc(key)}" ${key === current ? "selected" : ""}>${esc(name)}</option>`,
    )
    .join("");
}
function jobForm(j) {
  modal(
    j.id ? "Edit schedule" : "New schedule",
    `<label>Event name<input id="jobName" maxlength="85" required value="${esc(j.name || actions[j.action])}"></label>
 <div class="two"><label>Action<select id="verb">${options(actions, j.action)}</select></label>
 <label>Repeat<select id="repeat">${options({ interval: "Every N minutes", weekly: "Days of the week", once: "Once" }, j.repeat)}</select></label></div>
 <label id="intervalBox">Interval in minutes<input type="number" min="1" max="525600" id="minutes" value="${j.minutes || 30}"></label>
 <label id="atBox">Host time<input id="at"></label>
 <div class="days" id="week">${shortDays.map((d, i) => `<label><input type="checkbox" value="${i}" ${j.days.includes(i) ? "checked" : ""}><span>${d}</span></label>`).join("")}</div>
 <label id="cmdBox">Game commands · one per line<textarea id="cmd" rows="4" placeholder="/announce Market opens in five minutes">${esc(j.command || "")}</textarea></label>
 <label class="check"><input id="enabled" type="checkbox" ${j.enabled ? "checked" : ""}> Enabled</label>`,
    "Save schedule",
    () =>
      updateJob({
        id: j.id,
        name: $("jobName").value,
        action: $("verb").value,
        repeat: $("repeat").value,
        at: $("at").value,
        minutes: $("minutes").value,
        days: qa("#week input:checked").map((x) => +x.value),
        enabled: $("enabled").checked,
        command: $("cmd").value,
      }),
  );
  function changeTime() {
    const f = $("repeat").value;
    $("intervalBox").hidden = f !== "interval";
    $("atBox").hidden = f === "interval";
    $("week").hidden = f !== "weekly";
    $("at").type = f === "once" ? "datetime-local" : "time";
    $("at").value = f === j.repeat && j.at ? j.at : f === "weekly" ? "04:00" : "";
    $("at").required = f !== "interval";
  }
  function changeVerb() {
    $("cmdBox").hidden = $("verb").value !== "command";
    $("cmd").required = !$("cmdBox").hidden;
    if (Object.values(actions).includes($("jobName").value))
      $("jobName").value = actions[$("verb").value];
  }
  $("repeat").onchange = changeTime;
  $("verb").onchange = changeVerb;
  changeTime();
  changeVerb();
}
function modView() {
  $("page").innerHTML =
    heading(
      "Mod manager",
      "Installed ZIPs and assemblies in this server’s Mods folder.",
      button("Export PDF", "pdf", "download") +
        button("Export links (.txt)", "links", "download") +
        button("Paste ModDB links", "paste", "plus", "primary"),
    ) +
    `<div id="modUpdates"></div><div id="importPanel" hidden></div><input id="files" type="file" accept=".zip" multiple hidden><button class="drop" id="drop" data-do="add">${icon("upload")}<span><b>Drop mod ZIPs here</b> or browse files<small>Install trusted files only. Mods can execute code on the host.</small></span></button>
 <div class="toolbar">${search("modSearch", "Search mods or authors")}<select id="side" aria-label="Filter by side">${options({ all: "All sides", Universal: "Universal", Server: "Server", Client: "Client", Unknown: "Unknown" }, modFilter)}</select><b id="shown"></b></div>
 <div class="panel table" id="modRows"></div><p class="muted">Keep player copies and any separate pack manifests in sync. Changes here affect this server’s Mods folder only.</p>`;
  renderUpdates();
  resumePlan();
  $("modSearch").oninput = modRows;
  $("side").onchange = (e) => {
    modFilter = e.target.value;
    modRows();
  };
  $("files").onchange = (e) => stageFiles([...e.target.files]);
  const dz = $("drop");
  dz.ondragover = (e) => {
    e.preventDefault();
    dz.classList.add("over");
  };
  dz.ondragleave = () => dz.classList.remove("over");
  dz.ondrop = (e) => {
    e.preventDefault();
    dz.classList.remove("over");
    stageFiles([...e.dataTransfer.files]);
  };
  modRows();
}
function modRows() {
  const text = $("modSearch").value.toLowerCase();
  let count = 0;
  $("modRows").innerHTML =
    `<div class="modrow titles"><span>MOD NAME</span><span>VERSION</span><span>SIDE</span><span>SIZE</span></div>` +
    mods
      .map((m, i) => {
        if (
          (modFilter !== "all" && m.side !== modFilter) ||
          ![m.name, m.id, m.file, m.author].join(" ").toLowerCase().includes(text)
        )
          return "";
        count++;
        return `<div class="modrow"><div><b>${esc(m.name)}</b><small title="${esc(m.file)}">${esc(m.author || m.file)}</small>${m.warning ? `<small class="warn">${esc(m.warning)}</small>` : ""}</div><span>${esc(m.version)}</span><span><span class="pill">${esc(m.side)}</span></span><span>${bytes(m.size)}</span>${ib("Remove " + m.name, "remove:" + i, "trash")}</div>`;
      })
      .join("");
  if (!count) $("modRows").innerHTML = blank("No matching files", "Add a ZIP or change your search.");
  $("shown").textContent = count + " of " + mods.length;
}
function stageFiles(items) {
  if (!items.length) return;
  if (state.status !== "offline") return toast("Stop the server to install mods.", true);
  if (items.some((f) => !f.name.toLowerCase().endsWith(".zip")))
    return toast("Only mod ZIP files are supported.", true);
  ask(
    "Install " + items.length + " mod file(s)?",
    items.map((x) => x.name).join(", ") +
      ". Only install files you trust. The server will load these on its next start.",
    "Install",
    async () => {
      const data = new FormData();
      items.forEach((f) => data.append("files", f));
      const r = await api("mods", data);
      await refreshLists();
      modView();
      toast(r.message);
    },
  );
}
handle.add = () => {
  $("files").value = "";
  $("files").click();
};
handle.pdf = () => exportMods("pdf");
handle.links = () => exportMods("links");
async function exportMods(format) {
  const button = q(`[data-do="${format}"]`);
  const label = button.innerHTML;
  button.disabled = true;
  button.textContent = "Looking up ModDB pages…";
  try {
    if (format === "pdf") return await download("report", "StoryKeeper-mods.pdf");
    const { text, count, missing, status, limit } = await api("report/links");
    if (!button.isConnected) return;
    if (status === "offline") return toast("ModDB is offline and no catalog is cached. Try again later.", true);
    if (!count)
      return toast(missing.length ? "No installed files have a unique ModDB match." : "No mods to export.", true);
    const warnings = [
      status === "stale" && "ModDB is offline. These links use an older catalog.",
      count > limit && `Paste in smaller groups. The importer accepts ${limit} projects including dependencies per batch.`,
      missing.length && `Skipped ${missing.length} files without a unique ModDB match. ${missing.map(esc).join(", ")}`,
    ].filter(Boolean);
    modal(
      "Export ModDB links",
      `<p>Paste these ${count} project link${count === 1 ? "" : "s"} into <b>Mod manager → Paste ModDB links</b>. The target server chooses compatible versions, which may differ from yours.</p>
      ${warnings.map((w) => `<div class="note">${w}</div>`).join("")}
      <textarea id="exportText" rows="7" readonly spellcheck="false" aria-label="Exported ModDB links">${esc(text)}</textarea>
      <button type="button" class="link" id="copyLinks">Copy links</button>`,
      "Download .txt",
      () => saveBlob(new Blob([text], { type: "text/plain;charset=utf-8" }), "StoryKeeper-mod-links.txt"),
    );
    $("copyLinks").onclick = async () => {
      try {
        await navigator.clipboard.writeText(text);
        toast("ModDB links copied");
      } catch {
        $("exportText").select();
        toast("Links selected. Press Ctrl+C to copy.");
      }
    };
  } finally {
    button.innerHTML = label;
    button.disabled = false;
  }
}
handle.remove = (i) => {
  const m = mods[i],
    deps = mods.filter((k) => k.deps.includes(m.id)).map((k) => k.name);
  ask(
    "Remove " + m.name + "?",
    m.file +
      " will leave the Mods folder. A recovery copy stays in StoryKeeper storage." +
      (deps.length ? " Required by " + deps.join(", ") + "." : ""),
    "Remove mod",
    async () => {
      const r = await api("remove", { file: m.file, stamp: m.stamp });
      await refreshLists();
      modView();
      toast(r.message);
    },
    true,
  );
};
function setupView() {
  const startup = state.startup || {};
  $("page").innerHTML =
    heading(
      "Wrapper settings",
      "Manage the local server process and startup behavior.",
      button("Create new server", "newserver", "plus", "primary")+button("Exit StoryKeeper", "exit", "close"),
    ) +
    `<div id="wrapperUpdates"></div><div class="settingsgrid"><article class="panel form"><h2>${icon("folder")}Connect existing server</h2>
 <p>Use a dedicated profile with its own serverconfig.json. Stop other copies of the server before connecting.</p>
 <label>Server profile or pack folder<input id="profile" value="${esc(state.configured ? state.profile : "")}" placeholder="Path to Profile"></label>
 <label>Vintage Story installation<input id="game" value="${esc(state.game)}"></label>
 <p>StoryKeeper storage<br><span class="mono">${esc(state.storage)}</span></p>
 ${button("Connect profile", "connect", "check", "primary")}</article>
 <article class="panel form"><h2>${icon("play")}Windows startup</h2>
 <p>Start StoryKeeper in the background with Task Scheduler. Open StoryKeeper again to view its dashboard.</p>
 <fieldset ${!state.windows ? "disabled" : ""}>
 <label>Start StoryKeeper<select id="startup">${options({ off: "Manually", boot: "When Windows starts", login: "When I sign in" }, startup.mode || "off")}</select></label>
 <label class="check"><input type="checkbox" id="auto" ${startup.auto ? "checked" : ""}> Start servers automatically</label>
 <div id="bootServers">${state.servers.map(s=>`<label class="check"><input type="checkbox" name="boot" value="${esc(s.id)}" ${(startup.targets||[state.id]).includes(s.id)?"checked":""}> ${esc(s.name)} · ${esc(s.port)}</label>`).join("")}</div>
 <p id="bootHelp"></p>${button("Save startup settings", "startup", "save", "primary")}</fieldset>
 ${state.windows ? "" : "<small>Task Scheduler is available on Windows hosts only.</small>"}</article></div>`;
  renderUpdates();
  $("startup").onchange = () => {
    const mode = $("startup").value;
    $("auto").disabled = mode === "off";
    $("bootServers").hidden = mode==="off" || !$("auto").checked;
    $("bootHelp").textContent =
      mode === "boot"
        ? "Starts 45 seconds after boot. Use local paths. Registration may need administrator approval. Passwordless tasks have limited network access."
        : mode === "login"
          ? "Runs in your Windows user session after sign-in."
          : "No automatic start. Saving removes this instance’s task.";
  };
  $("auto").onchange=$("startup").onchange;
  $("startup").onchange();
}
handle.exit = () =>
  ask(
    "Exit StoryKeeper?",
    "Scheduled actions will pause until you reopen StoryKeeper.",
    "Exit",
    async () => {
      const r = await api("exit", {});
      clearInterval(pollTimer);
      $("shell").hidden = true;
      $("exitMessage").textContent = r.message;
    },
  );
handle.connect = async () => {
  const r = await api("setup", { profile: $("profile").value, game: $("game").value });
  selectServer(r.id);
};
handle.startup = async () => {
  const r = await api("startup", {
    targets: qa('input[name="boot"]:checked').map(el=>el.value),
    mode: $("startup").value,
    auto: $("auto").checked && !$("auto").disabled,
  });
  toast(r.message);
  await refresh();
};
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b || b.disabled) return;
  if (b.dataset.go) return go(b.dataset.go);
  if (!b.dataset.do) return;
  const [k, arg] = b.dataset.do.split(":");
  try {
    await handle[k](arg);
  } catch (ex) {
    toast(ex.message, true);
  }
});
window.onbeforeunload = (e) => {
  if (dirty) {
    e.preventDefault();
    e.returnValue = "";
  }
};
$("hamburger").onclick = () => document.body.classList.toggle("menu");
let pollTimer;
async function init() {
  nav();
  try {
    await refresh();
    await refreshLists();
    go(state.configured ? "home" : "servers");
    pollTimer = setInterval(refresh, 2500);
  } catch (e) {
    $("page").innerHTML =
      heading(
        "Open StoryKeeper",
        "Use the private link from your running wrapper. An old key expires after restart.",
      ) +
      `<article class="panel form"><label>Access key or local link<input type="password" id="key"></label>${button("Connect", "unlock", "check", "primary")}</article>`;
    toast(e.message, true);
  }
}
handle.unlock = () => {
  sessionStorage.setItem("sk", $("key").value.trim().split("#").pop());
  location.reload();
};
document.addEventListener("DOMContentLoaded", init);
