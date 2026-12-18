// Step-by-step task form: one section at a time, Next / Back, review before saving.
(function () {
  const form = document.getElementById("taskform");
  if (!form) return;
  const steps = [...form.querySelectorAll("section.step")];
  const tabs = [...document.querySelectorAll(".stepper [data-goto]")];
  const $ = s => form.querySelector(s);
  const prev = $("[data-prev]"), next = $("[data-next]"), finish = $("[data-finish]"), save = $("[data-save]");
  const counter = $(".step-count");
  let cur = +form.dataset.step || 0;

  const fieldsOf = s => [...s.querySelectorAll("label[data-label]")];
  const inputOf = l => l.querySelector("input, select, textarea");
  const valueOf = el => el.tagName === "SELECT" ? (el.value ? el.options[el.selectedIndex].text : "") : el.value.trim();
  const invalidIn = s => [...s.querySelectorAll("input, select, textarea")].find(el => !el.checkValidity());

  // Mandatory fields on this step that the user can fill and has left empty.
  const missingIn = s => s.hasAttribute("data-review") ? [] : fieldsOf(s).filter(l => {
    const el = inputOf(l);
    return needed(l) && el && !el.readOnly && !el.disabled && !valueOf(el);
  });

  function counts() {
    steps.forEach((s, i) => {
      const tab = tabs[i];
      if (!tab || s.hasAttribute("data-review")) return;
      const editable = fieldsOf(s).map(inputOf).filter(el => el && !el.readOnly);
      const filled = editable.filter(el => valueOf(el)).length, miss = missingIn(s).length;
      tab.querySelector(".cnt").textContent = (editable.length ? `${filled} of ${editable.length} filled` : "View only") +
        (miss ? ` · ${miss} required` : "");
      tab.classList.toggle("bad", !!invalidIn(s));
      tab.classList.toggle("needs", miss > 0);
    });
  }

  // Show what is still required on step i and stop there.
  function warn(i) {
    const s = steps[i], list = missingIn(s);
    s.querySelectorAll("label.missing").forEach(l => l.classList.remove("missing"));
    s.querySelector(".step-missing")?.remove();
    if (!list.length) return false;
    list.forEach(l => l.classList.add("missing"));
    const box = document.createElement("div");
    box.className = "flash error step-missing";
    box.setAttribute("role", "alert");
    box.textContent = "Fill in the required fields before going on: " + list.map(l => l.dataset.label).join(", ") + ".";
    s.querySelector(".hint").after(box);
    inputOf(list[0]).focus();
    return true;
  }
  // First step before `upto` that still has required fields to fill, or -1.
  const firstMissing = upto => { for (let k = 0; k < upto; k++) if (missingIn(steps[k]).length) return k; return -1; };

  // Is this field mandatory now? "unbilled" / "billed" follow the GBS Invoice Number on the form.
  function needed(l) {
    const rule = l.dataset.required; if (!rule) return false;
    const inv = form.querySelector("[name=gbs_invoice_number]") || [...form.querySelectorAll("label[data-label]")].find(x => x.dataset.label === "GBS Invoice Number")?.querySelector("input");
    const billed = !!(inv && inv.value.trim());
    return rule === "always" || (rule === "unbilled" && !billed) || (rule === "billed" && billed);
  }

  function buildReview() {
    const box = document.getElementById("review");
    box.textContent = "";
    steps.forEach((s, i) => {
      if (s.hasAttribute("data-review")) return;
      const block = document.createElement("div");
      block.className = "review-block";
      const h = document.createElement("h3");
      const edit = document.createElement("button");
      edit.type = "button"; edit.className = "link"; edit.textContent = "Edit";
      edit.addEventListener("click", () => show(i));
      h.textContent = s.querySelector("h2").textContent + " ";
      h.appendChild(edit);
      const dl = document.createElement("dl");
      fieldsOf(s).forEach(l => {
        const dt = document.createElement("dt"); dt.textContent = l.dataset.label;
        const dd = document.createElement("dd"); dd.textContent = valueOf(inputOf(l)) || "—";
        if (!valueOf(inputOf(l))) dd.className = needed(l) ? "empty needed" : "empty";
        if (!valueOf(inputOf(l)) && needed(l)) dd.textContent = "— required";
        const pair = document.createElement("div");
        pair.append(dt, dd);
        dl.appendChild(pair);
      });
      block.append(h, dl);
      box.appendChild(block);
    });
  }

  function show(i) {
    cur = Math.max(0, Math.min(steps.length - 1, i));
    steps.forEach((s, j) => (s.hidden = j !== cur));
    tabs.forEach((t, j) => { t.classList.toggle("active", j === cur); t.classList.toggle("done", j < cur); });
    form.querySelector("[name=step]").value = cur;
    const last = cur === steps.length - 1;
    prev.hidden = cur === 0;
    next.hidden = last;
    finish.hidden = !last;
    save.hidden = last;
    counter.textContent = `Step ${cur + 1} of ${steps.length}`;
    if (last) buildReview();
    counts();
    const top = document.querySelector(".stepper");
    if (top && top.getBoundingClientRect().top < 0) top.scrollIntoView({ block: "start" });
  }

  next.addEventListener("click", () => {
    const bad = invalidIn(steps[cur]);
    if (bad) { bad.focus(); return; }
    if (warn(cur)) return;                       // mandatory fields first
    show(cur + 1);
  });
  prev.addEventListener("click", () => show(cur - 1));
  tabs.forEach((t, j) => t.addEventListener("click", () => {
    const k = j > cur ? firstMissing(j) : -1;    // no skipping past a step with required fields left
    if (k >= 0) { show(k); warn(k); return; }
    show(j);
  }));
  form.addEventListener("input", e => {
    counts();
    const l = e.target.closest("label.missing");
    if (l && valueOf(e.target)) l.classList.remove("missing");
    const s = steps[cur];
    if (s.querySelector(".step-missing") && !missingIn(s).length) s.querySelector(".step-missing").remove();
  });
  form.addEventListener("submit", e => {
    for (let j = 0; j < steps.length; j++) {
      const bad = invalidIn(steps[j]);
      if (bad) { e.preventDefault(); show(j); bad.focus(); return; }
    }
    if (e.submitter && e.submitter.hasAttribute("data-finish")) {   // the final Save: everything required
      const k = firstMissing(steps.length);
      if (k >= 0) { e.preventDefault(); show(k); warn(k); }
    }
  });

  // Two-click delete confirmation (no browser pop-up).
  const del = document.querySelector("[data-confirm]");
  if (del) del.addEventListener("click", () => {
    if (del.dataset.sure) return del.closest("form").submit();
    del.dataset.sure = "1"; del.textContent = "Click again to delete";
  });

  // Reopened on a later step while an earlier one still has required fields: go back to it.
  const k = firstMissing(cur);
  if (k >= 0) cur = k;
  show(cur);
})();

// Tango Module only offers the modules of the chosen Mode (Air -> Air Import / Air Export, Land -> Land Import/Export,
// Sea -> Sea Import / Sea Export). Changing the Mode clears a module that no longer matches.
(function () {
  const mod = document.querySelector("select[name=tango_module]");
  if (!mod) return;
  const modeEl = () => document.querySelector("[name=mode]") ||
    [...document.querySelectorAll("label[data-label]")].find(l => l.dataset.label === "Mode")?.querySelector("input, select");
  const all = [...mod.options].map(o => ({ value: o.value, text: o.textContent, mode: o.dataset.mode || "" }));
  function sync() {
    const m = modeEl() ? modeEl().value.trim() : "", keep = mod.value;
    const list = all.filter(o => !o.value || !m || !o.mode || o.mode === m || (o.value === keep && !o.mode));
    mod.textContent = "";
    list.forEach(o => { const el = new Option(o.text, o.value); if (o.mode) el.dataset.mode = o.mode; mod.add(el); });
    mod.value = list.some(o => o.value === keep) ? keep : "";
    if (mod.value !== keep) mod.dispatchEvent(new Event("input", { bubbles: true }));
  }
  const m = modeEl();
  if (m) m.addEventListener("change", sync);
  sync();
})();
