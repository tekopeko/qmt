/* QMT, the designer's folder: the first script of every page (written by
   scripts/dizajn/mapa.py from scripts/dizajn/mapa_prije.js). Generated, not
   to be edited.

   It runs before the page's own scripts (build.py's preview did the same
   from its shell): the theme from the address (?tema=light|dark, which the
   viewer and the links carry; without it the app's own script decides),
   the app's own flags set so no install banner shows, and nothing the app
   does reaches a server: fetch, the service worker, EventSource, history
   and form.submit made harmless. Its tag's data-put is the page's address
   in the app, which the links' routing starts from (pregled-poslije.js). */
(function () {
  "use strict";
  var me = document.currentScript;
  var P = window.QMT_PREGLED = {
    put: (me && me.getAttribute("data-put")) || "/",
    grupa: (me && me.getAttribute("data-grupa")) || "",
    stranica: (me && me.getAttribute("data-stranica")) || "",
    // in the viewer's frame (pregled.html names its iframe) the viewer shows
    // the toasts and marks the list; opened alone, or in any other frame,
    // the page shows its own
    okvir: window.parent !== window && window.name === "qmt-pregled",
    // set while the folder's own scripts navigate (pregled-poslije.js lets those through)
    ide: false
  };

  var tema = /[?&]tema=(light|dark)(?:&|$)/.exec(location.search);
  try {
    localStorage.setItem("qmt-a2hs", "installed");
    localStorage.setItem("qmt-phone", String(Date.now()));
    if (tema) localStorage.setItem("qmt-theme", tema[1]);
  } catch (e) {}
  if (tema) document.documentElement.setAttribute("data-theme", tema[1]);

  var box, timer;
  P.toast = function (text) {
    if (P.okvir) {
      try { parent.postMessage({qmt: "toast", text: String(text)}, "*"); return; } catch (e) {}
    }
    function show() {
      if (!box) {
        box = document.createElement("div");
        box.id = "qmt-pregled-toast";
        box.setAttribute("role", "status");
        box.setAttribute("aria-live", "polite");
        box.style.cssText = "position:fixed;left:50%;bottom:22px;transform:translateX(-50%);z-index:2147483647;" +
          "box-sizing:border-box;max-width:calc(100vw - 32px);padding:9px 16px;border-radius:10px;" +
          "background:#1d1d1f;color:#fff;font:13px/1.4 system-ui,-apple-system,'Segoe UI',sans-serif;" +
          "box-shadow:0 6px 24px rgba(0,0,0,.25);pointer-events:none;opacity:0;transition:opacity .2s";
        document.body.appendChild(box);
      }
      box.textContent = String(text);
      box.style.opacity = "1";
      clearTimeout(timer);
      timer = setTimeout(function () { box.style.opacity = "0"; }, 2600);
    }
    if (document.body) show(); else document.addEventListener("DOMContentLoaded", show);
  };

  window.fetch = function () { return Promise.reject(new Error("pregled")); };
  var SW = {
    register: function () { return Promise.reject(new Error("pregled")); },
    ready: new Promise(function () {}),
    getRegistration: function () { return Promise.resolve(undefined); },
    getRegistrations: function () { return Promise.resolve([]); },
    addEventListener: function () {}, removeEventListener: function () {}, controller: null
  };
  try { Object.defineProperty(navigator, "serviceWorker", {get: function () { return SW; }, configurable: true}); } catch (e) {}
  window.EventSource = function () {
    this.close = function () {};
    this.addEventListener = function () {};
    this.removeEventListener = function () {};
  };
  // a file's address cannot take the app's path: the browser refuses it
  // (a SecurityError the page's own script would not expect)
  ["pushState", "replaceState"].forEach(function (k) {
    var f = history[k];
    history[k] = function () { try { return f.apply(history, arguments); } catch (e) {} };
  });
  HTMLFormElement.prototype.submit = function () { P.toast("Obrasci se u pregledu ne šalju."); };
})();
