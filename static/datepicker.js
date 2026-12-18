/* Small calendar for every DD/MM/YYYY field: opens when the field is clicked or focused, fills the
   date as DD/MM/YYYY. Typing still works; Escape or a click outside closes it. */
(function () {
  var MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  var pop = null, input = null, view = null;
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function fmt(d) { return pad(d.getDate()) + "/" + pad(d.getMonth() + 1) + "/" + d.getFullYear(); }
  function parse(v) {
    var m = String(v || "").trim().match(/^(\d{1,2})[\/,.\-](\d{1,2})[\/,.\-](\d{4})$/) ;
    if (!m) { m = String(v || "").trim().match(/^(\d{4})-(\d{2})-(\d{2})$/); if (m) m = [0, m[3], m[2], m[1]]; }
    if (!m) return null;
    var d = new Date(+m[3], +m[2] - 1, +m[1]);
    return d.getMonth() === +m[2] - 1 ? d : null;
  }
  function same(a, b) { return a && b && a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate(); }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }

  function draw() {
    pop.textContent = "";
    var picked = parse(input.value), today = new Date();
    var head = el("div", "dp-head");
    var prev = el("button", "dp-nav", "‹"), next = el("button", "dp-nav", "›");
    prev.type = next.type = "button"; prev.setAttribute("aria-label", "Previous month"); next.setAttribute("aria-label", "Next month");
    prev.onclick = function () { view = new Date(view.getFullYear(), view.getMonth() - 1, 1); draw(); };
    next.onclick = function () { view = new Date(view.getFullYear(), view.getMonth() + 1, 1); draw(); };
    head.append(prev, el("b", null, MONTHS[view.getMonth()] + " " + view.getFullYear()), next);
    pop.append(head);
    var grid = el("div", "dp-grid");
    ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"].forEach(function (d) { grid.append(el("span", "dp-dow", d)); });
    var first = new Date(view.getFullYear(), view.getMonth(), 1), lead = (first.getDay() + 6) % 7;
    for (var i = 0; i < lead; i++) grid.append(el("span"));
    var days = new Date(view.getFullYear(), view.getMonth() + 1, 0).getDate();
    for (var n = 1; n <= days; n++) {
      (function (d) {
        var b = el("button", "dp-day" + (same(d, today) ? " today" : "") + (same(d, picked) ? " on" : ""), d.getDate());
        b.type = "button";
        b.onclick = function () { choose(fmt(d)); };
        grid.append(b);
      })(new Date(view.getFullYear(), view.getMonth(), n));
    }
    pop.append(grid);
    var foot = el("div", "dp-foot"), t = el("button", "dp-link", "Today"), c = el("button", "dp-link", "Clear");
    t.type = c.type = "button";
    t.onclick = function () { choose(fmt(new Date())); };
    c.onclick = function () { choose(""); };
    foot.append(t, c);
    pop.append(foot);
  }
  function choose(v) {
    var target = input;
    target.value = v;
    target.dispatchEvent(new Event("input", { bubbles: true }));
    target.dispatchEvent(new Event("change", { bubbles: true }));
    close();
    target.focus({ preventScroll: true });
    target._dpSkip = true;  // focusing again should not reopen it
  }
  function place() {
    var r = input.getBoundingClientRect(), w = pop.offsetWidth, h = pop.offsetHeight;
    var left = Math.min(r.left, window.innerWidth - w - 8), top = r.bottom + 4;
    if (top + h > window.innerHeight - 8 && r.top - h - 4 > 8) top = r.top - h - 4;
    pop.style.left = Math.max(8, left) + "px";
    pop.style.top = top + "px";
  }
  function open(i) {
    if (i.readOnly || i.disabled) return;
    if (i._dpSkip) { i._dpSkip = false; return; }
    if (pop && input === i) return;
    close();
    input = i;
    view = parse(i.value) || new Date();
    view = new Date(view.getFullYear(), view.getMonth(), 1);
    pop = el("div", "datepicker");
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-label", "Choose a date");
    pop.addEventListener("mousedown", function (e) { e.preventDefault(); });  // keep focus in the field
    document.body.append(pop);
    document.body.classList.add("dp-open");
    draw();
    place();
  }
  function close() { if (pop) pop.remove(); pop = null; input = null; document.body.classList.remove("dp-open"); }
  function isDate(t) { return t && t.tagName === "INPUT" && t.getAttribute("placeholder") === "DD/MM/YYYY"; }

  document.addEventListener("focusin", function (e) { if (isDate(e.target)) open(e.target); else if (pop && !pop.contains(e.target)) close(); });
  document.addEventListener("click", function (e) {
    if (isDate(e.target)) { e.target._dpSkip = false; open(e.target); return; }
    if (pop && e.composedPath().indexOf(pop) < 0) close();  // (month buttons are redrawn, so not pop.contains)
  });
  document.addEventListener("input", function (e) {  // typing a full date moves the calendar to it
    if (pop && e.target === input) { var d = parse(input.value); if (d) { view = new Date(d.getFullYear(), d.getMonth(), 1); draw(); } }
  });
  document.addEventListener("keydown", function (e) {
    if (!pop) return;
    if (e.key === "Escape") { close(); }
    else if (e.key === "Tab") { close(); }
  });
  window.addEventListener("resize", function () { if (pop) place(); });
  window.addEventListener("scroll", function () { if (pop) place(); }, true);
})();
