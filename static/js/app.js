/* LettingDesk UI — progressive enhancement. Everything degrades to plain HTML. */
(function () {
  "use strict";
  var $ = function (s, c) { return (c || document).querySelector(s); };
  var $$ = function (s, c) { return Array.prototype.slice.call((c || document).querySelectorAll(s)); };

  /* ---------- top progress bar + page dim while htmx works ---------- */
  var bar = $("#progress");
  function progress(on) {
    if (!bar) return;
    if (on) {
      bar.classList.remove("done");
      bar.classList.add("on");
      document.documentElement.classList.add("loading");
    } else {
      bar.classList.remove("on");
      bar.classList.add("done");
      document.documentElement.classList.remove("loading");
      setTimeout(function () { bar.classList.remove("done"); }, 450);
    }
  }
  document.body.addEventListener("htmx:beforeRequest", function () { progress(true); });
  document.body.addEventListener("htmx:afterRequest", function () { progress(false); });
  document.body.addEventListener("htmx:responseError", function () { progress(false); });

  /* After a boosted full-page swap: move focus to the heading, scroll top. */
  document.body.addEventListener("htmx:afterSwap", function (evt) {
    if (evt.detail.target === document.body) {
      window.scrollTo(0, 0);
      var h1 = $("main h1");
      if (h1) { h1.setAttribute("tabindex", "-1"); h1.focus({ preventScroll: true }); }
    }
  });

  /* ---------- toasts (Django messages) ---------- */
  function armToast(toast) {
    if (toast.dataset.armed) return;
    toast.dataset.armed = "1";
    var close = document.createElement("button");
    close.className = "close";
    close.setAttribute("aria-label", "Dismiss");
    close.textContent = "×";
    close.addEventListener("click", function () { dismiss(toast); });
    toast.appendChild(close);
    var ttl = toast.classList.contains("error") ? 7000 : 4200;
    var timer = setTimeout(function () { dismiss(toast); }, ttl);
    toast.addEventListener("mouseenter", function () { clearTimeout(timer); });
    toast.addEventListener("mouseleave", function () {
      timer = setTimeout(function () { dismiss(toast); }, 1600);
    });
  }
  function dismiss(toast) {
    toast.classList.add("leaving");
    setTimeout(function () { toast.remove(); }, 180);
  }
  new MutationObserver(function (muts) {
    muts.forEach(function (m) {
      Array.prototype.forEach.call(m.addedNodes, function (n) {
        if (n.nodeType !== 1) return;
        if (n.classList && n.classList.contains("toast")) armToast(n);
        $$(".toast", n).forEach(armToast);
      });
    });
  }).observe(document.body, { childList: true, subtree: true });
  $$(".toast").forEach(armToast);

  /* ---------- clickable table rows ---------- */
  document.addEventListener("click", function (e) {
    var tr = e.target.closest ? e.target.closest("tr[data-href]") : null;
    if (!tr) return;
    if (e.target.closest("a, button, input, select, textarea, label")) return;
    if (window.getSelection && String(window.getSelection())) return;
    var url = tr.getAttribute("data-href");
    if (url) window.location.href = url;
  });

  /* ---------- dirty form guard ---------- */
  document.addEventListener("input", function (e) {
    var form = e.target.closest ? e.target.closest("form[data-dirty-guard]") : null;
    if (form) form.dataset.dirty = "1";
  });
  document.addEventListener("submit", function (e) {
    if (e.target.dataset) delete e.target.dataset.dirty;
  });
  window.addEventListener("beforeunload", function (e) {
    if ($("form[data-dirty-guard][data-dirty]")) {
      e.preventDefault();
      e.returnValue = "";
    }
  });

  /* ---------- keyboard: "/" focuses search ---------- */
  document.addEventListener("keydown", function (e) {
    var typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target.tagName || "")) || e.target.isContentEditable;
    if (e.key === "/" && !typing) {
      var s = $("main input[type=search]");
      if (s) { e.preventDefault(); s.focus(); s.select(); }
    }
  });

  /* ---------- command palette ---------- */
  var overlay = $("#palette-overlay");
  var paletteInput = $("#palette-q");
  var paletteList = $("#palette-list");
  var entries = [];
  var sel = 0;
  try { entries = JSON.parse($("#palette-data").textContent); } catch (err) { entries = []; }

  function paletteOpen() {
    if (!overlay) return;
    overlay.classList.add("open");
    paletteInput.value = "";
    render("");
    paletteInput.focus();
  }
  function paletteClose() {
    if (overlay) overlay.classList.remove("open");
  }
  function render(q) {
    q = q.trim().toLowerCase();
    var shown = entries.filter(function (en) {
      return !q || en.t.toLowerCase().indexOf(q) !== -1 ||
             (en.h || "").toLowerCase().indexOf(q) !== -1;
    }).slice(0, 9);
    sel = 0;
    paletteList.innerHTML = "";
    if (!shown.length) {
      var li = document.createElement("li");
      li.innerHTML = '<span class="muted">Nothing matches</span>';
      paletteList.appendChild(li);
      return;
    }
    shown.forEach(function (en, i) {
      var li = document.createElement("li");
      li.dataset.url = en.u;
      if (i === sel) li.classList.add("sel");
      var name = document.createElement("span");
      name.textContent = en.t;
      var kind = document.createElement("span");
      kind.className = "kind";
      kind.textContent = en.k || "";
      li.appendChild(name);
      li.appendChild(kind);
      li.addEventListener("click", function () { go(li); });
      li.addEventListener("mousemove", function () { select(i); });
      paletteList.appendChild(li);
    });
  }
  function select(i) {
    sel = i;
    $$("li", paletteList).forEach(function (li, j) {
      li.classList.toggle("sel", j === i);
    });
  }
  function go(li) {
    var url = li && li.dataset ? li.dataset.url : null;
    if (url) { paletteClose(); window.location.href = url; }
  }
  if (overlay) {
    document.addEventListener("keydown", function (e) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        overlay.classList.contains("open") ? paletteClose() : paletteOpen();
        return;
      }
      if (e.key === "Escape") paletteClose();
      if (!overlay.classList.contains("open")) return;
      var items = $$("li[data-url]", paletteList);
      if (e.key === "ArrowDown") { e.preventDefault(); select(Math.min(sel + 1, items.length - 1)); }
      else if (e.key === "ArrowUp") { e.preventDefault(); select(Math.max(sel - 1, 0)); }
      else if (e.key === "Enter") { e.preventDefault(); go(items[sel]); }
    });
    paletteInput.addEventListener("input", function () { render(paletteInput.value); });
    overlay.addEventListener("click", function (e) { if (e.target === overlay) paletteClose(); });
    $$("[data-palette-open]").forEach(function (b) {
      b.addEventListener("click", function (e) { e.preventDefault(); paletteOpen(); });
    });
  }

  /* ---------- autofocus first field on form pages ---------- */
  var af = $("form[data-autofocus] input:not([type=hidden]):not([type=checkbox]), form[data-autofocus] select, form[data-autofocus] textarea");
  if (af && !af.value) af.focus();
})();

