// Instant column filters for task tables (table.tasks).
// Each header filter sits in the same column as the cells it filters; cells carry
// their filter value in data-v. Select filters match exactly, text filters match "contains".
(function () {
  const BLANK = "__blank__";
  const state = { cols: {}, q: "" };
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const val = td => (td.dataset.v ?? td.textContent).trim();
  // Drop-down filters may group cells (data-g), e.g. BWC date -> Closed / Closing within 7 days / Open
  const gval = td => (td.dataset.g ?? val(td)).trim();
  const keyOf = tb => "taskFilters:" + (tb.dataset.key || location.pathname);
  function load(tb) {
    try { const s = JSON.parse(sessionStorage.getItem(keyOf(tb)) || "null"); if (s) { state.cols = s.cols || {}; state.q = s.q || ""; return; } } catch (e) {}
    state.cols = {}; state.q = "";
  }
  function store(tb) { try { sessionStorage.setItem(keyOf(tb), JSON.stringify(state)); } catch (e) {} }

  function rows(tb) { return [...tb.tBodies[0].rows].filter(r => r.dataset.id); }

  function init() {
    const tb = document.querySelector("table.tasks");
    if (!tb) return;
    load(tb);
    const fr = tb.querySelector("tr.frow");
    [...fr.cells].forEach((th, i) => {
      const c = th.querySelector("[data-cf]");
      if (!c) return;
      if (c.tagName === "SELECT") {
        const vals = [...new Set(rows(tb).map(r => gval(r.cells[i])))]
          .sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
        c.innerHTML = '<option value="">All</option>' +
          vals.map(v => v ? `<option value="${esc(v)}">${esc(v)}</option>` : `<option value="${BLANK}">(blank)</option>`).join("");
      }
      c.value = state.cols[c.dataset.cf] || "";
      if (c.tagName === "SELECT" && c.selectedIndex < 0) { c.value = ""; delete state.cols[c.dataset.cf]; }
    });
    const q = document.getElementById("tq");
    if (q) q.value = state.q;
    apply();
  }

  function apply() {
    const tb = document.querySelector("table.tasks");
    if (!tb) return;
    const fr = tb.querySelector("tr.frow");
    const active = [];
    [...fr.cells].forEach((th, i) => {
      const c = th.querySelector("[data-cf]");
      if (!c) return;
      c.classList.toggle("on", !!c.value);
      if (c.value) active.push([i, c.tagName === "SELECT", c.value.toLowerCase()]);
    });
    store(tb);
    const q = state.q.toLowerCase();
    let shown = 0;
    const all = rows(tb);
    all.forEach(r => {
      const ok = active.every(([i, exact, v]) => {
        if (!exact) return val(r.cells[i]).toLowerCase().includes(v);
        const cell = gval(r.cells[i]).toLowerCase();
        return v === BLANK ? cell === "" : cell === v;
      }) && (!q || r.textContent.toLowerCase().includes(q));
      r.hidden = !ok;
      if (!ok) r.querySelectorAll("input[type=checkbox]").forEach(b => (b.checked = false));
      if (ok) shown++;
    });
    const empty = tb.querySelector("tr.nomatch");
    if (empty) empty.hidden = shown > 0 || all.length === 0;
    const count = document.getElementById("tcount");
    if (count) count.textContent = `Showing ${shown} of ${all.length} task${all.length === 1 ? "" : "s"}`;
    const clear = document.getElementById("tclear");
    if (clear) clear.hidden = !(active.length || q);
    const exp = document.getElementById("texport");
    if (exp) {
      const u = new URL(exp.href, location.href);
      if (active.length || q) u.searchParams.set("ids", all.filter(r => !r.hidden).map(r => r.dataset.id).join(",") || "0");
      else u.searchParams.delete("ids");
      exp.href = u.pathname + u.search;
    }
  }

  document.addEventListener("input", e => {
    if (e.target.matches("[data-cf]")) { state.cols[e.target.dataset.cf] = e.target.value; apply(); }
    else if (e.target.id === "tq") { state.q = e.target.value; apply(); }
  });
  // Enter in a filter box must not submit the surrounding form (e.g. Allocate).
  document.addEventListener("keydown", e => {
    if (e.key === "Enter" && e.target.matches("#tq, [data-cf]")) e.preventDefault();
  });
  document.addEventListener("change", e => {
    if (e.target.matches("select[data-cf]")) { state.cols[e.target.dataset.cf] = e.target.value; apply(); }
  });
  document.addEventListener("click", e => {
    if (e.target.id === "tclear") { const tb = document.querySelector("table.tasks"); state.cols = {}; state.q = ""; if (tb) store(tb); init(); }
    if (e.target.matches("input.pick-all")) {
      e.target.closest("table").querySelectorAll("tbody tr:not([hidden]) input[type=checkbox]")
        .forEach(b => (b.checked = e.target.checked));
    }
  });

  window.TaskFilters = { init };
  document.addEventListener("DOMContentLoaded", init);
})();
