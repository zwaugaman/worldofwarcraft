"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const selected = new Set();
  let initialized = false, snapshot = null, busy = false, polling = false, currentTab = "feed", mode = "map", captureURL = null, feedKey = "", historyKey = "", shots = [], shotKey = "";
  let shotsPolling = false, stripKey = "", captureState = null, autoControlsDirty = false, autoSettingsTimer = null;
  const captureControls = new window.LeeroyCaptureControls(request, () => {
    const previous = captureState; captureState = captureControls.state;
    if (captureState?.auto?.enabled && !captureControls.configuring && !captureControls.stopping && !autoControlsDirty &&
        (!previous || previous.session !== captureState.session || previous.revision !== captureState.revision)) restoreCaptureSettings(captureState.auto.settings);
    renderCaptureStatus();
  });
  const pretty = (v) => JSON.stringify(v ?? null, null, 2);
  const clock = (t) => t ? new Date(t).toLocaleTimeString() : "—";
  const age = (t) => t ? `${Math.max(0, Math.floor((Date.now() - t) / 1000))}s ago` : "no data";
  async function request(path, options = {}) {
    const response = await fetch(path, { cache: "no-store", priority: "high", signal: AbortSignal.timeout(15000), ...options });
    if (!response.ok) { const error = new Error((await response.text()).slice(0, 1500) || `HTTP ${response.status}`); error.status = response.status; throw error; }
    return response.json();
  }
  function setOptions(select, rows, first) {
    const key = JSON.stringify(rows);
    if (select.dataset.options === key) return;
    const old = select.value;
    select.replaceChildren();
    if (first) select.add(new Option(first, ""));
    for (const row of rows) select.add(new Option(row.label ?? row, row.value ?? row));
    if ([...select.options].some((o) => o.value === old)) select.value = old;
    select.dataset.options = key;
  }
  function targetsChanged(fromUser = false) {
    for (const node of $("roster").querySelectorAll(".character")) {
      const on = selected.has(node.dataset.char);
      node.querySelector("input").checked = on; node.classList.toggle("selected", on);
    }
    $("target-label").textContent = selected.size ? [...selected].join(", ") : "select a character";
    const ready = [...selected].every((name) => snapshot?.sessions.some((p) => p.char === name && p.status === "in_world" && !p.error));
    const enabled = snapshot?.controls && snapshot?.connected && selected.size > 0 && ready && !busy;
    for (const form of document.querySelectorAll("#panel-command form")) for (const node of form.querySelectorAll("button[type=submit]")) node.disabled = !enabled;
    for (const node of document.querySelectorAll("[data-action]")) node.disabled = !enabled;
    if (fromUser && captureState?.auto?.enabled && $("capture-focus").value === "characters") scheduleAutoSettings();
  }
  function renderRoster(data) {
    const records = new Map(data.recorded.map((p) => [p.char, p]));
    const rows = new Map(data.sessions.map((p) => [p.char, { ...p, recorded: records.get(p.char) }]));
    for (const p of data.recorded) if (!rows.has(p.char)) rows.set(p.char, { char: p.char, status: "recorded", recorded: p });
    if (!initialized && rows.size) {
      if (captureState?.auto?.enabled && !captureState.auto.settings.view) {
        const names = captureState.auto.settings.characters;
        for (const name of names?.length ? names : rows.keys()) if (rows.has(name)) selected.add(name);
        initialized = true;
      } else { const first = [...rows.values()].find((p) => p.status === "in_world"); if (first) { selected.add(first.char); initialized = true; } }
    }
    const roster = $("roster");
    for (const child of [...roster.children]) if (!child.classList.contains("character") || !rows.has(child.dataset.char)) child.remove();
    for (const p of rows.values()) {
      let card = [...roster.children].find((n) => n.dataset.char === p.char);
      if (!card) {
        card = document.createElement("div"); card.className = "character"; card.dataset.char = p.char;
        card.innerHTML = '<input type="checkbox"><div class="character-info"><div class="name"></div><div class="meta"></div><progress max="100" value="0"></progress><div class="metrics"></div><div class="resources"></div></div><button class="inspect-btn">Inspect</button>';
        card.querySelector("input").setAttribute("aria-label", `Select ${p.char}`);
        card.querySelector("input").addEventListener("change", (e) => { initialized = true; if (e.target.checked) selected.add(p.char); else selected.delete(p.char); targetsChanged(true); });
        card.querySelector("button").addEventListener("click", () => {
          $("inspect-character").value = p.char; showTab("inspect"); renderInspection();
          try { $("viewer").contentWindow.LeeroyViewer?.focus(p.char); } catch {}
        });
        roster.append(card);
      }
      const state = p.state, rec = p.recorded, sample = rec?.sample;
      const hp = state?.health?.current ?? sample?.HP ?? 0, max = state?.health?.max ?? sample?.HPMax ?? 0;
      const level = state?.level ?? sample?.Lvl, cls = state?.class ?? rec?.class ?? "";
      card.querySelector(".name").textContent = p.char;
      card.querySelector(".meta").textContent = `${level ? `L${level} ` : ""}${cls} · ${p.status}${state?.in_combat ? " · COMBAT" : ""}${state && !state.alive ? (state.ghost ? " · ghost" : " · dead") : ""}${p.error ? ` · ${p.error}` : ""}`;
      card.querySelector("progress").value = max ? Math.max(0, Math.min(100, hp / max * 100)) : 0;
      card.querySelector("progress").setAttribute("aria-label", `${p.char} health ${hp} / ${max}`);
      const place = state?.location?.area || state?.location?.zone || "";
      card.querySelector(".metrics").textContent = `HP ${hp}/${max} · dmg ${rec?.damage ?? 0} · kills ${rec?.kills ?? 0} · deaths ${rec?.deaths ?? 0}${place ? ` · ${place}` : ""}`;
      const power = state?.power, target = state?.target, extra = [];
      if (power?.max) extra.push(`${power.type || "Power"} ${power.current}/${power.max}`);
      if (target) extra.push(`Target: ${target.name || target.guid}${target.max_health ? ` ${target.health}/${target.max_health}` : ""}`);
      if (state?.casting?.name) extra.push(`Casting ${state.casting.name}`);
      card.querySelector(".resources").textContent = extra.join(" · ");
      card.querySelector(".resources").hidden = !extra.length;
    }
    if (!rows.size) { const p = document.createElement("p"); p.className = "empty"; p.textContent = "No characters yet. Start the local lab to connect Leeroywar and Leeroymage."; roster.append(p); }
    for (const n of selected) if (!rows.has(n)) selected.delete(n);
    const names = [...rows.keys()].sort();
    setOptions($("feed-character"), names, "All characters"); setOptions($("inspect-character"), names);
    targetsChanged();
  }
  function renderInspection() {
    const name = $("inspect-character").value, part = $("inspect-part").value;
    const session = snapshot?.sessions.find((p) => p.char === name);
    const state = session?.state ?? snapshot?.recorded.find((p) => p.char === name);
    $("inspection").textContent = state ? pretty(part ? state[part] : state) : "No live or recorded state available.";
  }
  function showTab(tab) {
    currentTab = tab;
    for (const node of document.querySelectorAll("[data-tab]")) { const on = node.dataset.tab === tab; node.setAttribute("aria-selected", on); node.tabIndex = on ? 0 : -1; $("panel-" + node.dataset.tab).hidden = !on; }
    if (tab === "feed") refreshFeed(); if (tab === "inspect") renderInspection();
  }
  function eventText(e) {
    if (e.type === "chat") return `${e.speaker || e.from || e.char}: ${e.text ?? ""}`;
    if (e.type === "say") return e.text ?? e.message ?? pretty(e);
    if (e.type === "damage" || e.type === "heal") return `${e.src?.name || "?"} → ${e.dst?.name || "?"}: ${e.amount ?? 0}${e.spell_name ? ` · ${e.spell_name}` : ""}${e.outcome ? ` (${e.outcome})` : ""}`;
    if (e.type === "api") return `${e.method || "API"} ${typeof e.params === "string" ? e.params : JSON.stringify(e.params ?? {})}`;
    if (e.type === "script_error") return `${e.where ?? ""}: ${e.error ?? ""}`;
    if (e.type === "kill") return `Killed ${e.victim?.name || e.victim?.entry || "creature"}`;
    return e.text || e.message || JSON.stringify(Object.fromEntries(Object.entries(e).filter(([k]) => !["t", "type", "char"].includes(k))));
  }
  async function refreshFeed() {
    if (currentTab !== "feed") return;
    try {
      const q = new URLSearchParams({ char: $("feed-character").value, kind: $("feed-kind").value });
      const events = await request("/api/command/events?" + q);
      const key = JSON.stringify(events);
      if (feedKey !== key) {
        feedKey = key; const list = $("events"), panel = $("panel-feed"), oldScroll = panel.scrollTop;
        list.replaceChildren(...events.map((e) => {
          const row = document.createElement("div"); row.className = "event";
          const stamp = document.createElement("div"); stamp.className = "stamp"; stamp.textContent = `${clock(e.t)} · ${e.char} · ${e.type}`;
          const text = document.createElement("div"); text.className = "event-text"; text.textContent = eventText(e);
          const detail = document.createElement("details"), summary = document.createElement("summary"), raw = document.createElement("pre"); summary.textContent = "Details"; raw.textContent = pretty(e); detail.append(summary, raw);
          row.append(stamp, text, detail); return row;
        }));
        if ($("feed-follow").checked) panel.scrollTop = panel.scrollHeight; else panel.scrollTop = oldScroll;
      }
      $("feed-status").textContent = events.length ? `${events.length} recent recorded events · newest ${age(events.at(-1).t)}` : $("feed-kind").value === "say" ? "No agent transcript recorded for these characters yet." : "No recorded events match this filter yet.";
    } catch (e) { $("feed-status").textContent = e.message; }
  }
  function renderHistory(history) {
    const key = JSON.stringify(history); if (key === historyKey) return; historyKey = key;
    $("history").replaceChildren(...[...history].reverse().map((h) => {
      const row = document.createElement("details"); row.className = "history-row";
      const label = document.createElement("summary"); label.textContent = `${clock(h.t)} · ${h.characters.join(", ")} · ${h.action}${h.results?.some((r) => r.error) ? " · error / unknown delivery" : h.results ? " · replied" : " · submitted"}`;
      const pre = document.createElement("pre"); pre.textContent = pretty(h); row.append(label, pre); return row;
    }));
    if (!history.length) $("history").textContent = "No commands sent yet.";
  }
  async function poll() {
    if (polling) return; polling = true;
    try {
      const data = await request("/api/command/state"); snapshot = data;
      const active = data.sessions.filter((p) => p.status === "in_world" && p.state && !p.error).length;
      $("connection").textContent = data.connected ? `${active}/${data.sessions.length} in world` : data.controls ? "SDK offline" : "Read-only viewer";
      $("connection").className = data.connected && active ? "online" : "offline";
      $("connection-detail").textContent = !data.connected ? data.controls ? "Game clients are offline. Start the local lab; this page reconnects automatically." : "Read-only mode. Connect a local SDK to enable character controls." : data.sessions.some((p) => p.error) ? "Some character state reads failed; see character status." : "Live character state. Damage and kills from recorded server events.";
      $("connection-detail").title = data.error || "";
      $("recording-age").textContent = data.last ? `Recording: ${age(data.last)}` : "Waiting for game recordings";
      renderRoster(data); renderInspection(); renderHistory(data.history); await refreshFeed();
      if (mode === "map") try { const view = $("viewer").contentWindow.LeeroyViewer?.state(); if (view) $("view-time").textContent = captureControls.error || `${view.live ? "Live map" : "Replay"} · ${clock(view.t)}${view.selected ? ` · ${view.selected}` : ""}`; } catch {}
    } catch (e) { $("connection").textContent = "Command center disconnected"; $("connection").className = "offline"; $("connection-detail").textContent = e.message; if (snapshot) snapshot.connected = false; targetsChanged(); }
    finally { polling = false; }
  }
  async function command(action, fields = {}) {
    if (busy) return;
    const characters = [...selected];
    if (!characters.length) { showTab("command"); $("command-status").textContent = "Select a character first."; return; }
    busy = true; targetsChanged(); showTab("command"); $("command-status").className = ""; $("command-status").textContent = `Sending ${action} to ${characters.join(", ")}…`;
    try {
      const result = await request("/api/command", { method: "POST", headers: { "Content-Type": "application/json", "X-Leeroy-Command": "1" }, body: JSON.stringify({ action, characters, ...fields }), signal: AbortSignal.timeout(180000) });
      $("command-result").textContent = pretty(result);
      const failed = result.results?.filter((r) => r.error || r.result?.script_errors?.length);
      $("command-status").textContent = result.warning || (failed?.length ? "Some SDK calls failed. Inspect replies before retrying." : "SDK replied. Pending action requests still need an observed outcome.");
      if (failed?.length || result.warning) $("command-status").className = "error";
    } catch (e) { $("command-status").className = "error"; $("command-status").textContent = e.message; }
    finally { busy = false; targetsChanged(); await poll(); }
  }
  async function refreshScreenshots() {
    if (shotsPolling) return; shotsPolling = true;
    try {
      const [data, captures] = await Promise.all([request("/api/screenshots"), request("/api/captures")]); shots = data.files; captureControls.receive(captures);
      setOptions($("shot-list"), shots.map((s) => ({ label: `${clock(s.t)} · ${s.kind === "headless-map" ? "Map snapshot" : s.name}`, value: s.name })));
      if ($("follow-shots").checked && shots.length) $("shot-list").value = shots[0].name;
      const key = shots.slice(0, 8).map((s) => s.url).join("|");
      if (stripKey !== key) {
        stripKey = key; $("shot-strip").replaceChildren(...shots.slice(0, 8).map((s) => {
          const button = document.createElement("button"), image = document.createElement("img");
          button.title = `${s.kind === "headless-map" ? "Map snapshot" : "External image"} · ${new Date(s.t).toLocaleString()}`;
          button.setAttribute("aria-label", `View screenshot ${s.name}`); button.dataset.shot = s.name;
          image.src = s.thumbnail; image.alt = ""; image.loading = "lazy"; button.append(image);
          button.onclick = () => { $("follow-shots").checked = false; $("shot-list").value = s.name; showScreenshot(); };
          return button;
        }));
      }
      showScreenshot();
      if (!data.enabled) $("shot-status").textContent = "Launch with --screenshots <folder> to save headless snapshots and watch external images.";
      else if (!shots.length) $("shot-status").textContent = "No images yet. Capture now creates a map snapshot without opening a game window.";
    } catch (e) { $("shot-status").textContent = e.message; }
    finally { shotsPolling = false; }
  }
  function showScreenshot() {
    const shot = shots.find((s) => s.name === $("shot-list").value), img = $("shot-image");
    img.hidden = !shot; $("shot-open").hidden = !shot; $("shot-download").hidden = !shot; $("shot-metadata").hidden = !shot?.metadata_url;
    const index = shots.indexOf(shot); $("shot-older").disabled = index < 0 || index >= shots.length - 1; $("shot-newer").disabled = index <= 0;
    for (const button of $("shot-strip").children) button.setAttribute("aria-pressed", button.dataset.shot === shot?.name);
    if (!shot) { img.removeAttribute("src"); shotKey = ""; return; }
    if (shotKey !== shot.url) { shotKey = shot.url; img.src = shot.url; img.alt = `${shot.kind === "headless-map" ? "Headless map snapshot" : "External game image"}: ${shot.name}`; }
    $("shot-open").href = $("shot-download").href = shot.url; $("shot-download").download = shot.name; $("shot-metadata").href = shot.metadata_url || "#";
    const source = shot.origin?.viewer ? ` · source ${shot.origin.viewer}` : "";
    $("shot-status").textContent = `${shot.kind === "headless-map" ? "Headless map snapshot" : "External image"} · ${shot.width} × ${shot.height} · saved ${age(shot.t)}${shot.recorded_t ? ` · recording ${new Date(shot.recorded_t).toLocaleString()}` : ""}${source} · ${shot.name}`;
    if (mode === "screens") $("view-time").textContent = `Saved ${shot.kind === "headless-map" ? "map snapshot" : "external image"} · ${clock(shot.recorded_t || shot.t)}${source}`;
  }
  function renderCaptureStatus() {
    const on = captureControls.autoIntent ?? captureState?.auto?.enabled ?? false;
    const active = captureState?.active, working = captureControls.capturing || captureState?.busy;
    $("auto-shots").checked = on;
    $("headless-capture").disabled = !!(working || captureControls.stopping || !captureState?.enabled);
    $("map-capture").disabled = !!(working || captureControls.stopping);
    $("auto-shots").disabled = !!(!captureState?.enabled || captureControls.configuring || captureControls.stopping);
    $("stop-captures").hidden = !(working || on || captureControls.configuring || captureControls.stopping);
    $("stop-captures").disabled = captureControls.stopping;
    const error = captureControls.error || captureState?.error;
    $("capture-status").className = error ? "error" : "muted";
    if (captureControls.stopping || active?.stage === "stopping") $("capture-status").textContent = "Stopping captures after the current map section…";
    else if (error) $("capture-status").textContent = error;
    else if (working) {
      const progress = active?.total_tiles ? ` · ${Math.round(100 * active.completed_tiles / active.total_tiles)}%` : "";
      const stage = { preparing: "Preparing snapshot", rendering: "Rendering map snapshot", encoding: "Encoding PNG", saving: "Saving snapshot" }[active?.stage] || "Rendering map snapshot";
      $("capture-status").textContent = `${stage}${progress}… Game controls remain available.`;
    } else if (captureControls.configuring) $("capture-status").textContent = "Updating automatic capture settings…";
    else if (on) $("capture-status").textContent = `Auto checks every ${captureState?.auto?.interval || $("capture-interval").value}s; ${captureState?.waiting_for_change ? "waiting for a scene change" : "only changed scenes are saved"}. Latest 24 automatic frames retained.`;
    else $("capture-status").textContent = captureControls.message || "Automatic capture is off. Capture now saves a single headless map snapshot.";
  }
  function restoreCaptureSettings(settings) {
    if (!settings) return;
    $("capture-focus").value = settings.view ? "view" : "characters";
    for (const option of $("capture-size").options) { const [w,h] = option.value.split("x").map(Number); if (w >= settings.width && h >= settings.height) { $("capture-size").value = option.value; break; } }
    if (settings.foliage !== undefined && settings.foliage !== null) {
      const value = String(settings.foliage);
      if (![...$("capture-foliage").options].some((o) => o.value === value)) $("capture-foliage").add(new Option(`${Math.round(settings.foliage * 100)}% foliage`, value));
      $("capture-foliage").value = value;
    }
    if (captureState?.auto?.interval) {
      const value = String(captureState.auto.interval);
      if (![...$("capture-interval").options].some((o) => o.value === value)) $("capture-interval").add(new Option(`${value} seconds`, value));
      $("capture-interval").value = value;
    }
    if (!settings.view && (settings.characters?.length || snapshot)) {
      selected.clear();
      for (const name of settings.characters?.length ? settings.characters : (snapshot?.sessions || snapshot?.recorded || []).map((p) => p.char)) selected.add(name);
      initialized = true; targetsChanged();
    }
  }
  function scheduleAutoSettings() {
    autoControlsDirty = true; clearTimeout(autoSettingsTimer);
    autoSettingsTimer = setTimeout(() => { autoSettingsTimer = null; if (captureState?.auto?.enabled && !captureControls.stopping) configureAuto(); }, 180);
  }
  function captureSettings(currentView) {
    let [width, height] = $("capture-size").value.split("x").map(Number);
    const settings = { width, height, characters: [...selected], foliage: Number($("capture-foliage").value) };
    if (currentView) {
      const view = $("viewer").contentWindow.LeeroyViewer?.state();
      if (!view?.view || !view.width || !view.height) throw new Error("The map is still loading.");
      const footer = (w) => Math.round(48 * Math.max(1, w / 1280));
      let scale = Math.min(width / view.width, (height - 48) / view.height);
      for (let i = 0; i < 3; i++) scale = Math.min(scale, (height - footer(Math.round(view.width * scale))) / view.height);
      settings.width = Math.round(view.width * scale); settings.height = Math.round(view.height * scale) + footer(settings.width);
      if (settings.width < 320 || settings.height < 240) throw new Error("The map view is too narrow. Capture the selected characters or widen the map pane.");
      settings.view = view.view; settings.t = view.t;
    }
    return settings;
  }
  async function takeCapture(currentView, modal = false) {
    try {
      const result = await captureControls.capture(captureSettings(currentView));
      if (!result) return;
      const id = captureControls.captureID;
      $("follow-shots").checked = true; await refreshScreenshots();
      if (id !== captureControls.captureID) return;
      if (modal) {
        $("capture-image").src = result.url; $("capture-download").href = result.url; $("capture-download").download = result.name;
        $("capture-metadata").href = result.metadata_url; $("capture-metadata").hidden = false;
        $("capture-info").textContent = `Saved headless map snapshot · ${result.width} × ${result.height} · recording ${new Date(result.scene.t).toLocaleString()} · map ${result.scene.view.map}. Also available in Screenshots.`;
        $("capture-dialog").showModal();
      } else observation("screens");
    } catch (e) { captureControls.feedback(`Capture failed: ${e.message}`); }
  }
  async function configureAuto() {
    clearTimeout(autoSettingsTimer); autoSettingsTimer = null;
    try {
      const enabled = $("auto-shots").checked;
      const state = await captureControls.configure({ enabled, interval: Number($("capture-interval").value), settings: enabled ? captureSettings($("capture-focus").value === "view") : {} });
      if (state) autoControlsDirty = false;
    } catch (e) { captureControls.feedback(e.message); }
  }
  function observation(next) { mode = next; $("stage").classList.toggle("screens-mode", mode === "screens"); $("screens").hidden = mode !== "screens"; $("map-mode").setAttribute("aria-pressed", mode === "map"); $("screens-mode").setAttribute("aria-pressed", mode === "screens"); if (mode === "screens") refreshScreenshots(); }
  $("map-mode").onclick = () => observation("map"); $("screens-mode").onclick = () => observation("screens");
  $("shot-list").onchange = () => { $("follow-shots").checked = false; showScreenshot(); }; $("follow-shots").onchange = refreshScreenshots;
  for (const [id, step] of [["shot-older", 1], ["shot-newer", -1]]) $(id).onclick = () => { const i = shots.findIndex((s) => s.name === $("shot-list").value); if (shots[i + step]) { $("follow-shots").checked = false; $("shot-list").value = shots[i + step].name; showScreenshot(); } };
  $("headless-capture").onclick = () => takeCapture($("capture-focus").value === "view");
  $("auto-shots").onchange = configureAuto;
  $("stop-captures").onclick = () => { clearTimeout(autoSettingsTimer); autoSettingsTimer = null; captureControls.stop(); };
  for (const id of ["capture-interval", "capture-focus", "capture-size", "capture-foliage"]) $(id).onchange = () => { autoControlsDirty = true; captureControls.feedback(); if ($("auto-shots").checked) scheduleAutoSettings(); };
  $("shot-image").onerror = () => { $("shot-status").textContent = "Image unavailable or still being written. The feed will retry."; shotKey = ""; };
  $("select-all").onclick = () => { initialized = true; for (const p of snapshot?.sessions ?? []) if (p.status === "in_world") selected.add(p.char); targetsChanged(true); };
  $("select-none").onclick = () => { initialized = true; selected.clear(); targetsChanged(true); }; $("refresh").onclick = poll;
  for (const node of document.querySelectorAll("[data-tab]")) node.onclick = () => showTab(node.dataset.tab);
  document.querySelector(".tabs").onkeydown = (e) => {
    const tabs = [...document.querySelectorAll("[data-tab]")], index = tabs.indexOf(document.activeElement);
    const next = { ArrowRight: (index + 1) % tabs.length, ArrowLeft: (index + tabs.length - 1) % tabs.length, Home: 0, End: tabs.length - 1 }[e.key];
    if (next !== undefined) { e.preventDefault(); showTab(tabs[next].dataset.tab); tabs[next].focus(); }
  };
  for (const node of document.querySelectorAll("[data-action]")) node.onclick = () => command(node.dataset.action);
  for (const id of ["feed-character", "feed-kind"]) $(id).onchange = refreshFeed;
  for (const id of ["inspect-character", "inspect-part"]) $(id).onchange = renderInspection;
  $("lua-form").onsubmit = (e) => { e.preventDefault(); command("eval", { code: $("lua").value }); };
  $("lua").onkeydown = (e) => { if (e.ctrlKey && e.key === "Enter") { e.preventDefault(); if (!$("run-lua").disabled) $("lua-form").requestSubmit(); } };
  $("chat-form").onsubmit = (e) => { e.preventDefault(); command("say", { text: $("chat-text").value, channel: $("chat-channel").value }); };
  $("party-form").onsubmit = (e) => { e.preventDefault(); command("invite", { peer: $("party-peer").value.trim() }); };
  $("answer-form").onsubmit = (e) => { e.preventDefault(); command("answer", { id: Number($("answer-id").value), choice: $("answer-choice").value }); };
  const presets = { status: "return me.status()", tasks: "return task.list()", inventory: "return items.list()", quests: "return quests.log()", party: "return group.info()", nearby: "return units.nearby()", attention: 'return events.query{types={"attention", "answer"}, last=20}', move: 'return task.spawn("command-walk", function()\n  local r = act.go_to{x=-8949, y=-132, z=83}\n  log(r)\nend)' };
  $("preset").onchange = () => { if (presets[$("preset").value]) { $("lua").value = presets[$("preset").value]; saveDraft(); } $("preset").value = ""; };
  function saveDraft() { try { if ($("keep-draft").checked) localStorage.setItem("leeroy-command-draft", $("lua").value); else localStorage.removeItem("leeroy-command-draft"); } catch {} }
  $("keep-draft").onchange = saveDraft; $("lua").oninput = saveDraft;
  try { const draft = localStorage.getItem("leeroy-command-draft"); if (draft !== null) { $("lua").value = draft; $("keep-draft").checked = true; } } catch {}
  $("map-capture").onclick = async () => {
    if (snapshot?.screenshots) { await takeCapture(true, true); return; }
    try {
      const api = $("viewer").contentWindow.LeeroyViewer;
      if (!api) throw new Error("The map is still loading.");
      const view = api.state(), blob = await api.capture();
      if (captureURL) URL.revokeObjectURL(captureURL); captureURL = URL.createObjectURL(blob);
      $("capture-image").src = captureURL; $("capture-download").href = captureURL;
      $("capture-metadata").hidden = true;
      $("capture-download").download = `leeroy-map-${new Date(view.t).toISOString().replace(/[:.]/g, "-")}.png`;
      $("capture-info").textContent = `${view.live ? "Live" : "Replay"} map · ${new Date(view.t).toLocaleString()} · map ${view.map}. This is a rendered map capture.`;
      $("capture-dialog").showModal();
    } catch (e) { $("view-time").textContent = `Capture failed: ${e.message}`; }
  };
  $("close-capture").onclick = () => $("capture-dialog").close();
  $("copy-link").onclick = async () => { try { await navigator.clipboard.writeText($("viewer").contentWindow.location.href.replace("?compact=1", "")); $("view-time").textContent = "Viewer link copied with map, time and selection."; } catch (e) { $("view-time").textContent = `Cannot copy: ${e.message}`; } };
  addEventListener("pagehide", () => { if (captureURL) URL.revokeObjectURL(captureURL); });
  showTab("feed"); targetsChanged(); poll(); refreshScreenshots();
  setInterval(() => { if (!document.hidden) poll(); }, 2000);
  setInterval(() => {
    if (document.hidden) return;
    if (mode === "screens") refreshScreenshots();
    else request("/api/captures").then((state) => captureControls.receive(state)).catch(() => {});
  }, 2500);
})();
