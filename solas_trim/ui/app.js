"use strict";
(() => {
const $ = (s) => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = n => (n ?? 0).toLocaleString();
const plural = (n, w, p) => `${fmt(n)} ${n === 1 ? w : (p || w + "s")}`;

const token = (location.hash.match(/t=([\w-]+)/) || [])[1] || "";
async function api(path, body) {
  const r = await fetch("/api/" + path, {
    method: body === undefined ? "GET" : "POST",
    headers: { "X-Token": token, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const d = await r.json().catch(() => ({ error: "No answer from the app. Is it still running?" }));
  if (!r.ok) throw new Error(d.error || "Something went wrong.");
  return d;
}
function toast(msg, bad) {
  const t = $("#toast"); t.textContent = msg; t.className = "toast" + (bad ? " bad" : ""); t.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => t.hidden = true, bad ? 8000 : 4000);
}
const fail = e => toast(e.message || String(e), true);

const S = { res: null, limit: 260 };
const isZip = () => /\.zip$/i.test($("#source").value.trim());
const defaultExtract = p => p.replace(/\.zip$/i, "");

function showTarget() {
  const pct = Math.max(50, Math.min(100, parseInt($("#pct").value, 10) || 90));
  $("#tgt").textContent = ` = ${Math.floor(S.limit * pct / 100)} characters`;
}
function zipBits() {
  const z = isZip();
  $("#zipOpts").hidden = !z;
  if (z && !$("#extractTo").value) $("#extractTo").value = defaultExtract($("#source").value.trim());
}

/* ---------- start ---------- */
async function boot() {
  try {
    const st = await api("state");
    $("#ver").textContent = "v" + st.version;
    const s = st.settings;
    S.limit = s.limit || 260;
    $("#source").value = s.source || "";
    $("#extractTo").value = s.extract_to || "";
    $("#pct").value = s.pct || 90;
    $("#minlen").value = s.minlen || 8;
    showTarget(); zipBits();
    if (st.job.running) watch();
    else if (st.scanned) render(await api("results"));
  } catch (e) { fail(e); }
  setInterval(() => api("ping", {}).catch(() => {}), 30000);
}

/* ---------- choose ---------- */
$("#pickFolder").onclick = async () => {
  try { const r = await api("pick", { what: "folder", title: "Choose the folder to check" }); if (r.path) { $("#source").value = r.path; $("#extractTo").value = ""; zipBits(); } } catch (e) { fail(e); }
};
$("#pickZip").onclick = async () => {
  try { const r = await api("pick", { what: "zip" }); if (r.path) { $("#source").value = r.path; $("#extractTo").value = defaultExtract(r.path); zipBits(); } } catch (e) { fail(e); }
};
$("#source").addEventListener("input", () => { $("#extractTo").value = ""; zipBits(); });
$("#pct").addEventListener("input", showTarget);
let setT;
["#pct", "#minlen"].forEach(id => $(id).addEventListener("change", () => {
  clearTimeout(setT);
  setT = setTimeout(async () => {
    if (!S.res || !S.res.scanned) return;
    try { render(await api("settings", { pct: $("#pct").value, minlen: $("#minlen").value })); } catch (e) { fail(e); }
  }, 150);
}));

/* ---------- scan and progress ---------- */
$("#scanBtn").onclick = async () => {
  try {
    await api("scan", { source: $("#source").value.trim(), extract_to: isZip() ? $("#extractTo").value.trim() : "", pct: $("#pct").value, minlen: $("#minlen").value });
    $("#done").hidden = true;
    watch();
  } catch (e) { fail(e); }
};
$("#stopBtn").onclick = () => api("stop", {}).catch(fail);

async function watch() {
  $("#prog").hidden = false; $("#scanBtn").disabled = true; $("#goBtn").disabled = true;
  let j;
  for (;;) {
    try { j = await api("job"); } catch (e) { fail(e); break; }
    const pctDone = j.total ? Math.round(100 * j.done / j.total) : 0;
    $("#progBar").style.width = (j.total ? pctDone : 100) + "%";
    const mb = j.current === "MB";
    $("#progText").textContent = mb
      ? `${j.message}… ${fmt(j.done)} of ${fmt(j.total)} MB (${pctDone}%)`
      : `${j.message || "Working"}… ${j.total ? `${fmt(j.done)} of ${fmt(j.total)}` : (j.done ? plural(j.done, "item") : "")}${j.current ? " · " + j.current : ""}`;
    if (!j.running) break;
    await new Promise(r => setTimeout(r, 300));
  }
  $("#prog").hidden = true; $("#scanBtn").disabled = false;
  if (j && j.error) { fail(new Error(j.error)); }
  if (j && !j.error && j.kind === "rename" && j.result) finished(j.result);
  if (j && !j.error && j.kind === "undo" && j.result) {
    toast(j.result.problems.length ? `Undone, with ${plural(j.result.problems.length, "problem")}: ${j.result.problems[0]}` : "Undone. Everything is back as it was.", !!j.result.problems.length);
    loadRuns(); $("#results").hidden = true; S.res = null;
    return;
  }
  try { render(await api("results")); } catch (e) { fail(e); }
}

/* ---------- results ---------- */
function render(res) {
  S.res = res;
  if (!res.scanned) { $("#results").hidden = true; return; }
  $("#results").hidden = false;
  const s = res.summary;
  const tile = (n, label, after, bad) => `<div class="tile${bad ? " bad" : ""}"><b><span class="now">${fmt(n)}</span>${after === undefined ? "" : `<span class="arrow">→</span><span class="after">${fmt(after)}</span>`}</b><span>${label}</span></div>`;
  $("#tiles").innerHTML =
    tile(s.entries, `${res.kind === "zip" ? "files in the zip" : "files and empty folders"}`) +
    tile(s.over_limit_before, `at or over the ${s.limit} limit, before → after`, s.over_limit_after, s.over_limit_before > 0) +
    tile(s.long_before, `over ${s.target} characters (${s.pct}%), before → after`, s.long_after, s.long_before > 0) +
    tile(s.longest_before, "longest path, characters", s.longest_after) +
    (res.kind === "zip" && res.encrypted ? tile(res.encrypted, "password-protected files (kept locked)") : "") +
    (res.unreadable.length ? tile(res.unreadable.length, "folders that couldn't be read", undefined, true) : "");

  // planned renames
  const rows = res.renames;
  $("#planEmpty").hidden = rows.length > 0;
  $("#planNote").textContent = rows.length ? `${plural(rows.filter(r => r.new !== r.old).length, "folder")} to rename` : "";
  $("#planBody").innerHTML = rows.map(r => `<tr>
      <td><span class="where">${esc(r.parent)}\\</span><span class="old">${esc(r.old)}</span></td>
      <td><input class="nm${r.edited ? " edited" : ""}${r.why || r.clash ? " err" : ""}" data-key="${esc(r.key)}" value="${esc(r.new)}" spellcheck="false" aria-label="New name for ${esc(r.old)}">${r.why ? `<span class="why">${esc(r.why)}</span>` : r.clash ? `<span class="why">That name is taken in this folder, so a number was added.</span>` : ""}</td>
      <td class="r">${r.saved > 0 ? fmt(r.saved) : "–"}</td>
      <td class="r">${fmt(r.helps)}</td>
      <td class="acts">${r.edited ? `<button class="ghost sm" data-auto="${esc(r.key)}" title="Let Solas Trim choose the name again">Automatic</button>` : `<button class="ghost sm" data-keep="${esc(r.key)}" title="Don't rename this folder">Keep as is</button>`}</td>
    </tr>`).join("");

  renderLong();
  const any = rows.some(r => r.new !== r.old && !r.why);
  $("#goBtn").disabled = !any || !$("#okGo").checked;
  $("#goBtn").textContent = res.kind === "zip" ? "Rewrite the zip with these names" : "Rename folders";
}

function renderLong() {
  const res = S.res; if (!res) return;
  const only = $("#onlyStill").checked;
  const t = res.summary.target, lim = res.summary.limit;
  const cls = n => n >= lim ? "n-bad" : n > t ? "n-warn" : "n-ok";
  const list = res.long.filter(x => !only || !x.fits);
  $("#longBody").innerHTML = list.slice(0, 500).map(x => `<tr>
      <td class="path">${esc(x.path)}${x.new !== x.path ? `<span class="newp">${esc(x.new)}</span>` : ""}${x.why ? `<span class="note">${esc(x.why)}</span>` : ""}</td>
      <td class="r"><span class="${cls(x.before)}">${fmt(x.before)}</span></td>
      <td class="r"><span class="${cls(x.after)}">${fmt(x.after)}</span></td></tr>`).join("") ||
    `<tr><td colspan="3" class="muted">${only ? "Every long path fits once the folders are shortened." : "No path is over the target."}</td></tr>`;
  $("#longMore").textContent = list.length > 500 ? `Showing the 500 longest of ${fmt(list.length)}.` : "";
}
$("#onlyStill").onchange = renderLong;

/* ---------- edits ---------- */
$("#planBody").addEventListener("change", async e => {
  const inp = e.target.closest("input.nm"); if (!inp) return;
  try { render(await api("edit", { key: inp.dataset.key, name: inp.value.trim() })); } catch (err) { fail(err); inp.classList.add("err"); }
});
$("#planBody").addEventListener("click", async e => {
  const k = e.target.closest("[data-keep]"), a = e.target.closest("[data-auto]");
  try {
    if (k) render(await api("edit", { key: k.dataset.keep, keep: true }));
    if (a) render(await api("edit", { key: a.dataset.auto, name: "" }));
  } catch (err) { fail(err); }
});

/* ---------- rename ---------- */
$("#okGo").onchange = () => { if (S.res) render(S.res); };
$("#goBtn").onclick = async () => {
  try { await api("apply", { confirm: true }); $("#okGo").checked = false; watch(); } catch (e) { fail(e); }
};
function finished(r) {
  const d = $("#done"); d.hidden = false;
  if (r.backup) {
    d.className = "done";
    d.innerHTML = `<p><b>The zip has been written again with the shorter names.</b> ${plural(r.renamed, "entry", "entries")} renamed; every file inside was copied across unchanged.</p><p class="small">The original is kept as <span class="old">${esc(r.backup)}</span>. Delete it once you're happy, or use History to undo.</p>`;
  } else {
    d.className = "done" + (r.failed ? " bad" : "");
    d.innerHTML = `<p><b>${plural(r.renamed, "folder")} renamed.</b>${r.failed ? ` ${plural(r.failed, "folder")} couldn't be renamed and ${r.failed === 1 ? "was" : "were"} left as ${r.failed === 1 ? "it was" : "they were"}:` : ""}</p>` +
      (r.failures || []).map(f => `<p class="small"><span class="old">${esc(f.folder)}</span>: ${esc(f.why)}</p>`).join("") +
      `<p class="small">The folder has been scanned again below. History can undo this run.</p>`;
  }
  loadRuns();
}

/* ---------- history ---------- */
async function loadRuns() {
  try {
    const { runs } = await api("runs");
    $("#runs").innerHTML = runs.map(r => `<li><div class="r1"><span><b>${esc(r.at)}</b> · ${r.kind === "zip" ? "zip" : plural(r.folders, "folder")}</span>${r.undone ? `<span class="muted small">Undone</span>` : `<button class="sm" data-undo="${esc(r.run)}">Undo</button>`}</div>
      <span class="sample">${esc(r.root)}</span>${(r.sample || []).map(([a, b]) => `<span class="sample">${esc(a)} → ${esc(b)}</span>`).join("")}</li>`).join("") || `<li class="muted">Nothing renamed yet.</li>`;
  } catch (e) { fail(e); }
}
$("#histBtn").onclick = () => { $("#drawer").hidden = false; loadRuns(); };
$("#drawerClose").onclick = () => $("#drawer").hidden = true;
$("#drawer").addEventListener("click", e => { if (e.target.id === "drawer") $("#drawer").hidden = true; });
$("#runs").addEventListener("click", async e => {
  const b = e.target.closest("[data-undo]"); if (!b) return;
  try { await api("undo", { run: b.dataset.undo }); $("#drawer").hidden = true; watch(); } catch (err) { fail(err); }
});
document.addEventListener("keydown", e => { if (e.key === "Escape") $("#drawer").hidden = true; });
$("#quitBtn").onclick = async () => { try { await api("quit", {}); document.body.innerHTML = "<main><h1>Solas Trim has closed.</h1><p class='lede'>You can close this window.</p></main>"; } catch (e) { fail(e); } };

boot();
})();
