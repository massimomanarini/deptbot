/*
 * deptbot web widget (roadmap step P.6). Paste one line in any HTML page:
 *
 *   <script src="https://YOUR-BOT-SERVER/widget.js" data-tenant="siti-veloci" defer></script>
 *
 * Optional attributes: data-color="#0b5fff" (main colour), data-position="left".
 * The widget talks only to the server it was loaded from. Text from the bot
 * is always inserted as text, never as HTML.
 */
(function () {
  "use strict";
  var script = document.currentScript;
  if (!script || !script.dataset.tenant) {
    console.warn("deptbot widget: missing data-tenant on the script tag");
    return;
  }
  var TENANT = script.dataset.tenant;
  var BASE = new URL(script.src).origin + "/v1/" + encodeURIComponent(TENANT);
  var COLOR = script.dataset.color || "#0b5fff";
  var LEFT = script.dataset.position === "left";
  var STORE_KEY = "deptbot:" + TENANT + ":session";

  var host = document.createElement("div");
  host.setAttribute("data-deptbot", TENANT);
  document.body.appendChild(host);
  var root = host.attachShadow ? host.attachShadow({ mode: "open" }) : host;

  var css = [
    ":host{all:initial}",
    "*{box-sizing:border-box;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif}",
    ".bubble{position:fixed;bottom:20px;" + (LEFT ? "left" : "right") + ":20px;width:56px;height:56px;border-radius:50%;border:0;cursor:pointer;background:" + COLOR + ";color:#fff;font-size:26px;box-shadow:0 4px 14px rgba(0,0,0,.25);z-index:2147483000}",
    ".panel{position:fixed;bottom:88px;" + (LEFT ? "left" : "right") + ":20px;width:360px;max-width:calc(100vw - 24px);height:520px;max-height:calc(100vh - 110px);background:#fff;border-radius:14px;box-shadow:0 8px 30px rgba(0,0,0,.25);display:none;flex-direction:column;overflow:hidden;z-index:2147483000;color:#1b1b1b;font-size:15px}",
    ".panel.open{display:flex}",
    ".head{background:" + COLOR + ";color:#fff;padding:12px 14px;display:flex;align-items:center;gap:8px}",
    ".head b{flex:1;font-size:16px}",
    ".head button{background:rgba(255,255,255,.2);color:#fff;border:0;border-radius:8px;padding:5px 9px;cursor:pointer;font-size:13px}",
    ".notice{font-size:12px;color:#555;background:#f4f5f7;padding:7px 12px;border-bottom:1px solid #e6e6e6}",
    ".notice a{color:" + COLOR + "}",
    ".log{flex:1;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:8px}",
    ".msg{max-width:85%;padding:8px 11px;border-radius:12px;white-space:pre-wrap;word-wrap:break-word;line-height:1.4}",
    ".bot{background:#f0f2f5;align-self:flex-start;border-bottom-left-radius:4px}",
    ".me{background:" + COLOR + ";color:#fff;align-self:flex-end;border-bottom-right-radius:4px}",
    ".wait{color:#777;font-style:italic}",
    "form{display:flex;border-top:1px solid #e6e6e6}",
    "input{flex:1;border:0;padding:13px;font-size:15px;outline:none}",
    "form button{border:0;background:none;color:" + COLOR + ";font-weight:600;padding:0 14px;cursor:pointer;font-size:15px}"
  ].join("\n");

  var style = document.createElement("style");
  style.textContent = css;
  root.appendChild(style);

  var bubble = el("button", "bubble", "\uD83D\uDCAC");
  bubble.setAttribute("aria-label", "Apri la chat");
  var panel = el("div", "panel");
  var head = el("div", "head");
  var title = el("b", null, "Assistente");
  var menuBtn = el("button", null, "Menu");
  menuBtn.title = "Torna al menu principale";
  var closeBtn = el("button", null, "\u2715");
  closeBtn.setAttribute("aria-label", "Chiudi");
  head.append(title, menuBtn, closeBtn);
  var notice = el("div", "notice", "Stai parlando con un assistente automatico.");
  var log = el("div", "log");
  log.setAttribute("aria-live", "polite");
  var form = el("form");
  var input = el("input");
  input.placeholder = "Scrivi un messaggio\u2026";
  input.maxLength = 1000;
  input.setAttribute("aria-label", "Messaggio");
  var send = el("button", null, "Invia");
  send.type = "submit";
  form.append(input, send);
  panel.append(head, notice, log, form);
  root.append(bubble, panel);

  var sessionId = null;
  var started = false;
  var busy = false;

  bubble.addEventListener("click", function () { toggle(!panel.classList.contains("open")); });
  closeBtn.addEventListener("click", function () { toggle(false); });
  menuBtn.addEventListener("click", function () { if (!busy) post({ action: "exit" }); });
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var text = input.value.trim();
    if (!text || busy) return;
    input.value = "";
    add("me", text);
    post({ text: text });
  });

  fetch(BASE + "/widget-config").then(function (r) { return r.ok ? r.json() : null; })
    .then(function (cfg) {
      if (!cfg) return;
      title.textContent = cfg.title || "Assistente";
      if (cfg.privacy_url && /^https?:\/\//.test(cfg.privacy_url)) {
        notice.textContent = "Stai parlando con un assistente automatico. ";
        var a = el("a", null, "Privacy");
        a.href = cfg.privacy_url;
        a.target = "_blank";
        a.rel = "noopener";
        notice.appendChild(a);
      }
    }).catch(function () {});

  function toggle(open) {
    panel.classList.toggle("open", open);
    if (open) {
      input.focus();
      if (!started) { started = true; start(); }
    }
  }

  function start() {
    try { sessionId = sessionStorage.getItem(STORE_KEY); } catch (e) { sessionId = null; }
    if (sessionId) { add("bot", "Bentornato! Continuiamo da dove eravamo."); return; }
    newSession();
  }

  function newSession() {
    return fetch(BASE + "/sessions", { method: "POST" })
      .then(function (r) { if (!r.ok) throw r; return r.json(); })
      .then(function (data) {
        sessionId = data.session_id;
        try { sessionStorage.setItem(STORE_KEY, sessionId); } catch (e) {}
        add("bot", data.welcome);
      })
      .catch(function () { add("bot", "Il servizio non \u00e8 raggiungibile in questo momento."); });
  }

  function post(body, retried) {
    if (!sessionId) {
      return newSession().then(function () { if (sessionId) post(body, true); });
    }
    busy = true;
    var wait = add("bot wait", "\u2026");
    return fetch(BASE + "/sessions/" + encodeURIComponent(sessionId) + "/messages", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    }).then(function (r) {
      if (r.status === 404 && !retried) {           // session expired: start a new one
        wait.remove();
        busy = false;
        sessionId = null;
        try { sessionStorage.removeItem(STORE_KEY); } catch (e) {}
        return newSession().then(function () { if (sessionId) return post(body, true); });
      }
      if (r.status === 429) throw new Error("Stai scrivendo troppo in fretta, aspetta un momento.");
      if (r.status === 413) throw new Error("Il messaggio \u00e8 troppo lungo.");
      if (!r.ok) throw new Error("Si \u00e8 verificato un errore, riprova.");
      return r.text().then(function (text) {
        wait.remove();
        var reply = "";
        parseEvents(text).forEach(function (ev) {
          if (ev.event === "delta") reply += ev.data.text || "";
        });
        add("bot", reply);
        busy = false;
      });
    }).catch(function (e) {
      wait.remove();
      busy = false;
      add("bot", (e && e.message) || "Si \u00e8 verificato un errore, riprova.");
    });
  }

  function parseEvents(text) {
    return text.split("\n\n").filter(Boolean).map(function (block) {
      var ev = { event: "message", data: {} };
      block.split("\n").forEach(function (line) {
        var i = line.indexOf(": ");
        if (i < 0) return;
        var k = line.slice(0, i), v = line.slice(i + 2);
        if (k === "event") ev.event = v;
        if (k === "data") { try { ev.data = JSON.parse(v); } catch (e) {} }
      });
      return ev;
    });
  }

  function add(cls, text) {
    var m = el("div", "msg " + cls, text);
    log.appendChild(m);
    log.scrollTop = log.scrollHeight;
    return m;
  }

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
})();
