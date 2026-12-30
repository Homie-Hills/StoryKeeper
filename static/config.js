"use strict";
let cfg = null,
  view = "fields",
  fileChoice = "",
  fields = [],
  cfgPage = 0,
  cfgRev = 0;
const serverDoc = "serverconfig.json";
// Only accept unambiguous scalar assignments. Preserve comments, layout and line endings.
function readAssignments(doc) {
  if (doc.style !== "text" || !/\.(ini|cfg|conf)$/i.test(doc.name)) return;
  let section = "General";
  const value = Object.create(null),
    lines = doc.raw.split(/(\r\n|\r|\n)/),
    parts = [];
  for (let i = 0; i < lines.length; i += 2) {
    const line = lines[i],
      t = line.trim();
    if (!t || /^[;#]/.test(t)) continue;
    const group = t.match(/^\[([^\]]+)\]$/);
    if (group) {
      section = group[1];
      continue;
    }
    const pair = line.match(/^(\s*([^;#=\s][^=]*?)\s*=\s*)(.*?)(\s+[;#].*|\s*)$/);
    if (!pair) return;
    const [, prefix, key, raw, tail] = pair;
    const parent = (value[section] ??= Object.create(null));
    if (Object.hasOwn(parent, key)) return;
    const number = /^-?(0|[1-9]\d*)(\.\d+)?$/.test(raw) && Number.isFinite(+raw);
    const old = (parent[key] = number ? Number(raw) : raw);
    parts.push({ i, parent, key, prefix, tail, old });
  }
  if (parts.length) Object.assign(doc, { style: "ini", value, lines, parts });
}
function serialize() {
  if (cfg.pendingWorld && Object.keys(cfg.pendingWorld).length)
    cfg.value.WorldConfig.WorldConfiguration = cfg.pendingWorld;
  if (cfg.style !== "ini") return JSON.stringify(cfg.value, null, 2) + "\n";
  const lines = [...cfg.lines];
  for (const { i, parent, key, prefix, tail, old } of cfg.parts) {
    if (parent[key] !== old) lines[i] = prefix + parent[key] + tail;
  }
  return lines.join("");
}
const hints = {
  Port: "For internet hosting behind a router, forward this port for both TCP and UDP to the server PC. Keep the dashboard private.",
  Ip: "127.0.0.1 accepts local connections only. To host for others, use this PC’s LAN address. An unset address listens on all interfaces.",
  MaxClients: "Maximum number of players allowed online.",
  PassTimeWhenEmpty: "Advance the calendar with no connected players.",
  ServerName: "Shown in the multiplayer server list.",
  WhitelistMode: "Require approved players to join.",
  VerifyPlayerAuth: "Verify player accounts through Vintage Story.",
  AdvertiseServer: "List this server in the public directory.",
  UtcOffsetMinutes: "Minutes from UTC. For UTC−05:00 use −300.",
  MaxChunkRadius: "Maximum client view range in chunks.",
  daysPerMonth: "System Sync uses 31 date slots per month.",
  earthRocks: "Regional uses Earth’s rock regions.",
  earthOreDeposits: "Available choices come from the installed Earth release.",
  spawnRadius: "Distance in blocks from the shared starting point.",
};
function configView() {
  cfg = null;
  view = "fields";
  fields = [];
  cfgPage = 0;
  const isServer = page === "server";
  $("page").innerHTML =
    heading(
      isServer ? "Server settings" : "Mod settings",
      isServer
        ? "Edit server options and world rules for this profile."
        : "Controls are generated from this profile’s configuration files.",
      button("Rescan", "rescan", "restart"),
    ) +
    `<div class="editor"><article class="panel files">${search("fileSearch", "Find a file")}<div id="fileList"></div></article>
 <article class="panel edit"><div id="editorBody"></div></article></div>`;
  $("fileSearch").oninput = drawFiles;
  const list = configNames.filter((n) => n.startsWith("ModConfig/") !== isServer);
  fileChoice = isServer ? serverDoc : list.includes(fileChoice) ? fileChoice : list[0];
  drawFiles();
  if (fileChoice && state.configured) loadConfig(fileChoice);
  else
    $("editorBody").innerHTML = blank(
      "No configuration files found",
      "Connect a profile and start the game server once so mods can generate their default files.",
    );
}
function drawFiles() {
  const term = $("fileSearch").value.toLowerCase();
  const valid = configNames.filter(
    (n) => n.startsWith("ModConfig/") === (page === "config") && n.toLowerCase().includes(term),
  );
  $("fileList").innerHTML =
    valid
      .map(
        (n) =>
          `<button data-do="file:${configNames.indexOf(n)}" class="${fileChoice === n ? "chosen" : ""}" title="${esc(n)}">${icon("sliders")}<span>${esc(n.replace(/^ModConfig\//, "").replace(/\.json$/i, ""))}</span></button>`,
      )
      .join("") || '<p class="muted">No files found</p>';
}
handle.rescan = async () => {
  if (dirty && !confirm("Discard unsaved changes?")) return;
  dirty = false;
  await refreshLists();
  configView();
};
handle.file = (i) => loadConfig(configNames[i]);
async function loadConfig(name) {
  if (dirty && !confirm("Discard unsaved changes?")) return;
  dirty = false;
  fileChoice = name;
  drawFiles();
  const rev = ++cfgRev;
  $("editorBody").innerHTML = '<p class="muted">Reading settings…</p>';
  try {
    const data = await api("config?name=" + encodeURIComponent(name));
    if (rev !== cfgRev || !$("editorBody")) return;
    cfg = data;
    cfgPage = 0;
    readAssignments(cfg);
    cfg.precision = Object.values(flattenNumbers(cfg.value)).some(
      (n) => Number.isInteger(n) && !Number.isSafeInteger(n),
    );
    view = cfg.style === "text" || cfg.precision ? "raw" : "fields";
    cfg.original = structuredClone(cfg.value);
    cfg.source = cfg.raw;
    cfg.rawChanged = false;
    buildEditor();
  } catch (e) {
    if (rev === cfgRev && $("editorBody"))
      $("editorBody").innerHTML = blank("Could not read file", e.message);
  }
}
function flattenNumbers(x) {
  if (typeof x === "number") return [x];
  return x && typeof x === "object" ? Object.values(x).flatMap(flattenNumbers) : [];
}
function listFields() {
  fields = [];
  const rules = cfg.name === serverDoc ? cfg.value?.WorldConfig : null;
  cfg.pendingWorld =
    rules && typeof rules === "object" && rules.WorldConfiguration == null ? Object.create(null) : null;
  const world = rules?.WorldConfiguration ?? cfg.pendingWorld;
  function add(parent, key, path, schema, implicit = false) {
    const value = implicit ? schema.default : parent[key],
      title = String(key),
      direct = parent === world;
    let desc = hints[key] || "";
    if (title === "Value" && parent.Description)
      desc = String(parent.Description) + " " + (parent.Limits || "");
    if (parent[title + "Comment"]) desc = String(parent[title + "Comment"]);
    if (parent[title + "Description"]) desc = String(parent[title + "Description"]);
    let section = path.slice(0, -1).join(" › ") || "General";
    if (direct)
      section =
        "World · " +
        ({
          survivalchallenges: "Survival challenges",
          spawnndeath: "Spawn and death",
          worldgen: "World generation",
        }[schema.category] || pretty(schema.category || "Settings"));
    else if (cfg.name === serverDoc && path.length === 1) {
      section =
        /pass|ip$|^port|client|advertise|whitelist|upnp|hosted|auth|packet|role|flood|connection|chat|serverurl/i.test(
          title,
        )
          ? "Network & access"
          : /chunk|tick|spawn|memory|disk|log|repair|corruption|debug/i.test(title)
            ? "Simulation & maintenance"
            : "General";
    }
    const old = path.reduce((o, k) => o?.[k], cfg.original);
    const label = title === "Value" && path.length > 1 ? String(path[path.length - 2]) : title;
    fields.push({
      parent,
      key,
      path,
      section,
      label,
      desc,
      schema,
      implicit,
      old,
      search: (
        path.join(" ") +
        " " +
        pretty(label) +
        " " +
        desc +
        " " +
        section +
        " " +
        String(value)
      ).toLowerCase(),
    });
  }
  function walk(parent, path) {
    for (const [key, val] of Object.entries(parent)) {
      if (parent === rules && key === "WorldConfiguration" && cfg.pendingWorld) continue;
      if (val && typeof val === "object") {
        walk(val, [...path, key]);
        continue;
      }
      if (
        (key === "Description" && "Value" in parent) ||
        (key === "Limits" && "Value" in parent) ||
        (key === "Default" && "Value" in parent)
      )
        continue;
      if (/(Comment|Description)$/.test(key) && key.replace(/(Comment|Description)$/, "") in parent)
        continue;
      add(parent, key, [...path, key], parent === world ? cfg.schema[key] || {} : {});
    }
  }
  if (cfg.value && typeof cfg.value === "object") walk(cfg.value, []);
  if (world && typeof world === "object") {
    for (const [key, s] of Object.entries(cfg.schema)) {
      if (
        !Object.hasOwn(world, key) &&
        s.default !== undefined &&
        s.default !== null &&
        typeof s.default !== "object"
      )
        add(world, key, ["WorldConfig", "WorldConfiguration", key], s, true);
    }
  }
  fields.sort((a, b) =>
    a.section === "General" && b.section !== "General"
      ? -1
      : b.section === "General" && a.section !== "General"
        ? 1
        : a.section.localeCompare(b.section, undefined, { numeric: true }),
  );
  fields.forEach((f, i) => (f.index = i));
}
function changed(f) {
  return f.implicit ? Object.hasOwn(f.parent, f.key) : f.parent[f.key] !== f.old;
}
function buildEditor() {
  const raw = view === "raw";
  listFields();
  const sections = [...new Set(fields.map((f) => f.section))];
  $("editorBody").innerHTML =
    `<div class="row filename"><div><small>${cfg.name === serverDoc ? "SERVER PROFILE" : "CONFIGURATION"}</small><h2>${esc(cfg.name.split("/").pop())}</h2></div>
 <div class="seg">${button("Fields", "fields", "", raw ? "" : "selected", cfg.style === "text" || cfg.precision ? "disabled" : "")}${button("Source", "source", "", raw ? "selected" : "")}</div></div>
 ${cfg.precision ? '<div class="note">Large integers detected. Source mode preserves exact digits.</div>' : cfg.style === "json5" ? '<div class="note">Saving field edits converts JSON5 to JSON and removes comments. A recovery copy is kept.</div>' : cfg.style === "text" ? '<div class="note">This file is not standard JSON. Edit its original text here.</div>' : ""}
 ${
   raw
     ? `<textarea spellcheck="false" aria-label="File contents" id="raw">${esc(cfg.raw)}</textarea>`
     : `<div class="toolbar filters">${search("keySearch", "Find a setting or value")}<select aria-label="Group" id="group"><option value="">All sections</option>${sections.length < 155 ? sections.map((s) => `<option>${esc(s)}</option>`).join("") : ""}</select><label class="check"><input id="onlyChanged" type="checkbox"> Changes</label></div>
 <div id="fieldList"></div><div id="pager" class="row"></div>`
 }
 <div class="editbar"><div id="pending"></div>${button("Discard", "discard")}<button class="primary" id="cfgSave" data-do="saveconfig">${icon("save")}Save changes</button></div>`;
  if (raw)
    $("raw").oninput = () => {
      cfg.raw = $("raw").value;
      dirty = cfg.raw !== cfg.source;
      cfgButtons();
    };
  else {
    for (const id of ["keySearch", "group", "onlyChanged"])
      $(id).oninput = () => {
        cfgPage = 0;
        drawFields();
      };
    drawFields();
  }
  cfgButtons();
}
function field(f) {
  const { key, schema: s, parent, old, index } = f,
    v = changed(f) || !f.implicit ? parent[key] : s.default;
  const name = pretty(f.label),
    secret = /password|token|secret|apikey/i.test(key);
  let vals = s.values?.length ? [...s.values] : null,
    names = vals ? [...(s.names || vals)] : null;
  if (cfg.name === serverDoc && key === "WhitelistMode") {
    vals = [0, 1, 2];
    names = ["Game default", "Open", "Whitelist only"];
  }
  if (key === "daysPerMonth" && vals && !vals.some((x) => x == 31)) {
    vals.push("31");
    names.push("31 · System Sync");
  }
  const attrs = `data-index="${index}" id="field${index}" aria-label="${esc(name)}"`;
  let input = "";
  if (typeof v === "boolean" || v === "true" || v === "false") {
    input = `<button role="switch" aria-checked="${String(v) === "true"}" class="switch ${String(v) === "true" ? "on" : ""}" ${attrs}></button>`;
  } else if (vals) {
    if (!vals.some((x) => String(x) === String(v))) {
      vals.unshift(v);
      names.unshift(v);
    }
    input = `<select ${attrs}>${vals.map((val, i) => `<option value="${esc(val)}" ${String(v) === String(val) ? "selected" : ""}>${esc(pretty(names[i] ?? val))}</option>`).join("")}</select>`;
  } else if (typeof v === "number") {
    input = `<input type="number" step="${esc(s.step || "any")}" ${s.min !== undefined ? 'min="' + esc(s.min) + '"' : ""} ${s.max !== undefined ? 'max="' + esc(s.max) + '"' : ""} value="${esc(v)}" ${attrs}>`;
  } else if (typeof v === "string" && v.includes("\n")) {
    input = `<textarea rows="3" ${attrs}>${esc(v)}</textarea>`;
  } else
    input = `<input type="${secret ? "password" : "text"}" value="${esc(v)}" autocomplete="off" ${v === null ? 'placeholder="Not set"' : ""} ${attrs}>`;
  return `<div class="field ${changed(f) ? "changed" : ""}" id="row${index}"><div><label for="field${index}">${esc(name)}</label>
 <small class="meta">${esc(key)} ${f.implicit ? " · Default" : ""}${s.onlyDuringWorldCreate ? " · New worlds" : ""}</small>
 ${f.desc ? `<p>${esc(f.desc)}</p>` : ""}</div><div class="val">${input}<button data-do="undo:${index}" class="icon undo" title="Revert this field" aria-label="Revert this field">${icon("restart")}</button></div></div>`;
}
function drawFields() {
  const term = $("keySearch").value.toLowerCase().trim(),
    group = $("group").value;
  const matches = fields.filter(
    (f) =>
      (!term || f.search.includes(term)) &&
      (!group || group === f.section) &&
      (!$("onlyChanged").checked || changed(f)),
  );
  cfgPage = Math.max(0, Math.min(cfgPage, Math.ceil(matches.length / 45) - 1));
  let section = "",
    html = "";
  for (const f of matches.slice(cfgPage * 45, cfgPage * 45 + 45)) {
    if (section !== f.section) {
      section = f.section;
      html += `<h3>${esc(section)}</h3>`;
    }
    html += field(f);
  }
  $("fieldList").innerHTML =
    html || blank("No matching settings", "Clear the filters or use Source to edit the full structure.");
  $("pager").innerHTML =
    `<small>${matches.length} options · Page ${cfgPage + 1} of ${Math.max(1, Math.ceil(matches.length / 45))}</small><div class="tools">${button("Previous", "prev", "", "", cfgPage === 0 ? "disabled" : "")}${button("Next", "next", "", "", (cfgPage + 1) * 45 >= matches.length ? "disabled" : "")}</div>`;
  for (const el of qa("[data-index]")) {
    const f = fields[+el.dataset.index],
      base = f.implicit ? f.schema.default : f.old;
    function change() {
      let v;
      if (el.tagName === "BUTTON") {
        v = el.getAttribute("aria-checked") !== "true";
        el.setAttribute("aria-checked", String(v));
        el.classList.toggle("on", v);
        if (typeof base === "string") v = String(v);
      } else if (typeof base === "number") {
        if (!el.value || !el.checkValidity()) {
          el.classList.add("invalid");
          dirty = true;
          cfgButtons();
          return;
        }
        v = Number(el.value);
        el.classList.remove("invalid");
      } else v = el.value === "" && base === null ? null : el.value;
      if (f.implicit && v === base) delete f.parent[f.key];
      else f.parent[f.key] = v;
      $("row" + f.index).classList.toggle("changed", changed(f));
      dirty = cfg.rawChanged || fields.some(changed);
      cfgButtons();
    }
    if (el.tagName === "BUTTON") el.onclick = change;
    else el.oninput = change;
  }
}
function cfgButtons() {
  if (!$("cfgSave")) return;
  const locked = state.status !== "offline" || !!state.busy;
  $("cfgSave").disabled = locked || !dirty || !!q(".invalid");
  $("pending").textContent = locked
    ? "Stop the server before saving"
    : q(".invalid")
      ? "Enter a valid number"
      : dirty
        ? view === "raw" || cfg.rawChanged
          ? "Unsaved changes"
          : fields.filter(changed).length + " changed"
        : "No unsaved changes";
}
handle.undo = (i) => {
  const f = fields[i];
  if (f.implicit) delete f.parent[f.key];
  else f.parent[f.key] = f.old;
  dirty = cfg.rawChanged || fields.some(changed);
  drawFields();
  cfgButtons();
};
handle.prev = () => {
  cfgPage--;
  drawFields();
  $("editorBody").scrollIntoView();
};
handle.next = () => {
  cfgPage++;
  drawFields();
  $("editorBody").scrollIntoView();
};
handle.discard = () => {
  dirty = false;
  return loadConfig(fileChoice);
};
handle.source = () => {
  if (view === "raw") return;
  if (q(".invalid")) return toast("Correct the invalid number first.", true);
  if (dirty) cfg.raw = serialize();
  view = "raw";
  buildEditor();
};
handle.fields = () => {
  if (view === "fields") return;
  if (cfg.style === "ini" && dirty)
    return toast("Save or discard these changes before switching to fields.", true);
  if (dirty) {
    try {
      const edited = JSON.parse(cfg.raw);
      if (flattenNumbers(edited).some((n) => Number.isInteger(n) && !Number.isSafeInteger(n)))
        return toast("Keep this file in Source mode to preserve large integers.", true);
      cfg.value = edited;
      cfg.rawChanged = true;
    } catch {
      return toast("Field editing requires valid JSON. Review the source.", true);
    }
  }
  cfgPage = 0;
  view = "fields";
  buildEditor();
};
handle.saveconfig = async () => {
  if (!dirty || q(".invalid")) return;
  const raw = view === "raw" ? cfg.raw : serialize();
  const r = await api("config", { name: cfg.name, rev: cfg.rev, raw });
  dirty = false;
  toast(r.message);
  await loadConfig(fileChoice);
  await refresh();
};
