/* QMT, the designer's folder: the last script of every page (written by
   scripts/dizajn/mapa.py from scripts/dizajn/mapa_poslije.js). Generated,
   not to be edited.

   The page finds its own way, so it works in the viewer's frame, opened
   alone in a tab and in Codex's browser alike. A link keeps the app's
   address (the developer diffs her files against the app's markup); a
   click on one resolves it as on qmtraining.eu from this page's own
   address (data-put), finds that page in zajednicko/stranice.js as the
   first rounds' viewer did (this page's group before any other; in a group
   the address with its query before the address alone, the raspored's two
   views each one page, and a page held only with a query answers its
   address without one),
   and goes to its file, carrying the theme and the #hash. A GET form goes
   the same way; any other form, a document, an outside address and a page
   the folder does not hold say so in a toast. A script's own navigation
   (location.href = "/poruke", after a stubbed fetch) is caught on its way
   and routed the same, where the browser tells (the Navigation API):
   otherwise the frame would show a missing file. In the viewer's frame the
   page says which it is (the list's mark) and takes the viewer's theme,
   template and reload. */
(function () {
  "use strict";
  var P = window.QMT_PREGLED, MAP = window.QMT_STRANICE;
  if (!P || !MAP) return;
  var LIVE = "https://qmtraining.eu";
  var path = location.pathname;
  // where this file sits: <root>/stranice/<grupa>/<file> or <root>/izvorno/stranice/<grupa>/<file>
  var at = /^(.*?)\/(izvorno\/)?stranice\/([^\/]+)\/([^\/]+)$/.exec(path);
  var ROOT = at ? at[1] + "/" : null;
  var IZVORNO = !!(at && at[2]);
  var MAPA = at ? decodeURIComponent(at[3]) : P.grupa;
  var DATOTEKA = at ? decodeURIComponent(at[4]) : P.stranica + ".html";

  function theme() { return document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark"; }

  function find(u) {
    var exact = u.pathname + u.search, mapped = exact, order = [];
    // the raspored's two views (7.12.2026): the switch's and the arrows' links
    // name a week or a month by its date, which is no page here; each leads
    // to that view's one page (a member's month is /raspored itself; the
    // trainer's, whose raspored opens on the week since 15.12.2026, is held
    // as /raspored?view=month, which the exact address finds first). The
    // trainer's edit mode (17.12.2026) is one page too, the group's: its
    // way in and another kind carry the kind and a day
    if (u.pathname === "/raspored" && u.search) {
      mapped = /[?&]uredi=/.test(u.search) ? "/raspored?uredi=grupni"
             : /[?&]view=month/.test(u.search) ? "/raspored"
             : /[?&](week|view=week)/.test(u.search) ? "/raspored?view=week" : exact;
    }
    MAP.grupe.forEach(function (g) { if (g.mapa === MAPA) order.push(g); });
    MAP.grupe.forEach(function (g) { if (g.mapa !== MAPA) order.push(g); });
    // This page's group before any other, and in a group: the address as it
    // is, then the raspored's view, then the address alone, and last a page
    // the folder holds only with a query (15.12.2026: "Moja članarina" links
    // to /uplata/grupni, the folder's page is /uplata/grupni?n=12, and the
    // link said "nije u pregledu"; the trainer's bare /raspored is his first
    // raspored page, the week)
    var tries = [
      function (put) { return put === exact; },
      function (put) { return put === mapped; },
      function (put) { return put === u.pathname; },
      function (put) { return put.split("?")[0] === u.pathname; }
    ];
    for (var k = 0; k < order.length; k++) {
      var list = order[k].stranice;
      for (var t = 0; t < tries.length; t++) {
        for (var i = 0; i < list.length; i++) {
          if (tries[t](list[i].put)) return {mapa: order[k].mapa, datoteka: list[i].datoteka};
        }
      }
    }
    return null;
  }

  // an href as the app's address on qmtraining.eu, or a toast and null
  function app(href) {
    var u;
    try { u = new URL(href, LIVE + P.put); } catch (e) { P.toast("Neispravna poveznica."); return null; }
    if (!/^https?:$/.test(u.protocol) || !/^(www\.)?qmtraining\.eu$/i.test(u.host)) {
      P.toast("Vanjska poveznica: " + href);
      return null;
    }
    return u;
  }

  function go(u) {
    var hit = find(u);
    if (!hit) { P.toast("Ta stranica nije u pregledu: " + u.pathname); return; }
    P.ide = true;
    try { location.href = "../" + hit.mapa + "/" + hit.datoteka + "?tema=" + theme() + u.hash; }
    finally { P.ide = false; }
  }

  window.addEventListener("click", function (e) {
    if (e.defaultPrevented) return;
    var a = e.target && e.target.closest && e.target.closest("a[href]");
    if (!a) return;
    var h = a.getAttribute("href");
    if (a.hasAttribute("data-dokument")) { e.preventDefault(); P.toast("Dokumenti se u pregledu ne otvaraju."); return; }
    if (!h || h.charAt(0) === "#" || /^javascript:/i.test(h)) return;
    e.preventDefault();
    if (/^(mailto|tel|sms):/i.test(h)) { P.toast("Poveznica: " + h); return; }
    var u = app(h);
    if (u) go(u);
  });

  window.addEventListener("submit", function (e) {
    if (e.defaultPrevented) return;
    var f = e.target, by = e.submitter;
    var method = ((by && by.getAttribute("formmethod")) || f.getAttribute("method") || "get").toLowerCase();
    if (method === "dialog") return;            // it closes its dialog and sends nothing
    e.preventDefault();
    if (method !== "get") { P.toast("Obrasci se u pregledu ne šalju."); return; }
    var act = (by && by.hasAttribute("formaction") ? by.getAttribute("formaction") : f.getAttribute("action")) || "";
    var data;
    try { data = new FormData(f, by || undefined); } catch (x) { data = new FormData(f); }
    var q = new URLSearchParams(data).toString(), parts = act.split("#");
    var u = app((parts[0] || P.put.split("?")[0]) + (q ? "?" + q : "") + (parts[1] ? "#" + parts[1] : ""));
    if (u) go(u);
  });

  // a script's own navigation: the app's address it meant, or null to let it go
  function meant(d) {
    if (d.protocol === "file:") {
      // this page with another query: the raspored's arrows build it from location.pathname
      if (d.pathname === path) return P.put.split("?")[0] + d.search + d.hash;
      if (ROOT && d.pathname.indexOf(ROOT) === 0) return null;          // a file of the folder
      return d.pathname.replace(/^\/[A-Za-z]:(?=\/)/, "") + d.search + d.hash;   // "/poruke", resolved against the disk
    }
    return /^https?:$/.test(d.protocol) ? d.href : null;
  }
  if (window.navigation && navigation.addEventListener) {
    navigation.addEventListener("navigate", function (e) {
      if (P.ide || !e.cancelable || e.navigationType === "reload" || e.navigationType === "traverse"
          || e.hashChange || e.formData || e.downloadRequest != null || !e.destination || e.destination.sameDocument) return;
      var d;
      try { d = new URL(e.destination.url); } catch (x) { return; }
      var h = meant(d);
      if (h === null) return;
      e.preventDefault();
      var u = app(h);
      if (u) go(u);
    });
  }

  // the scroll position over a reload ("Osvježi", the window coming back, Cmd+R)
  var KEY = "qmt-pregled:" + path;
  function keep() {
    try { sessionStorage.setItem(KEY, Math.round(window.scrollX) + "," + Math.round(window.scrollY)); } catch (e) {}
  }
  window.addEventListener("pagehide", keep);
  var nav = (window.performance && performance.getEntriesByType && performance.getEntriesByType("navigation")[0]) || {};
  var again = nav.type === "reload";
  try { if (sessionStorage.getItem(KEY + ":osvjezi")) { again = true; sessionStorage.removeItem(KEY + ":osvjezi"); } } catch (e) {}
  if (again) {
    var xy = null;
    try { xy = (sessionStorage.getItem(KEY) || "").split(","); } catch (e) {}
    if (xy && xy.length === 2) {
      var back = function () { window.scrollTo(+xy[0] || 0, +xy[1] || 0); };
      if (document.readyState === "complete") back(); else window.addEventListener("load", back);
    }
  }
  function refresh() {
    keep();
    var u = new URL(location.href), t = theme();
    P.ide = true;
    try {
      if (u.searchParams.get("tema") && u.searchParams.get("tema") !== t) {
        // the address names another theme than the page shows (its own switch):
        // the page's, so the reload keeps what she saw
        try { sessionStorage.setItem(KEY + ":osvjezi", "1"); } catch (e) {}
        u.searchParams.set("tema", t);
        location.replace(u.href);
      } else {
        location.reload();
      }
    } finally { P.ide = false; }
  }

  window.addEventListener("message", function (e) {
    if (window.parent === window || e.source !== window.parent || !e.data || typeof e.data !== "object") return;
    var d = e.data;
    if (d.qmt === "tema" && (d.v === "light" || d.v === "dark")) {
      document.documentElement.setAttribute("data-theme", d.v);
      try { localStorage.setItem("qmt-theme", d.v); } catch (x) {}
      try {                                     // the address too, so a reload keeps the theme
        var u = new URL(location.href);
        u.searchParams.set("tema", d.v);
        history.replaceState(history.state, "", u.href);
      } catch (x) {}
    } else if (d.qmt === "css") {               // the template again, a new address past any cache
      var old = document.getElementById("qmt-predlozak");
      if (!old) return;
      var link = old.cloneNode(false);
      link.removeAttribute("id");
      link.setAttribute("href", old.getAttribute("href").split("?")[0] + "?t=" + Date.now());
      link.onload = link.onerror = function () { old.remove(); link.id = "qmt-predlozak"; };
      old.after(link);
    } else if (d.qmt === "osvjezi") {
      refresh();
    }
  });

  if (P.okvir) {
    parent.postMessage({qmt: "stranica", mapa: MAPA, datoteka: DATOTEKA, izvorno: IZVORNO}, "*");
    // the viewer reloads the page when its window comes back (her agent edited
    // a file meanwhile): it hears of the frame's focus and blur from here
    window.addEventListener("focus", function () { parent.postMessage({qmt: "fokus"}, "*"); });
    window.addEventListener("blur", function () { parent.postMessage({qmt: "blur"}, "*"); });
  }
})();
