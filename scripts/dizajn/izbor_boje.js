/* QMT — "Vlastite boje": a colour scheme from three picked colours (7.12.2026).

   The owner: "we only choose a type of red, green and yellow and we use grey
   and black". The trainer picks a red, a green and a gold; this file derives
   from them the three families of a base scheme (one of sheme/*.css), in
   both themes, and keeps the rest of the base as it is: its greys, its bar,
   its cards' grounds, its indigo, its shadows. The same three colours on the
   same base always give the same tokens.

   It exists once. izbor.py inlines it into the trainer's page
   (izbor_shell.html), and `izbor.py --decode` runs it in Playwright's
   Chromium, so the scheme a sent code decodes to is the one the page showed.

   The rules (OKLCH: Björn Ottosson's OKLab in polar form; lightness moves,
   hue and chroma are kept, the chroma lowered only where sRGB cannot hold
   it at that lightness):
   - A FILL is the picked colour as it is: --accent-fill, --good-fill.
   - The words on a fill (--accent-ink, --good-ink) are white or the base's
     near-black (the darkest of its light theme's --text and the words it
     writes on its fills), whichever reads better on it; when neither
     reaches 4.5:1 the field says so (warn).
   - A fill's hover is the fill 0.07 lighter or darker, away from its words,
     so the words read at least as well on it.
   - A colour used as TEXT (--accent, --accent-strong, --accent-tint-ink,
     --alert-ink, --good, --good-strong, --warn and their --card-* twins) is
     the picked colour at the lightness nearest its own where it reaches
     4.5:1 on every ground it stands on in that theme of the base: the
     page's three greys (or the card's four grounds), and for an ink on its
     own tint that tint over each of them (tests/test_colours.py's pairs,
     and the card's red, which that test does not list). A token the base
     writes as var(...) keeps the reference (her dark theme's red text is
     var(--text), and a light card's inner set points at the page's), and
     what references an ink adds its grounds to the ink's.
   - A tint (--accent-dim, --accent-dim-hover, --warn-soft, twins) and the
     red button's glow (--shadow-btn) keep the base's alpha with the picked
     colour.
   - The calendars' fill (--good-deep) is the picked green darkened until
     white on it reaches 4.5:1; its number (--good-deep-ink) is white.
   - The tokens of the indigo, the greys, the bar and the shadows are the
     base's.
   - A family whose colour is the base's own (the field not changed) is the
     base's family as it is, token for token (Fable's review, 7.12.2026):
     "Vlastite boje" starts as exactly the base, a change of one colour
     moves that colour's family alone, and the calendars keep the base's
     own green until he picks another. */
