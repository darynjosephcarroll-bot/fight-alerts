// Fight Alerts: plain JS, no build step.
(function () {
  "use strict";

  // Promotion colors come from CSS (--c-UFC etc.) so each look can tune them.
  function promoColor(p) { return /^(UFC|RIZIN|BKFC|RAF)$/.test(p) ? "var(--c-" + p + ")" : "var(--fg)"; }
  var THEMES = [
    { id: "poster", name: "Fight Poster", bg: "#0b0b0b" },
    { id: "main", name: "Main Event", bg: "#121418" },
    { id: "program", name: "Fight Program", bg: "#f4efe4" },
    { id: "neon", name: "Neon Arena", bg: "#07070e" }
  ];
  var PROMOS = ["All", "UFC", "RIZIN", "BKFC", "RAF"];
  var OVER_AFTER_MS = 4 * 3600 * 1000; // a card counts as finished 4 h after the main card starts

  var app = document.getElementById("app");
  var data = null;   // events.json
  var watch = null;  // watch.json
  var filter = localStorage.getItem("filter") || "All";
  var timer = null;
  var listScroll = 0;

  // ---------- helpers ----------
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function fmt(d, opts) { return d.toLocaleString(undefined, opts); }
  function timeStr(d) { return fmt(d, { hour: "numeric", minute: "2-digit", timeZoneName: "short" }); }
  function dayStr(d) { return fmt(d, { weekday: "short", month: "short", day: "numeric" }); }
  function sameDay(a, b) { return a.toDateString() === b.toDateString(); }
  function pad(n) { return (n < 10 ? "0" : "") + n; }

  function promoLabel(e) {
    var i = e.name.indexOf(":");
    return i > -1 ? e.name.slice(0, i) : e.name;
  }
  function headline(e) {
    var i = e.name.indexOf(":");
    if (i > -1) return e.name.slice(i + 1).trim();
    if (e.main_event) {
      var parts = e.main_event.split(/\s+vs\.?\s+/i);
      if (parts.length === 2) return lastName(parts[0]) + " vs. " + lastName(parts[1]);
      return e.main_event;
    }
    return "Matchups TBA";
  }
  function lastName(n) { var w = n.trim().split(/\s+/); return w[w.length - 1]; }
  function start(e) { return new Date(e.prelims_utc || e.main_card_utc); }
  function mainStart(e) { return new Date(e.main_card_utc || e.prelims_utc); }
  function hasPrelims(e) { return e.prelims_utc && e.main_card_utc && e.prelims_utc !== e.main_card_utc; }
  function isOver(e, now) { return now - mainStart(e) > OVER_AFTER_MS; }
  function isLive(e, now) { return now >= start(e) && !isOver(e, now); }
  function firstWatch(e) {
    var p = watch && watch.promotions[e.promotion];
    return p && p.watch.length ? p.watch[0].name : "";
  }
  function upcoming(now) {
    return data.events
      .filter(function (e) { return !isOver(e, now); })
      .filter(function (e) { return filter === "All" || e.promotion === filter; })
      .sort(function (a, b) { return start(a) - start(b); });
  }
  function relDay(d, now) {
    var tmr = new Date(now); tmr.setDate(tmr.getDate() + 1);
    if (sameDay(d, now)) return d.getHours() >= 17 ? "Tonight" : "Today";
    if (sameDay(d, tmr)) return "Tomorrow";
    return dayStr(d);
  }

  // ---------- main screen ----------
  function renderList() {
    var now = new Date();
    var list = upcoming(now);
    var next = list[0];
    var html = '<header class="top"><h1 class="brand">Fight <span>Alerts</span></h1>' +
      '<a class="bell" href="#alerts" aria-label="Alerts"><svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.7 21a2 2 0 0 1-3.4 0"/></svg>' +
      (localStorage.getItem("alertsOn") ? "" : '<span class="dot"></span>') + "</a></header>";

    if (next) {
      var s = start(next);
      html += '<a class="next" href="#e/' + encodeURIComponent(next.id) + '">' +
        '<div class="kicker">Next up · ' + esc(promoLabel(next)) + " · " + esc(relDay(s, now)) + "</div>" +
        '<div class="title">' + esc(headline(next)).replace(" vs. ", "<br>vs. ") + "</div>" +
        '<div class="row"><div id="count" class="row" style="margin:0"></div>' +
        '<div class="meta">' + (hasPrelims(next) ? "Prelims " : "Starts ") + esc(timeStr(s)) + " ~<br>" + esc(firstWatch(next)) + "</div></div>" +
        "</a>";
    }

    html += '<div class="filters" role="group" aria-label="Filter by promotion">';
    PROMOS.forEach(function (p) {
      html += '<button class="pill" data-filter="' + p + '" aria-pressed="' + (p === filter) + '">' + p + "</button>";
    });
    html += "</div>";

    var rest = list.slice(1);
    if (!list.length) {
      html += '<p class="empty">No upcoming ' + (filter === "All" ? "" : esc(filter) + " ") + "cards on the schedule yet.</p>";
    } else if (!rest.length) {
      html += '<p class="empty">Nothing else scheduled yet.</p>';
    }
    html += '<ul class="list">';
    rest.forEach(function (e) {
      var d = start(e);
      html += '<li class="item"><a href="#e/' + encodeURIComponent(e.id) + '">' +
        '<div class="date"><div class="mon">' + esc(fmt(d, { month: "short" }).toUpperCase()) + '</div><div class="day">' + d.getDate() + "</div></div>" +
        '<div class="info"><div class="tags"><span class="promo" style="color:' + promoColor(e.promotion) + '">' + esc(promoLabel(e)) + "</span>" +
        (e.title_fight ? '<span class="tag-title">TITLE</span>' : "") + "</div>" +
        '<div class="main">' + esc(headline(e)) + "</div>" +
        '<div class="sub">' + esc(fmt(d, { weekday: "short" })) + " " + esc(timeStr(d)) + " ~ · " + esc(firstWatch(e)) + "</div>" +
        "</div></a></li>";
    });
    html += "</ul>";
    app.innerHTML = html;

    app.querySelectorAll(".pill").forEach(function (b) {
      b.addEventListener("click", function () {
        filter = b.getAttribute("data-filter");
        localStorage.setItem("filter", filter);
        renderList();
      });
    });

    if (next) tick(next);
  }

  function tick(e) {
    var el = document.getElementById("count");
    if (!el) return;
    var now = new Date();
    if (isOver(e, now)) { renderList(); return; }
    if (isLive(e, now)) {
      el.innerHTML = '<div class="live">' + (now >= mainStart(e) ? "Main card live" : "Prelims live") + "</div>";
      return;
    }
    var ms = start(e) - now;
    var d = Math.floor(ms / 86400000), h = Math.floor(ms / 3600000) % 24,
        m = Math.floor(ms / 60000) % 60, s = Math.floor(ms / 1000) % 60;
    var parts = d > 0 ? [[d, "DAYS"], [h, "HRS"], [m, "MIN"]] : [[h, "HRS"], [m, "MIN"], [s, "SEC"]];
    el.innerHTML = parts.map(function (p) {
      return '<div><div class="num">' + pad(p[0]) + '</div><div class="unit">' + p[1] + "</div></div>";
    }).join("");
  }

  // ---------- event screen ----------
  function renderEvent(id) {
    var e = data.events.filter(function (x) { return x.id === id; })[0];
    if (!e) { location.hash = ""; return; }
    var color = promoColor(e.promotion);
    var s = start(e), m = mainStart(e);
    var html = '<header class="top"><a class="back" href="#">' +
      '<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M15 18l-6-6 6-6"/></svg>Back</a></header>';

    html += '<div class="ev-head" style="border-left-color:' + color + '">' +
      '<div class="tags"><span class="promo" style="color:' + color + '">' + esc(e.promotion) + "</span>" +
      (e.title_fight ? '<span class="tag-title">TITLE</span>' : "") + "</div>" +
      '<h1 class="title">' + esc(e.full_name || e.name) + "</h1>" +
      '<div class="sub">' + esc(fmt(s, { weekday: "long", month: "long", day: "numeric", year: "numeric" })) + "</div>" +
      '<div class="sub">' + esc([e.venue, e.location].filter(Boolean).join(" · ")) + "</div></div>";

    // Times
    html += '<section class="section"><h2>Start times (your time)</h2><div class="times">';
    if (hasPrelims(e)) html += timeBox("Prelims", s, m);
    html += timeBox(hasPrelims(e) ? "Main card" : "Card starts", m, s);
    html += "</div>";
    if (e.approx) html += '<p class="note">~ Approximate: typical start time for ' + esc(e.promotion) + ", not confirmed for this card.</p>";
    html += "</section>";

    // Where to watch
    var p = watch && watch.promotions[e.promotion];
    if (p) {
      html += '<section class="section"><h2>Where to watch (US)</h2><ul class="watch">';
      p.watch.forEach(function (w) {
        html += "<li><div class=\"name\">" + (w.url ? '<a href="' + esc(w.url) + '" target="_blank" rel="noopener">' + esc(w.name) + "</a>" : esc(w.name)) + "</div>" +
          '<div class="what">' + esc(w.what) + "</div>" + (w.cost ? '<div class="cost">' + esc(w.cost) + "</div>" : "") + "</li>";
      });
      html += "</ul>";
      if (p.unconfirmed) html += '<p class="note">' + esc(p.unconfirmed) + "</p>";
      html += '<p class="note">Checked ' + esc(watch.checked) + ". Prices change; confirm at checkout.</p></section>";
    }

    // Card
    html += '<section class="section"><h2>Fight card</h2>';
    if (!e.card.length) {
      html += '<p class="note">Matchups not announced yet.</p>';
    } else {
      var lastSeg = null;
      e.card.forEach(function (f) {
        var seg = f.segment || "Fight card";
        if (seg !== lastSeg) {
          var mm = seg.match(/^(.*?)\s*\((.*)\)\s*$/);
          html += '<div class="seg">' + (mm ? esc(mm[1]) + " <small>" + esc(mm[2]) + "</small>" : esc(seg)) + "</div>";
          lastSeg = seg;
        }
        html += '<div class="fight"><div class="names">' + esc(f.a) + ' <span class="vs">vs.</span> ' + esc(f.b) + "</div>" +
          '<div class="wt">' + esc(f.weight) + (f.title ? '<span class="tag-title">TITLE</span>' : "") + "</div>" +
          (f.notes ? '<div class="fnote">' + esc(f.notes) + "</div>" : "") + "</div>";
      });
    }
    html += "</section>";

    if (e.source) {
      html += '<p class="source">Source: <a href="' + esc(e.source) + '" target="_blank" rel="noopener">Wikipedia</a> (CC BY-SA 4.0)</p>';
    }
    app.innerHTML = html;
  }

  function timeBox(label, d, other) {
    return '<div class="time"><div class="lbl">' + label + "</div>" +
      '<div class="val">' + esc(fmt(d, { hour: "numeric", minute: "2-digit" })) + " ~</div>" +
      '<div class="day2">' + esc(fmt(d, { timeZoneName: "short" }).split(" ").pop()) + " · " + esc(dayStr(d)) + "</div></div>";
  }

  // ---------- alerts screen ----------
  // Public half of the VAPID key pair; the private half is a GitHub secret.
  var VAPID_PUBLIC = "BKLiqqlppGlpqeInWOe1nOgjybzl7Zds1P68cfPj1kfz0HM6ahKv6ZVXI1e2O-jjwDjdclRO6xG-yXpnS_8eC24";

  function b64urlToBytes(s) {
    s = s.replace(/-/g, "+").replace(/_/g, "/");
    while (s.length % 4) s += "=";
    var bin = atob(s), out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }
  function subToCode(sub) {
    var j = sub.toJSON();
    var slim = JSON.stringify({ endpoint: j.endpoint, keys: { p256dh: j.keys.p256dh, auth: j.keys.auth } });
    return "FA1." + btoa(slim).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }
  function isStandalone() {
    return window.navigator.standalone === true || window.matchMedia("(display-mode: standalone)").matches;
  }
  function pushSupported() {
    return "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  }

  function renderAlerts(msg) {
    var html = '<header class="top"><a class="back" href="#">' +
      '<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M15 18l-6-6 6-6"/></svg>Back</a></header>';
    html += '<div class="ev-head"><h1 class="title">Alerts</h1>' +
      '<div class="sub">A reminder the day before and about 90 minutes before the prelims of every card.</div></div>';
    html += '<section class="section" id="alerts-body"><p class="note">Checking…</p></section>';
    html += lookPicker();
    app.innerHTML = html;
    bindLookPicker();
    var body = document.getElementById("alerts-body");

    if (!pushSupported()) {
      body.innerHTML = isStandalone()
        ? '<p class="note">This phone doesn\'t support alerts. iPhone needs iOS 16.4 or newer.</p>'
        : '<h2>Add to Home Screen first</h2><ol class="steps"><li>Tap <b>Share</b> in Safari</li><li>Tap <b>Add to Home Screen</b></li><li>Open Fight Alerts from your home screen</li><li>Come back here and tap <b>Turn on alerts</b></li></ol>' +
          '<p class="note">iPhone only allows alerts from the home-screen app, not a Safari tab.</p>';
      return;
    }
    if (Notification.permission === "denied") {
      body.innerHTML = '<p class="note">Alerts are blocked. Turn them on in Settings → Notifications → Fight Alerts, then come back.</p>';
      return;
    }
    navigator.serviceWorker.ready.then(function (reg) {
      return reg.pushManager.getSubscription();
    }).then(function (sub) {
      if (sub && Notification.permission === "granted") showCode(body, sub, msg);
      else showButton(body);
    }).catch(function () { showButton(body); });
  }

  // ---------- look picker ----------
  function currentTheme() {
    var t = localStorage.getItem("theme");
    return THEMES.some(function (x) { return x.id === t; }) ? t : "poster";
  }
  function applyTheme(id) {
    var t = THEMES.filter(function (x) { return x.id === id; })[0] || THEMES[0];
    if (t.id === "poster") document.documentElement.removeAttribute("data-theme");
    else document.documentElement.setAttribute("data-theme", t.id);
    document.querySelector('meta[name="theme-color"]').setAttribute("content", t.bg);
    localStorage.setItem("theme", t.id);
  }
  function lookPicker() {
    var cur = currentTheme();
    return '<section class="section"><h2>Look</h2><div class="looks" role="group" aria-label="App look">' +
      THEMES.map(function (t) {
        return '<button class="look" data-theme-id="' + t.id + '" aria-pressed="' + (t.id === cur) + '">' +
          '<span class="sw sw-' + t.id + '" aria-hidden="true"></span>' + esc(t.name) + "</button>";
      }).join("") + "</div></section>";
  }
  function bindLookPicker() {
    app.querySelectorAll(".look").forEach(function (b) {
      b.addEventListener("click", function () {
        applyTheme(b.getAttribute("data-theme-id"));
        app.querySelectorAll(".look").forEach(function (x) { x.setAttribute("aria-pressed", String(x === b)); });
      });
    });
  }

  function showButton(body) {
    body.innerHTML = '<button class="cta" id="turn-on">Turn on alerts</button>' +
      '<p class="note">Your phone will ask to allow notifications. Tap Allow.</p>';
    document.getElementById("turn-on").addEventListener("click", function () {
      var btn = this; btn.disabled = true; btn.textContent = "Turning on…";
      // iOS needs the permission prompt to start straight from the tap.
      Notification.requestPermission().then(function (perm) {
        if (perm !== "granted") throw new Error("Notifications not allowed.");
        return navigator.serviceWorker.ready;
      }).then(function (reg) {
        return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64urlToBytes(VAPID_PUBLIC) });
      }).then(function () {
        localStorage.setItem("alertsOn", "1");
        renderAlerts("new");
      }).catch(function (err) {
        btn.disabled = false; btn.textContent = "Turn on alerts";
        var p = document.createElement("p"); p.className = "note err";
        p.textContent = (err && err.message) || "Couldn't turn on alerts.";
        body.appendChild(p);
      });
    });
  }

  function showCode(body, sub, msg) {
    localStorage.setItem("alertsOn", "1");
    var code = subToCode(sub);
    body.innerHTML = '<div class="on">' + (msg === "new" ? "Alerts allowed ✓" : "Alerts are on ✓") + "</div>" +
      "<h2>Last step: send this code to Daryn</h2>" +
      '<p class="note" style="margin-bottom:10px">Alerts start once he adds it. You only do this once.</p>' +
      '<textarea class="code" readonly rows="5">' + esc(code) + "</textarea>" +
      '<div class="btns">' + (navigator.share ? '<button class="cta" id="share">Text it</button>' : "") +
      '<button class="cta ghost" id="copy">Copy code</button></div>';
    var ta = body.querySelector(".code");
    if (navigator.share) document.getElementById("share").addEventListener("click", function () {
      navigator.share({ text: code }).catch(function () {});
    });
    document.getElementById("copy").addEventListener("click", function () {
      var b = this;
      var done = function () { b.textContent = "Copied ✓"; };
      if (navigator.clipboard) navigator.clipboard.writeText(code).then(done, function () { ta.select(); document.execCommand("copy"); done(); });
      else { ta.select(); document.execCommand("copy"); done(); }
    });
  }

  // ---------- routing ----------
  function route() {
    clearInterval(timer);
    var m = location.hash.match(/^#e\/(.+)$/);
    if (location.hash === "#alerts") {
      renderAlerts();
      window.scrollTo(0, 0);
    } else if (m) {
      listScroll = listScroll || 0;
      renderEvent(decodeURIComponent(m[1]));
      window.scrollTo(0, 0);
    } else {
      renderList();
      window.scrollTo(0, listScroll);
      timer = setInterval(function () {
        var next = upcoming(new Date())[0];
        if (next) tick(next);
      }, 1000);
    }
  }
  window.addEventListener("scroll", function () {
    if (!location.hash.match(/^#(e\/|alerts)/)) listScroll = window.scrollY;
  }, { passive: true });
  window.addEventListener("hashchange", route);

  // Re-render when the app comes back to the front (countdown, finished cards).
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible" && data) route();
  });

  // ---------- load ----------
  function getJSON(url) {
    return fetch(url, { cache: "no-cache" }).then(function (r) {
      if (!r.ok) throw new Error(url + " " + r.status);
      return r.json();
    });
  }
  Promise.all([getJSON("events.json"), getJSON("watch.json")]).then(function (res) {
    data = res[0]; watch = res[1];
    var u = document.getElementById("updated");
    if (u && data.generated_utc) u.textContent = "Schedule updated " + new Date(data.generated_utc).toLocaleDateString(undefined, { month: "short", day: "numeric" }) + ".";
    route();
  }).catch(function () {
    app.innerHTML = '<header class="top"><h1 class="brand">Fight <span>Alerts</span></h1></header>' +
      '<p class="empty">Could not load the schedule. Check your connection and reopen the app.</p>';
  });

  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () { navigator.serviceWorker.register("sw.js"); });
  }
})();