/* ---------- searchable comboboxes for long dropdowns ----------
   Progressive enhancement: the native <select> stays in the DOM
   (and submits the form); we render a type-to-filter input on top. */
(function () {
  "use strict";
  var $$ = function (s, c) { return Array.prototype.slice.call((c || document).querySelectorAll(s)); };

  function enhance(sel) {
    if (sel.dataset.comboDone) return;
    sel.dataset.comboDone = "1";

    var options = $$("option", sel).map(function (o) {
      return { value: o.value, label: o.textContent.trim() };
    });
    var emptyOpt = options.filter(function (o) { return o.value === ""; })[0];
    var items = options.filter(function (o) { return o.value !== ""; });
    var required = sel.required;

    var wrap = document.createElement("div");
    wrap.className = "combo";
    var input = document.createElement("input");
    input.type = "text";
    input.className = "combo-input";
    input.autocomplete = "off";
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-expanded", "false");
    input.placeholder = sel.getAttribute("data-placeholder") || "Type to search…";
    if (required) input.required = true;

    var list = document.createElement("div");
    list.className = "combo-list";
    list.setAttribute("role", "listbox");
    list.hidden = true;

    sel.classList.add("combo-select");
    sel.setAttribute("tabindex", "-1");
    sel.setAttribute("aria-hidden", "true");
    sel.parentNode.insertBefore(wrap, sel);
    wrap.appendChild(sel);
    wrap.appendChild(input);
    if (!required && emptyOpt) {
      var clear = document.createElement("button");
      clear.type = "button";
      clear.className = "combo-clear";
      clear.setAttribute("aria-label", "Clear selection");
      clear.textContent = "×";
      clear.addEventListener("click", function () {
        pick({ value: "", label: "" });
        input.focus();
      });
      wrap.appendChild(clear);
    }
    wrap.appendChild(list);

    var active = -1;
    var shown = [];

    function currentLabel() {
      var o = sel.options[sel.selectedIndex];
      return o && o.value !== "" ? o.textContent.trim() : "";
    }
    input.value = currentLabel();

    function render(filter) {
      var f = filter.trim().toLowerCase();
      shown = items.filter(function (o) { return !f || o.label.toLowerCase().indexOf(f) !== -1; });
      list.innerHTML = "";
      active = shown.length ? 0 : -1;
      if (emptyOpt && !required) {
        var none = document.createElement("div");
        none.className = "combo-item combo-none";
        none.textContent = "— None —";
        none.addEventListener("mousedown", function (e) { e.preventDefault(); pick({ value: "", label: "" }); });
        list.appendChild(none);
      }
      if (!shown.length) {
        var d = document.createElement("div");
        d.className = "combo-empty";
        d.textContent = "No matches";
        list.appendChild(d);
        return;
      }
      shown.slice(0, 60).forEach(function (o, i) {
        var d = document.createElement("div");
        d.className = "combo-item" + (i === active ? " active" : "");
        d.setAttribute("role", "option");
        d.textContent = o.label;
        d.addEventListener("mousedown", function (e) { e.preventDefault(); pick(o); });
        d.addEventListener("mousemove", function () { setActive(i, false); });
        list.appendChild(d);
      });
    }
    function setActive(i, scroll) {
      active = i;
      $$(".combo-item", list).forEach(function (el, j) {
        var isItem = !el.classList.contains("combo-none");
        if (isItem) el.classList.toggle("active", j - (emptyOpt && !required ? 1 : 0) === i);
      });
      if (scroll !== false) {
        var el = $$(".combo-item", list)[i + (emptyOpt && !required ? 1 : 0)];
        if (el) el.scrollIntoView({ block: "nearest" });
      }
    }
    function open() {
      render(input.value === currentLabel() ? "" : input.value);
      list.hidden = false;
      input.setAttribute("aria-expanded", "true");
    }
    function close(revert) {
      list.hidden = true;
      input.setAttribute("aria-expanded", "false");
      if (revert !== false) input.value = currentLabel();
    }
    function pick(o) {
      sel.value = o.value;
      sel.dispatchEvent(new Event("change", { bubbles: true }));
      input.value = o.label;
      close(false);
    }

    input.addEventListener("focus", function () { input.select(); open(); });
    input.addEventListener("input", function () { open(); render(input.value); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { e.preventDefault(); if (list.hidden) open(); else setActive(Math.min(active + 1, shown.length - 1)); }
      else if (e.key === "ArrowUp") { e.preventDefault(); setActive(Math.max(active - 1, 0)); }
      else if (e.key === "Enter") { if (!list.hidden) { e.preventDefault(); if (shown[active]) pick(shown[active]); } }
      else if (e.key === "Escape") { close(); }
      else if (e.key === "Tab") { close(); }
    });
    input.addEventListener("blur", function () { setTimeout(function () { close(); }, 120); });
    /* If the form is re-rendered or reset externally, resync the label. */
    sel.addEventListener("change", function () {
      if (document.activeElement !== input) input.value = currentLabel();
    });
  }

  function scan(root) {
    $$("select[data-combobox]", root).forEach(enhance);
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () { scan(document); });
  } else {
    scan(document);
  }
  document.body.addEventListener("htmx:afterSwap", function () { scan(document); });
  document.body.addEventListener("htmx:load", function () { scan(document); });
})();
