// DineBot chat client: sends turns to /api/chat and renders the streamed (SSE) reply.
(() => {
  "use strict";

  const STORE_KEY = "dinebot.chat.v1";
  const TYPE_MS = 16;   // ms between typing steps (about 2 characters each)
  const STEP_MS = 220;  // pause before each timeline step, so kitchen events read as a sequence

  const $ = (id) => document.getElementById(id);
  const els = {
    messages: $("messages"), form: $("composer"), input: $("input"), send: $("send"),
    newChat: $("new-chat"), menu: $("menu"), menuToggle: $("menu-toggle"), sidebar: $("sidebar"),
    orderLine: $("order-line"), badge: $("status-pill"), history: $("history"), ordersLeft: $("orders-left"),
    rOrder: $("r-order"), rCook: $("r-cook"), rServe: $("r-serve"),
  };

  // Chat kept in sessionStorage so a page refresh keeps the conversation.
  // transcript items: {role: "user" | "bot", text, node?}
  let chat = { token: null, transcript: [], view: null, ended: false };
  let busy = false;

  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const sleep = (ms) => new Promise((r) => setTimeout(r, reducedMotion ? 0 : ms));

  // ---------- status vocabulary (order statuses from the backend) ----------
  const STATUS = {
    PENDING:       { tone: "info",    label: "Pending" },
    INVALID:       { tone: "error",   label: "Invalid" },
    CONFIRMED:     { tone: "success", label: "Confirmed" },
    PARTIAL:       { tone: "warning", label: "Partial" },
    NOT_AVAILABLE: { tone: "error",   label: "Unavailable" },
    CANCELLED:     { tone: "neutral", label: "Cancelled" },
    COOK_FAILED:   { tone: "error",   label: "Cook failed" },
    READY:         { tone: "success", label: "Ready" },
    SERVE_FAILED:  { tone: "error",   label: "Serve failed" },
    COMPLETE:      { tone: "success", label: "Complete" },
  };
  const FAILURE_REASON = {
    NOT_AVAILABLE: "Unavailable", INVALID: "Invalid order", PARTIAL: "Not taken",
    COOK_FAILED: "Cook failed", SERVE_FAILED: "Serve failed",
  };

  // ---------- execution timeline ----------
  // Kitchen and confirmation events are fixed texts from the order/cook/serve nodes.
  // They are shown as compact timeline steps; anything unrecognised falls back to its full text.
  const retriesLeft = (n, kind) => `${n} ${kind} ${n === "1" ? "retry" : "retries"} left`;

  function stepFor(node, text) {
    const isStep = node === "order_confirm" || node === "cook" || node === "serve" ||
      (node === "user_decision" && text.startsWith("Order confirmed"));
    if (!isStep) return null;
    let m;
    if ((m = text.match(/^Order confirmed: (.+?)\.?$/)))
      return { tone: "info", label: "Order confirmed", detail: m[1].replace(" x ", " × ") };
    if ((m = text.match(/Cooked (.+?)\. Status: READY/)))
      return { tone: "success", label: "Cooked", detail: `${m[1].replace(" x ", " × ")} · ready` };
    if ((m = text.match(/Cooking failed\. Cook retries left: (\d+)/)))
      return { tone: "error", label: "Cooking failed", detail: retriesLeft(m[1], "cook") };
    if ((m = text.match(/Retrying cook \(cook retries left: (\d+)\)/)))
      return { tone: "warning", label: "Retrying cook", detail: retriesLeft(m[1], "cook") };
    if (/Served!/.test(text))
      return { tone: "success", label: "Served", detail: "" };
    if ((m = text.match(/Serving failed\. Serve retries left: (\d+)\.\s*(.*)$/))) {
      const extra = m[2].replace(/\.$/, "");
      const detail = retriesLeft(m[1], "serve") + (extra ? ` · ${extra}` : "");
      return { tone: "error", label: "Serving failed", detail };
    }
    return { tone: "neutral", label: text.replace(/^\W+\s*/, ""), detail: "" };
  }

  function addStep(step) {
    let group = els.messages.lastElementChild;
    if (!group || !group.classList.contains("timeline")) {
      group = document.createElement("ol");
      group.className = "timeline";
      group.setAttribute("aria-label", "Order progress");
      els.messages.appendChild(group);
    }
    const li = document.createElement("li");
    li.className = `step step--${step.tone}`;
    const dot = document.createElement("span");
    dot.className = "step-dot";
    dot.setAttribute("aria-hidden", "true");
    const label = document.createElement("span");
    label.className = "step-label";
    label.textContent = step.label;
    const detail = document.createElement("span");
    detail.className = "step-detail";
    detail.textContent = step.detail;
    li.append(dot, label, detail);
    group.appendChild(li);
    scrollDown();
  }

  // ---------- chat rendering ----------
  function bubble(role, text = "") {
    const el = document.createElement("div");
    el.className = `msg ${role}`;
    el.textContent = text;
    els.messages.appendChild(el);
    scrollDown();
    return el;
  }

  // A bot message from the transcript (no animation): a timeline step or a bubble.
  function renderBot(text, node) {
    const step = stepFor(node, text);
    if (step) addStep(step); else bubble("bot", text);
  }

  function scrollDown() {
    els.messages.scrollTop = els.messages.scrollHeight;
  }

  function typingIndicator() {
    const el = document.createElement("div");
    el.className = "typing";
    el.setAttribute("role", "status");
    el.setAttribute("aria-label", "DineBot is typing");
    el.innerHTML = "<span></span><span></span><span></span>";
    els.messages.appendChild(el);
    scrollDown();
    return el;
  }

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

  // ---------- sidebar ----------
  function renderView(view) {
    if (!view) return;
    const current = (view.order && view.order.dish_name || "").toLowerCase();

    for (const li of els.menu.querySelectorAll(".menu-item")) {
      const dish = li.dataset.dish;
      const qty = view.menu[dish] ?? 0;
      const qtyEl = li.querySelector(".qty");
      if (qtyEl.dataset.qty !== String(qty)) {
        qtyEl.dataset.qty = qty;
        li.classList.remove("changed"); void li.offsetWidth; li.classList.add("changed");
      }
      qtyEl.textContent = qty === 0 ? "Sold out" : `${qty} left`;
      li.classList.toggle("out", qty === 0);
      li.classList.toggle("low", qty > 0 && qty <= 3);
      li.classList.toggle("active", dish.toLowerCase() === current);
    }

    const o = view.order || {};
    els.orderLine.textContent = o.dish_name ? `${o.required_quantity} × ${o.dish_name}` : "No order yet";
    els.orderLine.classList.toggle("empty", !o.dish_name);
    const s = STATUS[view.status] || { tone: "neutral", label: view.status.replaceAll("_", " ").toLowerCase() };
    els.badge.textContent = s.label;
    els.badge.dataset.tone = s.tone;

    for (const [el, value] of [[els.rOrder, view.retries.order], [els.rCook, view.retries.cook],
                               [els.rServe, view.retries.serve]]) {
      el.textContent = value;
      el.classList.toggle("zero", value <= 0);
    }

    if (view.orders) {
      const left = Math.max(view.orders.max - view.orders.used, 0);
      els.ordersLeft.textContent = `${left} of ${view.orders.max} orders left`;
      els.ordersLeft.classList.toggle("none", left === 0);
    }

    els.history.replaceChildren();
    if (!view.history.length) {
      const li = document.createElement("li");
      li.className = "empty";
      li.textContent = "No finished orders yet";
      els.history.appendChild(li);
    }
    view.history.forEach((h, i) => {
      const outcome = h.final_result === "COMPLETED" ? "completed"
        : h.status === "CANCELLED" ? "cancelled" : "failed";
      const tag = outcome === "completed" ? "Completed"
        : outcome === "cancelled" ? "Cancelled" : (FAILURE_REASON[h.status] || "Failed");

      const li = document.createElement("li");
      li.className = outcome;
      const item = document.createElement("span");
      item.className = "h-item";
      const idx = document.createElement("span");
      idx.className = "h-index";
      idx.textContent = i + 1;
      const name = document.createElement("span");
      name.className = "h-name";
      name.textContent = `${h.quantity} × ${h.dish_name}`;
      item.append(idx, name);
      const tagEl = document.createElement("span");
      tagEl.className = "h-tag";
      tagEl.textContent = tag;
      li.append(item, tagEl);
      els.history.appendChild(li);
    });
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
          const step = stepFor(data.node, data.text);
          if (step) {
            await sleep(STEP_MS);
            clearTyping();
            addStep(step);
          } else {
            clearTyping();
            await typewriter(bubble("bot")).end(data.text);
          }
          chat.transcript.push({ role: "bot", text: data.text, node: data.node });
          typing = typingIndicator();
        } else if (event === "message_start") { // LLM message: tokens follow
          clearTyping();
          live = typewriter(bubble("bot"));
        } else if (event === "token" && live) {
          live.push(data.text);
        } else if (event === "message_end") {
          if (live) await live.end(data.text);
          live = null;
          chat.transcript.push({ role: "bot", text: data.text, node: data.node });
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
        bubble("system", "Chat ended · start a new chat to order again");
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
    for (const m of chat.transcript) {
      if (m.role === "bot") renderBot(m.text, m.node); else bubble(m.role, m.text);
    }
    renderView(chat.view);
    if (chat.ended) {
      bubble("system", "Chat ended · start a new chat to order again");
    } else {
      setInputEnabled(true);
    }
  } else {
    startNewChat();
  }
})();