(function (root) {
  "use strict";

  var PAGE = ["bg", "surface", "surface-2"];
  var CARD = ["card-bg", "card-ground", "card-surface", "card-surface-2"];
  var TARGET = 4.5;
  var HOVER = 0.07;
  var WHITE = [255, 255, 255];

  // which family each token is (0 red, 1 green, 2 gold) and its role
  var ROLE = {
    "accent-fill": [0, "fill"], "accent-fill-hover": [0, "hover"], "accent-ink": [0, "on"],
    "accent": [0, "ink"], "accent-strong": [0, "ink"], "accent-tint-ink": [0, "ink"], "alert-ink": [0, "ink"],
    "card-accent": [0, "ink"], "card-accent-strong": [0, "ink"], "card-accent-tint-ink": [0, "ink"],
    "card-alert-ink": [0, "ink"],
    "accent-dim": [0, "tint"], "accent-dim-hover": [0, "tint"], "card-accent-dim": [0, "tint"],
    "card-accent-dim-hover": [0, "tint"], "shadow-btn": [0, "glow"],
    "good-fill": [1, "fill"], "good-fill-hover": [1, "hover"], "good-ink": [1, "on"],
    "good": [1, "ink"], "good-strong": [1, "ink"], "card-good": [1, "ink"], "card-good-strong": [1, "ink"],
    "good-deep": [1, "deep"], "good-deep-ink": [1, "deep-on"],
    "warn": [2, "ink"], "card-warn": [2, "ink"], "warn-soft": [2, "tint"], "card-warn-soft": [2, "tint"]
  };
  // where each ink stands: its grounds, and the tints it stands on over them
  var ON = {
    "accent": [PAGE, []], "accent-strong": [PAGE, []], "alert-ink": [PAGE, []],
    "accent-tint-ink": [PAGE, ["accent-dim", "accent-dim-hover"]],
    "good": [PAGE, []], "good-strong": [PAGE, []], "warn": [PAGE, ["warn-soft"]],
    "card-accent": [CARD, []], "card-accent-strong": [CARD, []], "card-alert-ink": [CARD, []],
    "card-accent-tint-ink": [CARD, ["card-accent-dim", "card-accent-dim-hover"]],
    "card-good": [CARD, []], "card-good-strong": [CARD, []], "card-warn": [CARD, ["card-warn-soft"]]
  };
  var FAMILY = ["red", "green", "gold"];

  // ---------- colours: sRGB, WCAG contrast (as tests/test_colours.py), OKLCH ----------

  function hex(rgb) {
    return "#" + rgb.map(function (v) { var s = Math.round(v).toString(16); return s.length < 2 ? "0" + s : s; }).join("");
  }
  function rgbOf(value) {
    var v = String(value).trim().toLowerCase();
    if (v.charAt(0) === "#") {
      var h = v.slice(1);
      if (h.length === 3) h = h.charAt(0) + h.charAt(0) + h.charAt(1) + h.charAt(1) + h.charAt(2) + h.charAt(2);
      return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
    }
    var n = v.match(/[0-9.]+/g) || ["0", "0", "0"];
    return [+n[0], +n[1], +n[2]];
  }
  function alphaOf(value) {
    var n = String(value).match(/rgba\(([^)]*)\)/i);
    if (!n) return 1;
    var parts = n[1].split(",");
    return parts.length > 3 ? parseFloat(parts[3]) : 1;
  }
  function linear(c) { c = c / 255; return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); }
  function luminance(rgb) { return 0.2126 * linear(rgb[0]) + 0.7152 * linear(rgb[1]) + 0.0722 * linear(rgb[2]); }
  function contrast(a, b) {
    var x = luminance(a), y = luminance(b);
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
  }
  function over(tint, ground) {
    // a tint as it looks on its ground (an rgba over a solid; a hex as it is)
    var a = alphaOf(tint), c = rgbOf(tint);
    return [0, 1, 2].map(function (i) { return c[i] * a + ground[i] * (1 - a); });
  }

  function oklch(rgb) {
    var r = linear(rgb[0]), g = linear(rgb[1]), b = linear(rgb[2]);
    var l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
    var m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
    var s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
    var L = 0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s;
    var A = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s;
    var B = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s;
    return [L, Math.sqrt(A * A + B * B), Math.atan2(B, A)];
  }
  function linearOf(L, C, h) {
    var A = C * Math.cos(h), B = C * Math.sin(h);
    var l = L + 0.3963377774 * A + 0.2158037573 * B;
    var m = L - 0.1055613458 * A - 0.0638541728 * B;
    var s = L - 0.0894841775 * A - 1.2914855480 * B;
    l = l * l * l; m = m * m * m; s = s * s * s;
    return [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s];
  }
  function inGamut(c) { return c[0] >= -1e-4 && c[0] <= 1.0001 && c[1] >= -1e-4 && c[1] <= 1.0001 && c[2] >= -1e-4 && c[2] <= 1.0001; }
  function byte(c) {
    c = Math.max(0, Math.min(1, c));
    return Math.round(255 * (c <= 0.0031308 ? 12.92 * c : 1.055 * Math.pow(c, 1 / 2.4) - 0.055));
  }
  function at(L, C, h) {
    // the hue at that lightness, its chroma the given one or as much as sRGB holds there
    if (L <= 0) return [0, 0, 0];
    if (L >= 1) return [255, 255, 255];
    var c = linearOf(L, C, h);
    if (!inGamut(c)) {
      var lo = 0, hi = C;
      for (var i = 0; i < 24; i++) {
        var mid = (lo + hi) / 2;
        if (inGamut(linearOf(L, mid, h))) lo = mid; else hi = mid;
      }
      c = linearOf(L, lo, h);
    }
    return [byte(c[0]), byte(c[1]), byte(c[2])];
  }
  function nearest(pick, ok, darkerOnly) {
    // the pick at the lightness nearest its own where ok() holds: steps of
    // .01 out from it, then back in steps of .001 (darker first on a tie);
    // null if no lightness of its hue will do
    if (ok(pick)) return pick;
    var o = oklch(pick), best = null, bestAt = 2;
    var ways = darkerOnly ? [-1] : [-1, 1];
    for (var w = 0; w < ways.length; w++) {
      var dir = ways[w];
      for (var k = 1; k <= 100; k++) {
        var L = o[0] + dir * k / 100;
        if (!ok(at(L, o[1], o[2])) && L > 0 && L < 1) continue;
        for (var j = (k - 1) * 10 + 1; j <= k * 10; j++) {
          var c = at(o[0] + dir * j / 1000, o[1], o[2]);
          if (ok(c)) {
            if (j / 1000 < bestAt) { bestAt = j / 1000; best = c; }
            break;
          }
        }
        break;
      }
    }
    return best;
  }

  // ---------- a scheme's tokens ----------

  function table(pairs) { var t = {}; pairs.forEach(function (p) { t[p[0]] = p[1]; }); return t; }
  function ref(value) { var m = /^var\(--([a-z0-9-]+)\)$/.exec(String(value).trim()); return m ? m[1] : null; }
  function resolve(t, name) {
    var v = t[name], seen = 0;
    while (ref(v) && seen++ < 20) v = t[ref(v)];
    return v;
  }
  function own(scheme) {
    // the base's own red, green and gold: the light theme's red and green
    // fills and its gold
    var t = table(scheme.light);
    return [resolve(t, "accent-fill"), resolve(t, "good-fill"), resolve(t, "warn")].map(function (v) { return hex(rgbOf(v)); });
  }
  function tinted(value, rgb) {
    // rgba(r, g, b, a) with another colour, its alpha as written
    return String(value).replace(/rgba\(\s*[0-9.]+\s*,\s*[0-9.]+\s*,\s*[0-9.]+\s*,/gi, function () {
      return "rgba(" + Math.round(rgb[0]) + ", " + Math.round(rgb[1]) + ", " + Math.round(rgb[2]) + ",";
    });
  }

  function theme(pairs, picks, nearBlack, warn, keep) {
    // keep[f]: family f's colour is the base's own, so its tokens stay the base's
    var base = table(pairs), out = {}, name;
    for (name in base) out[name] = base[name];
    var rgb = picks.map(rgbOf);
    var onFill = [];
    [0, 1].forEach(function (f) {
      var a = contrast(WHITE, rgb[f]), b = contrast(nearBlack, rgb[f]);
      onFill[f] = a >= b ? WHITE : nearBlack;
      if (!keep[f] && Math.max(a, b) < TARGET) warn[FAMILY[f]] = true;
    });
    // fills, their words and hovers, tints and the glow, the calendars' green
    for (name in base) {
      var role = ROLE[name];
      if (!role) continue;
      var f = role[0], kind = role[1], pick = rgb[f];
      if (keep[f]) continue;
      if (kind === "fill") out[name] = hex(pick);
      else if (kind === "on") out[name] = hex(onFill[f]);
      else if (kind === "hover") {
        var o = oklch(pick);
        out[name] = hex(at(o[0] + (onFill[f] === WHITE ? -HOVER : HOVER), o[1], o[2]));
      } else if (kind === "deep") {
        var deep = nearest(pick, function (c) { return contrast(WHITE, c) >= TARGET; }, true);
        out[name] = hex(deep || [0, 0, 0]);
      } else if (kind === "deep-on") out[name] = "#ffffff";
      else if ((kind === "tint" || kind === "glow") && !ref(base[name])) out[name] = tinted(base[name], pick);
    }
    // the inks: each literal one on its grounds and its referrers' grounds
    var where = {};
    Object.keys(ON).forEach(function (name) {
      if (!(name in base)) return;
      var v = base[name], end = name, seen = 0;
      // follow the references down to the literal ink they end at
      while (ref(v) && seen++ < 20) { end = ref(v); v = base[end]; }
      if (!ROLE[end] || ROLE[end][1] !== "ink") return;   // var(--text) and the like: not a family's
      (where[end] = where[end] || []).push(name);
    });
    Object.keys(where).forEach(function (ink) {
      var grounds = [];
      where[ink].forEach(function (user) {
        var spec = ON[user];
        spec[0].forEach(function (g) {
          var ground = rgbOf(resolve(out, g));
          grounds.push(ground);
          spec[1].forEach(function (tint) { grounds.push(over(resolve(out, tint), ground)); });
        });
      });
      var f = ROLE[ink][0];
      if (keep[f]) return;
      var c = nearest(rgb[f], function (x) {
        for (var i = 0; i < grounds.length; i++) if (contrast(x, grounds[i]) < TARGET) return false;
        return true;
      }, false);
      if (!c) {
        warn[FAMILY[f]] = true;
        c = grounds.reduce(function (s, g) { return s + luminance(g); }, 0) / grounds.length > 0.18 ? [0, 0, 0] : WHITE;
      }
      out[ink] = hex(c);
    });
    // an ink the base keeps as a reference (her dark theme's red words are
    // var(--text)) keeps it; where a picked colour's tint lightens under
    // it past 4.5:1 (the quiet button's words), its field says so
    Object.keys(ON).forEach(function (name) {
      if (!(name in base) || !ref(base[name])) return;
      var ink = rgbOf(resolve(out, name)), f = ROLE[name][0];
      if (keep[f]) return;
      ON[name][0].forEach(function (g) {
        var ground = rgbOf(resolve(out, g));
        if (contrast(ink, ground) < TARGET) warn[FAMILY[f]] = true;
        ON[name][1].forEach(function (tint) {
          if (contrast(ink, over(resolve(out, tint), ground)) < TARGET) warn[FAMILY[f]] = true;
        });
      });
    });
    return pairs.map(function (p) { return [p[0], out[p[0]]]; });
  }

  function nearBlackOf(scheme) {
    // the base's near-black: the darkest of its light theme's text and the
    // words it writes on its own fills (Plava's green button has #16200a,
    // darker than its slate text, and its own green reads only with that)
    var t = table(scheme.light);
    return ["text", "accent-ink", "good-ink", "admin-ink"].map(function (n) { return rgbOf(resolve(t, n)); })
      .reduce(function (a, b) { return luminance(b) < luminance(a) ? b : a; });
  }

  function derive(scheme, picks) {
    // {light, dark: [[token, value], …] in the base's order, warn: {red,
    // green, gold}: true where no words read at 4.5:1}
    picks = picks.map(function (p) { p = String(p).trim(); return hex(rgbOf(p.charAt(0) === "#" ? p : "#" + p)); });
    var nearBlack = nearBlackOf(scheme);
    var warn = {red: false, green: false, gold: false};
    var mine = own(scheme);
    var keep = picks.map(function (p, i) { return p.toLowerCase() === mine[i].toLowerCase(); });
    return {light: theme(scheme.light, picks, nearBlack, warn, keep),
            dark: theme(scheme.dark, picks, nearBlack, warn, keep), warn: warn, picks: picks};
  }

  function css(scheme) {
    // the two blocks, as base.html's selectors write them
    function block(pairs) { return pairs.map(function (p) { return "--" + p[0] + ": " + p[1] + ";"; }).join(" "); }
    return ':root, [data-theme="light"] { ' + block(scheme.light) + " }\n" +
           '[data-theme="dark"] { ' + block(scheme.dark) + " }\n";
  }

  root.QMTBoje = {derive: derive, own: own, css: css, contrast: contrast, rgbOf: rgbOf, hex: hex,
                  resolve: function (pairs, name) { return resolve(table(pairs), name); }};
})(typeof window !== "undefined" ? window : this);
