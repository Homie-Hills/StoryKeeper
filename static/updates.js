"use strict";

function updatePanel(id, html) {
  const el = $(id);
  if (!el || el.dataset.snapshot === html) return;
  el.innerHTML = html;
  el.dataset.snapshot = html;
}

function renderUpdates() {
  const w = state.wrapper, u = state.updates;
  const notice = $("wrapperNotice");
  notice.hidden = !w.available;
  if (w.available) notice.textContent = "Update to v" + w.latest;
  const badge = $("modcount");
  badge.classList.toggle("hasUpdates", !!u.items.length);
  badge.textContent = u.items.length ? "↑ " + u.items.length : mods.length;
  badge.title = u.items.length ? u.items.length + " mod updates available" : "Installed mods";
  if ($("wrapperUpdates")) {
    const active = state.installing || state.servers.some((s) => s.status !== "offline" || s.busy);
    const pending = ["checking", "installing"].includes(w.status);
    const text = w.status === "checking" ? "Checking GitHub…"
      : w.status === "installing" ? "Downloading and verifying Windows update…"
      : w.status === "error" ? "GitHub check failed · " + w.error
      : w.available ? `Version ${w.latest} available${w.preview ? " · Preview" : ""}${active ? " · Stop all servers before updating" : ""}`
      : w.status === "ready" ? "Up to date · Checked " + when(w.checked)
      : "Checks GitHub when StoryKeeper launches.";
    updatePanel("wrapperUpdates", `<article class="panel updateBox">
      <div class="updateBar"><div><h2>${icon("download")}StoryKeeper ${esc(w.current)}</h2><p role="status">${esc(text)}</p></div>
      <div class="tools"><a href="https://github.com/Homie-Hills/StoryKeeper/releases" target="_blank" rel="noreferrer">Releases</a>
      ${button("Check for updates", "checkwrapper", "restart", "", pending ? "disabled" : "")}
      ${w.available && w.supported ? button("Update to v" + w.latest, "selfupdate", "download", "primary", pending || active ? "disabled" : "") : ""}</div></div>
      ${!w.supported ? "<small>In-place updates require the Windows executable. Source users can update through Git.</small>" : ""}</article>`);
  }
  if (!$("modUpdates") || !state.configured) return;
  const pending = ["checking", "installing"].includes(u.status);
  const mismatch = u.target && u.target !== state.gameVersion;
  const blocked = mismatch || state.status !== "offline" || state.busy || pending;
  const mode = u.choice ? "On launch · " + (u.choice === "latest" ? "Latest stable" : "Pinned to " + u.choice) : "Manual checks";
  const title = u.status === "checking" ? "Checking ModDB" + (u.total ? ` · ${u.progress} of ${u.total}` : "…")
    : u.status === "installing" ? "Verifying and installing updates…"
    : u.status === "ready" ? (u.items.length ? `${u.items.length} mod update${u.items.length === 1 ? "" : "s"} available` : "No matching updates found")
    : u.status === "error" ? "Update check failed" : "Mod updates";
  updatePanel("modUpdates", `<article class="panel updateBox">
    <div class="updateBar"><div><h2>${icon("download")}${esc(title)}</h2>
    <p role="status">${esc(mode)} · Server ${esc(state.gameVersion || "version unknown")}${mismatch ? " · Target " + esc(u.target) : ""}${u.checked ? " · " + when(u.checked) : ""}</p></div>
    <div class="tools">${button("Update settings", "updatemode", "gear", "", pending ? "disabled" : "")}
    ${button("Check now", "checkmods", "restart", "", pending ? "disabled" : "")}</div></div>
    ${mismatch ? '<p class="caution">Installation blocked. The target must match the installed server version. Change the update target or update the game separately.</p>' : ""}
    ${u.issues.length ? `<details><summary>${u.issues.length} check issue(s)</summary><div class="issues">${u.issues.map(x => `<div>${esc(x)}</div>`).join("")}</div></details>` : ""}
    ${u.items.length ? `<div class="review">${u.items.map((i, n) => `<div>
      <label><input type="checkbox" name="upgrade" value="${n}" ${blocked ? "disabled" : ""}> ${esc(i.name)}</label>
      <span>${esc(i.old)} → <b>${esc(i.new)}</b></span><span>VS ${esc(u.target)}</span>
      <a target="_blank" rel="noreferrer" href="https://mods.vintagestory.at/show/mod/${esc(i.asset)}">ModDB ↗</a></div>`).join("")}</div>
      <div class="tools updateActions">${button("Select all", "allupdates", "", "link", blocked ? "disabled" : "")}
      ${button("Update selected", "applyupdates", "download", "primary", blocked ? "disabled" : "")}
      <small>${state.status !== "offline" ? "Stop this server to install updates." : "Only exact game tags qualify. Original ZIPs are kept."}</small></div>` : ""}
    </article>`);
}

