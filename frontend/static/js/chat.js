// DineBot chat client: sends turns to /api/chat and renders the streamed (SSE) reply.
(() => {
  "use strict";

  const STORE_KEY = "dinebot.chat.v1";
  const TYPE_MS = 16; // ms between typing steps (about 2 characters each)

  const $ = (id) => document.getElementById(id);
  const els = {
    messages: $("messages"), form: $("composer"), input: $("input"), send: $("send"),
    newChat: $("new-chat"), menu: $("menu"), menuToggle: $("menu-toggle"), sidebar: $("sidebar"),
    orderLine: $("order-line"), pill: $("status-pill"), history: $("history"),
    rOrder: $("r-order"), rCook: $("r-cook"), rServe: $("r-serve"),
  };

  // Chat kept in sessionStorage so a page refresh keeps the conversation.
  let chat = { token: null, transcript: [], view: null, ended: false };
  let busy = false;

  // ---------- rendering ----------
  function bubble(role, text = "") {
    const el = document.createElement("div");
    el.className = `msg ${role}`;
    el.textContent = text;
    els.messages.appendChild(el);
    scrollDown();
    return el;
  }

  function scrollDown() {
    els.messages.scrollTop = els.messages.scrollHeight;
  }

  function typingIndicator() {
    const el = document.createElement("div");
    el.className = "typing";
    el.setAttribute("aria-label", "DineBot is typing");
    el.innerHTML = "<span></span><span></span><span></span>";
    els.messages.appendChild(el);
    scrollDown();
    return el;
  }

  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Types text into a bubble at a steady, readable pace. The LLM often sends a whole
  // reply in well under a second, so tokens are buffered here and paced out; when a lot
  // is waiting the pace speeds up a little so long replies don't drag.
  function typewriter(el) {
    let shown = "", pending = "", ended = false, resolveDone;
    const done = new Promise((r) => { resolveDone = r; });
    el.classList.add("streaming");

    function tick() {
      if (pending) {
        const n = reducedMotion ? pending.length : Math.max(2, Math.ceil(pending.length / 60));
        shown += pending.slice(0, n);
        pending = pending.slice(n);
        el.textContent = shown;
        scrollDown();
      } else if (ended) {
        el.classList.remove("streaming");
        resolveDone();
        return;
      }
      setTimeout(tick, TYPE_MS);
    }
    tick();

    return {
      push(text) { pending += text; },
      // finalText is the server's full message; it wins if it differs from what streamed.
      end(finalText) {
        if (finalText != null) {
          const sofar = shown + pending;
          if (finalText.startsWith(shown)) pending = finalText.slice(shown.length);
          else if (finalText !== sofar) { shown = ""; pending = finalText; }
        }
        ended = true;
        return done;
      },
    };
  }

  function renderView(view) {
    if (!view) return;
    const current = (view.order && view.order.dish_name || "").toLowerCase();
    for (const li of els.menu.querySelectorAll(".menu-item")) {
      const dish = li.dataset.dish;
      const qty = view.menu[dish] ?? 0;
      const qtyEl = li.querySelector(".qty");
      if (qtyEl.textContent !== String(qty)) {
        qtyEl.textContent = qty;
        li.classList.remove("changed"); void li.offsetWidth; li.classList.add("changed");
      }
      li.classList.toggle("out", qty === 0);
      li.classList.toggle("low", qty > 0 && qty <= 3);
      li.classList.toggle("active", dish.toLowerCase() === current);
    }

    const o = view.order || {};
    els.orderLine.textContent = o.dish_name ? `${o.required_quantity} × ${o.dish_name}` : "No order yet";
    els.pill.textContent = view.status.replaceAll("_", " ");
    els.pill.dataset.status = view.status;
    els.rOrder.textContent = view.retries.order;
    els.rCook.textContent = view.retries.cook;
    els.rServe.textContent = view.retries.serve;

    els.history.replaceChildren();
    if (!view.history.length) {
      const li = document.createElement("li");
      li.className = "muted"; li.textContent = "No finished orders";
      els.history.appendChild(li);
    }
    for (const h of view.history) {
      const li = document.createElement("li");
      const ok = h.final_result === "COMPLETED";
      li.className = ok ? "ok" : "bad";
      li.textContent = `${h.quantity} × ${h.dish_name} — ${ok ? "completed" : "not completed"}`;
      els.history.appendChild(li);
    }
  }

  function setInputEnabled(on) {
    els.input.disabled = !on;
    els.send.disabled = !on;
    if (on) els.input.focus();
  }

  function save() {
    try { sessionStorage.setItem(STORE_KEY, JSON.stringify(chat)); } catch { /* storage full/blocked */ }
  }

  // ---------- SSE over fetch (POST) ----------
  async function* readSSE(response) {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let cut;
      while ((cut = buffer.indexOf("\n\n")) !== -1) {
        const frame = buffer.slice(0, cut);
        buffer = buffer.slice(cut + 2);
        let event = "message", data = "";
        for (const line of frame.split("\n")) {
          if (line.startsWith("event: ")) event = line.slice(7);
          else if (line.startsWith("data: ")) data += line.slice(6);
        }
        yield { event, data: data ? JSON.parse(data) : {} };
      }
    }
  }

  async function runTurn(message) {
    busy = true;
    setInputEnabled(false);
    let typing = typingIndicator();
    let live = null; // bubble being streamed token by token
    const clearTyping = () => { if (typing) { typing.remove(); typing = null; } };

    try {
      const body = message == null ? {} : { token: chat.token, message };
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || `Request failed (${res.status})`);
      }

      for await (const { event, data } of readSSE(res)) {
        if (event === "message") {          // complete message (fixed text)
          clearTyping();
          await typewriter(bubble("bot")).end(data.text);
          chat.transcript.push({ role: "bot", text: data.text });
          typing = typingIndicator();
        } else if (event === "message_start") { // LLM message: tokens follow
          clearTyping();
          live = typewriter(bubble("bot"));
        } else if (event === "token" && live) {
          live.push(data.text);
        } else if (event === "message_end") {
          if (live) await live.end(data.text);
          live = null;
          chat.transcript.push({ role: "bot", text: data.text });
          typing = typingIndicator();
        } else if (event === "state") {
          chat.token = data.token;
          chat.view = data.view;
          chat.ended = data.view.awaiting === "done";
          renderView(data.view);
        } else if (event === "error") {
          bubble("error", data.message);
        }
      }
    } catch (err) {
      bubble("error", err.message || "Network error. Please try again.");
    } finally {
      clearTyping();
      if (live) await live.end(null); // stream broke mid-message: show what arrived
      busy = false;
      save();
      if (chat.ended) {
        bubble("system", "Chat ended. Press “New chat” to start again.");
        setInputEnabled(false);
      } else {
        setInputEnabled(Boolean(chat.token));
      }
    }
  }

  // ---------- actions ----------
  els.form.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = els.input.value.trim();
    if (!text || busy || chat.ended) return;
    els.input.value = "";
    bubble("user", text);
    chat.transcript.push({ role: "user", text });
    runTurn(text);
  });

  function startNewChat() {
    if (busy) return;
    chat = { token: null, transcript: [], view: null, ended: false };
    sessionStorage.removeItem(STORE_KEY);
    els.messages.replaceChildren();
    runTurn(null);
  }
  els.newChat.addEventListener("click", startNewChat);

  els.menuToggle.addEventListener("click", () => {
    const open = els.sidebar.classList.toggle("open");
    els.menuToggle.setAttribute("aria-expanded", String(open));
  });

  // ---------- boot: restore the chat after a refresh, or start one ----------
  try {
    const saved = JSON.parse(sessionStorage.getItem(STORE_KEY) || "null");
    if (saved && saved.token) chat = saved;
  } catch { /* ignore broken storage */ }

  if (chat.token) {
    for (const m of chat.transcript) bubble(m.role, m.text);
    renderView(chat.view);
    if (chat.ended) {
      bubble("system", "Chat ended. Press “New chat” to start again.");
    } else {
      setInputEnabled(true);
    }
  } else {
    startNewChat();
  }
})();
