// Side menu: docked open on wide screens (menu button collapses it to icons); a sliding drawer on narrow screens.
(function () {
  const body = document.body, rail = document.getElementById("rail"), btn = document.getElementById("navtoggle"),
        scrim = document.getElementById("scrim"), find = document.getElementById("findpage");
  if (!rail) return;
  const wide = window.matchMedia("(min-width: 861px)");
  // Wide screens: docked menu, open by default; the menu button collapses / expands it (remembered).
  function setDocked(open) {
    body.classList.toggle("nav-docked", open);
    btn.setAttribute("aria-expanded", open);
    try { localStorage.setItem("navCollapsed", open ? "0" : "1"); } catch (e) {}
    if (!open) { find.value = ""; filter(); }
  }
  // Narrow screens: the menu slides over the page and closes after use.
  function setOpen(open) {
    body.classList.toggle("nav-open", open);
    btn.setAttribute("aria-expanded", open);
    scrim.hidden = !open;
    if (open) find.focus();
    if (!open) { find.value = ""; filter(); }
  }
  function filter() {
    const q = find.value.trim().toLowerCase();
    rail.querySelectorAll(".rail-group").forEach(g => {
      let any = false;
      g.querySelectorAll("a").forEach(a => { const hit = !q || a.textContent.toLowerCase().includes(q); a.hidden = !hit; any = any || hit; });
      g.hidden = !any;
    });
  }
  btn.setAttribute("aria-expanded", wide.matches && body.classList.contains("nav-docked"));
  btn.addEventListener("click", () => wide.matches ? setDocked(!body.classList.contains("nav-docked"))
                                                   : setOpen(!body.classList.contains("nav-open")));
  document.getElementById("navclose").addEventListener("click", () => wide.matches ? setDocked(false) : setOpen(false));
  scrim.addEventListener("click", () => setOpen(false));
  document.addEventListener("keydown", e => { if (e.key === "Escape" && body.classList.contains("nav-open")) setOpen(false); });
  find.addEventListener("input", filter);
  find.addEventListener("keydown", e => {
    if (e.key === "Enter") { const a = [...rail.querySelectorAll("a")].find(x => !x.hidden); if (a) location.href = a.href; }
  });
  // Close the account menu when clicking elsewhere.
  document.addEventListener("click", e => document.querySelectorAll("details.usermenu[open]").forEach(d => { if (!d.contains(e.target)) d.open = false; }));
})();

// Home page quick tools (calculated in the browser, nothing is saved).
(function () {
  const parse = s => { const m = String(s || "").trim().match(/^(\d{1,2})[\/,.\-](\d{1,2})[\/,.\-](\d{4})$/); if (!m) return null;
    const d = new Date(+m[3], m[2] - 1, +m[1]); return d.getMonth() === m[2] - 1 ? d : null; };
  const isoWeek = d => { d = new Date(d); d.setDate(d.getDate() + 3 - (d.getDay() + 6) % 7); const w1 = new Date(d.getFullYear(), 0, 4);
    return 1 + Math.round(((d - w1) / 864e5 - 3 + (w1.getDay() + 6) % 7) / 7); };
  const esc = v => String(v || "—").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const out = (id, html) => { const el = document.getElementById(id); el.innerHTML = html; el.hidden = !html; };
  const on = (id, fn) => { const f = document.getElementById(id); if (f) f.addEventListener("submit", e => { e.preventDefault(); fn(f); }); };
  on("tool-week", f => { const d = parse(f.elements.d.value);
    out("out-week", d ? `Week <b>${isoWeek(d)}</b> of ${d.getFullYear()}` : `<span class="bad-text">Enter a date as DD/MM/YYYY</span>`); });
  on("tool-bwc", f => { const d = parse(f.elements.d.value); if (!d) return out("out-bwc", `<span class="bad-text">Enter a date as DD/MM/YYYY</span>`);
    const t = new Date(); t.setHours(0, 0, 0, 0); const n = Math.round((d - t) / 864e5);
    out("out-bwc", n < 0 ? `<span class="bwc closed">Closed</span> ${-n} day${n === -1 ? "" : "s"} ago`
      : n <= 7 ? `<span class="bwc soon">Closing within 7 days</span> · ${n} day${n === 1 ? "" : "s"} left` : `<span class="bwc open">Open</span> · ${n} days left`); });
  on("tool-dest", async f => { let data = {}; try { data = JSON.parse(document.getElementById("lookup-data").textContent); } catch (e) {}
    const q = f.elements.d.value.trim(); if (!q) return;
    let r = data[q.toUpperCase()];
    if (!r && f.dataset.find) { try { const j = await (await fetch(f.dataset.find + "?q=" + encodeURIComponent(q))).json(); if (j && j.country) r = j; } catch (e) {} }
    out("out-dest", r ? (r.port ? `${esc(r.port)} · ` : "") + `<b>${esc(r.region)}</b> · ${esc(r.country_abbreviation)} · ${esc(r.country)}` : `<span class="bad-text">Not recognised. Add it on the Location lookup page.</span>`); });
})();

// Keep the signed-in person "online" for random allocation while a page is open and visible.
(function () {
  if (!document.getElementById("rail")) return;
  const ping = () => { if (document.visibilityState === "visible") fetch("/ping", { credentials: "same-origin" }).catch(() => {}); };
  setInterval(ping, 4 * 60 * 1000);
  document.addEventListener("visibilitychange", ping);
})();
