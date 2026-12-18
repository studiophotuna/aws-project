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

  function counts() {
    steps.forEach((s, i) => {
      const tab = tabs[i];
      if (!tab || s.hasAttribute("data-review")) return;
      const editable = fieldsOf(s).map(inputOf).filter(el => el && !el.readOnly);
      const filled = editable.filter(el => valueOf(el)).length;
      tab.querySelector(".cnt").textContent = editable.length ? `${filled} of ${editable.length} filled` : "View only";
      tab.classList.toggle("bad", !!invalidIn(s));
    });
  }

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
    show(cur + 1);
  });
  prev.addEventListener("click", () => show(cur - 1));
  tabs.forEach((t, j) => t.addEventListener("click", () => show(j)));
  form.addEventListener("input", counts);
  form.addEventListener("submit", e => {
    for (let j = 0; j < steps.length; j++) {
      const bad = invalidIn(steps[j]);
      if (bad) { e.preventDefault(); show(j); bad.focus(); return; }
    }
  });

  // Two-click delete confirmation (no browser pop-up).
  const del = document.querySelector("[data-confirm]");
  if (del) del.addEventListener("click", () => {
    if (del.dataset.sure) return del.closest("form").submit();
    del.dataset.sure = "1"; del.textContent = "Click again to delete";
  });

  show(cur);
})();