handle.checkwrapper = async () => {
  state.wrapper = await api("wrapper/check", {});
  renderUpdates();
};
handle.selfupdate = () => {
  const w = state.wrapper;
  ask("Update StoryKeeper?", `Install v${esc(w.latest)}${w.preview ? " (preview)" : ""} from Homie Hills on GitHub? StoryKeeper will verify the download, keep the old executable and reopen. Servers will stay stopped.`,
    "Update and restart", async () => {
      const r = await api("wrapper/update", { version: w.latest });
      clearInterval(pollTimer);
      $("shell").hidden = true;
      $("exitMessage").textContent = r.message + " Close this tab and use the new dashboard. If it doesn’t open, relaunch StoryKeeper.";
    });
};
handle.updatemode = () => {
  const choice = state.updates.choice;
  modal("Mod update settings", `<p>${esc(state.name)} · Installed game ${esc(state.gameVersion || "unknown")}</p>
    <label class="check"><input id="autoMods" type="checkbox" ${choice ? "checked" : ""}> Check when StoryKeeper launches</label>
    <fieldset id="versionChoice"><label>Game version<select required id="targetMode">
      <option value="">Choose a version…</option><option value="latest" ${choice === "latest" ? "selected" : ""}>Latest stable</option>
      <option value="pin" ${choice && choice !== "latest" ? "selected" : ""}>Specific version</option></select></label>
      <label id="pinLabel">Version number<input id="pinned" required maxlength="48" placeholder="1.22.8" value="${esc(choice && choice !== "latest" ? choice : state.gameVersion)}"></label></fieldset>
    <p>Latest follows the stable Vintage Story release. Manual checks use the installed game version when launch checks are off. Checks contact ModDB for project metadata. You choose what to install.</p>`,
    "Save settings", async () => {
      const enabled = $("autoMods").checked;
      const target = $("targetMode").value === "pin" ? $("pinned").value.trim() : $("targetMode").value;
      state.updates = await api("updates/settings", { enabled, target });
      renderUpdates();
      if (enabled) await handle.checkmods();
      toast("Update settings saved for " + state.name);
    });
  $("autoMods").onchange = $("targetMode").onchange = () => {
    $("versionChoice").disabled = !$("autoMods").checked;
    $("pinLabel").hidden = $("pinned").disabled = $("targetMode").value !== "pin";
  };
  $("autoMods").onchange();
};
handle.checkmods = async () => {
  state.updates = await api("updates/check", {});
  renderUpdates();
};
handle.allupdates = () => {
  const boxes = qa('input[name="upgrade"]');
  const select = boxes.some(b => !b.checked);
  for (const box of boxes) box.checked = select;
};
handle.applyupdates = () => {
  const { items, token, target } = state.updates;
  const selected = qa('input[name="upgrade"]:checked').map(b => items[+b.value]);
  if (!selected.length) return toast("Select the mods to update.", true);
  ask("Install mod updates?", `Update ${selected.map(x => esc(x.name)).join(", ")} for Vintage Story ${esc(target)}? Only install trusted mods. StoryKeeper keeps the original ZIPs. Back up your world before loading new mods.`, "Install updates", async () => {
    const result = await api("updates/install", { token, ids: selected.map(x => x.id) });
    await refreshLists();
    await refresh();
    if (page === "mods") modRows();
    toast(result.message);
  });
};
