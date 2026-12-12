# Changelog

All changes to DineBot are recorded here, newest first.

## 2026-12-12 – UI redesign: premium dark theme, execution timeline

The frontend is restyled on a fixed set of design tokens. The graph, the API, the event format and the model are unchanged; the only backend change is the stale-menu fix below.

### Design system (`frontend/static/css/app.css`, rewritten)
- **Colour tokens:** four surface levels (app, sidebar, card, elevated), three text levels, and an amber accent for the brand and actions. Green means success, coral means failure, blue means information.
- **Shared scales:** a 4px spacing grid, an 11–15px type scale using Inter or the system font, and 6/8/10px corner radii. Borders replace glows and large shadows.
- **Focus, scrollbars and motion:** an amber focus ring on every control, subtle scrollbars, and all motion switched off under "reduce motion".
- **Removed:** the light green menu panel and its animated shining border from the previous change.

### Components
| Area | Change |
|---|---|
| Top bar | Amber cloche logo mark, name, divider and subtitle. "New chat" is a quiet outlined button with a plus icon. A softer bottom border. |
| Chat | Assistant messages sit on charcoal cards and user messages on amber-tinted cards. The conversation is centred in a readable 760px column, and long text wraps. A system divider marks the end of a chat. |
| **Execution timeline** | Order confirmed, cooked, cooking failed, retrying cook, served and serving failed are now compact steps grouped in one block, with a coloured dot, a label and the detail, e.g. "Serving failed · 1 serve retry left · No cook retries left to re-cook". Steps appear one after another about 0.2 s apart. The browser builds them from the node name and the fixed text of each message, and any unrecognised text is shown in full. Conversational and LLM messages stay as bubbles. |
| Menu | Charcoal card. Each dish row shows a green / amber / grey availability dot and "N left" or "Sold out". The dish being ordered gets a thin amber bar and tint. Hover states. |
| Current order | Dish × quantity with a status badge coloured by meaning. Order attempts, cook retries and serve retries in one compact 3-column row, red at 0. Order history shows "N of 3 orders left" and tags each order as Completed (green), a failure reason such as "Unavailable" or "Serve failed" (coral), or Cancelled (grey, struck through). |
| Composer | Dark input field with an amber focus ring, an icon send button with an aria-label, a visually hidden label, and the hint "One dish and a quantity per order · Enter to send". |
| Responsive | Narrower sidebar under 1100px. Under 860px the sidebar becomes a collapsible panel above the chat. Under 520px the subtitle, the "New chat" label and the hint are hidden, and messages use up to 94% of the width. |

### Bug fix: old chat could order a removed dish
After the menu was cut to 9 dishes, a chat restored from the browser (sessionStorage) confirmed "2 x Manchurian". Its signed token was made before the change, and it carried its own copy of the 15-dish stock. `StateCodec.load` (`backend/sessions.py`) now matches a token's stock to the current menu. It keeps the chat's stock for dishes still on the menu, drops removed dishes, and adds new dishes at full stock. Test: `test_old_token_stock_is_matched_to_current_menu`.

### Files
`frontend/static/css/app.css`, `frontend/templates/index.html`, `frontend/static/js/chat.js`, `backend/sessions.py`, `tests/test_web.py`.

Checks: `uv run pytest -q` → 23 passed. `chat.js` parsed with JavaScriptCore (`osascript -l JavaScript`), and the timeline parser was checked against every fixed kitchen and order message. There's no JS/CSS build or lint setup in the repo.

## 2026-12-12 – Smaller menu; light green menu card; order summary always in view

### Changes
| File | Change |
|---|---|
| `src/dinebot/menu.py` | Menu cut from 15 to 9 dishes: Burger, Pizza, Momos, Paneer Tikka, Noodles, Dosa, Idli, Samosa, Cold Coffee. Removed Pasta, Sandwich, French Fries, Spring Rolls, Manchurian and Garlic Bread. The kept dishes include every dish the tests use. This now differs from the 15-dish menu in `prompt.md`. |
| `frontend/static/css/app.css` | The sidebar fits the window. The order summary card never shrinks, and on a short window only the menu list scrolls inside its card, so the summary stays visible without scrolling the page. Menu rows are a little more compact. |
| `frontend/static/css/app.css` | The menu card has a light green gradient background with dark green text, and a shining border: a gradient that slowly rotates around the card, with a soft green glow. Quantity badges are dark green, low stock is amber, sold out is grey, and the dish being ordered is highlighted in amber. The animation is off when the OS "reduce motion" setting is on. |
| `frontend/templates/index.html` | Menu card gets the `menu-card` class. |

Tests: `uv run pytest -q` → 22 passed.

## 2026-12-12 – Chat ends after 3 orders

### Problem
On the web demo one chat could go on placing orders indefinitely. The reported chat had 5 orders, and the status card's "Order tries" stayed at 2–3. Every order uses LLM calls, so anyone playing with the public link could use up the Groq token budget.

### Root cause
- No limit existed on the number of orders in one chat. After every finished order the graph went back to "Would you like to order anything else?".
- "Order tries", "Cook retries" and "Serve retries" belong to one order. `prompt.md` gives each order 3 order attempts and 2 cook/serve retries, and `fresh_order_fields` resets them when the next order starts. That's why they never went down across orders. They work as designed, but they can't serve as a chat-wide limit.

### Fix
| File | Change |
|---|---|
| `config.py` | New setting `max_orders_per_chat = 3`. |
| `nodes.py` | Every finished order counts, completed or not (the length of `order_history`). When `complete` or `apologize` finishes the last allowed order, it says "You've reached the limit of 3 orders for this chat." and then goodbye, and sets `awaiting = DONE`. The reorder prompt now shows what's left: "Would you like to order anything else? (2 of 3 orders left in this chat)". |
| `routers.py`, `graph.py` | `complete` and `apologize` share `Router.after_order_finished`, which goes to END when the node set DONE and to `ask_reorder` otherwise. This replaces the fixed `complete → ask_reorder` edge and `after_apologize`. |
| `backend/sessions.py`, `streaming.py`, `app.py` | The view sent to the browser includes `orders: {used, max}`. |
| `frontend/` | The "This chat" heading shows "· 2 of 3 orders left" (red at 0). |
| `tests/test_web.py` | Added `test_chat_ends_after_three_orders_whatever_the_result` and `test_order_limit_after_a_failed_order_ends_chat`. Updated the reorder prompt text. |

The per-order counters are unchanged. A chat now makes a bounded number of LLM calls: 3 orders × (up to 3 order attempts + 3 unclear reorder replies), plus the existing cap of 40 turns per chat.

Tests: `uv run pytest -q` → 22 passed.

## 2026-12-08 – Web app (Flask + Vercel) with streaming replies

Branch: `feature/flask-web-app` (from `hotfix/reorder-attempt`).

### What's new
- A web page with the chat on the left and the menu on the right, in a dark theme. The menu shows this chat's live stock, highlights the dish being ordered and greys out sold-out dishes. Below it is a status card with order/cook/serve retries left and the orders in this chat. On small screens the menu is a collapsible panel.
- LLM replies stream from Groq to the browser over Server-Sent Events. The browser types them out at a steady pace, because Groq often sends a whole reply in under 0.1 s. Fixed messages (cook/serve updates, prompts) are typed out the same way.
- Deployable to Vercel (`api/index.py`, `vercel.json`, `requirements.txt`). See the README.

### Core change: the graph is now turn-based
A web server can't block on `input()`, so each graph run now handles one user reply:
- New `ask_order`, `ask_decision` and `ask_reorder` nodes show the question, set `state["awaiting"]` and end the run. `take_order`, `user_decision` and `reorder` read `state["user_input"]` in the next run. `Router.entry` picks the start node from `awaiting`.
- The `while` loop in `ReorderNode` is now graph edges. The unclear-reply count moved to `state["reorder_attempts_left"]`, and the short re-ask flag moved to `state["decision_reask"]`.
- Nodes no longer print. They send events through LangGraph's stream writer. `RestaurantOrderAgent.turn()` yields them, and `run(io)` drives a whole chat for the console and the scenario tests.
- Menu stock is part of the state (`menu_stock`), so each chat has its own stock.
- `OrderLLM.compose()` is replaced by `compose_stream()` (Groq `stream=True`).
- All retry rules and routing are unchanged. The 10 existing scenario tests pass without changes to their scripts.

### State is kept by the browser (no database)
After each turn the server signs the state with `itsdangerous` and `DINEBOT_SECRET_KEY`, and the browser sends the token back with the next message. A modified token gets 400. The message history isn't in the token, so it stays about 0.5 KB. On Vercel `DINEBOT_SECRET_KEY` is required. Locally a random key is used, with a warning. Public-link limits: 300 characters per message, 40 turns per chat.

### Bug found while testing
After an off-topic reply at the decision step, the LLM-written message said "you have 0 attempts left" when 1 was left. The node passed the correct number, but the LLM subtracted one again. The count is now fixed text in the re-ask: "That used one order attempt (1 left). Please choose: …". The LLM message only explains that the bot is a food-ordering agent.

### Files
| Path | Change |
|---|---|
| `src/dinebot/state.py` | `Awaiting`, `user_input`, `decision_reask`, `reorder_attempts_left`, `menu_stock` |
| `src/dinebot/nodes.py` | Ask/reply node split; stream-writer output; per-chat stock |
| `src/dinebot/routers.py`, `graph.py` | Entry router, new edges, `turn()` / `run(io)` |
| `src/dinebot/llm.py` | `compose_stream()` |
| `src/dinebot/console.py`, `main.py` | `ConsoleIO` / `ScriptedIO` use `show(event)` / `read()` |
| `src/dinebot/menu.py` | `Menu.stock()` |
| `backend/` | Flask app, signed state token, SSE streaming |
| `frontend/` | Page, dark theme CSS, chat client |
| `api/index.py`, `vercel.json`, `requirements.txt`, `.vercelignore` | Vercel deployment |
| `pyproject.toml` | Added `flask`; pytest `pythonpath = ["."]` |
| `tests/test_web.py` | 10 offline tests with a fake LLM: SSE events, streaming, per-chat stock, short re-ask, reorder limit, tampered token, bad input, LLM failure |
| `README.md` | Local run, Vercel deploy, API, layout |

Tests: `uv run pytest -q` → 20 passed.

## 2026-11-30 – Shorter re-ask at the decision step; limit on unclear replies to "order anything else?"

### Problems
1. When a customer gave an off-topic or unclear reply at the "different order or cancel?" step, the LLM wrote the whole explanation of the failed order again ("rajkachori is not available…"). This felt repetitive and did not respond to what the customer had said.
2. At "Would you like to order anything else?" there was no limit on unclear or gibberish replies. The bot asked again forever, and those replies never cost an attempt.

### Changes
| File | Change |
|---|---|
| `nodes.py` | `UserDecisionNode` checks whether it is asking again, which is the case when its own message was the last one in the chat. If so, it shows only the options, e.g. "Please choose: place a different order, or cancel." The status is not explained again. The first time it asks, it still uses the full LLM-written explanation. |
| `config.py` | New setting `reorder_attempts = 3`. |
| `graph.py` | Passes `reorder_attempts` to `ReorderNode`. |
| `nodes.py` | Each unclear reply to `ReorderNode` now costs one attempt, and the clarify message shows how many are left. After 3 unclear replies the bot says "Sorry, I still couldn't understand your reply, so I'll end the chat here.", then goodbye, then END. A clear "no", a dish, or "yes" works as before. The counter starts again at 3 each time the bot asks "order anything else?". |
| `tests/test_scenarios.py` | The rajkachori test now also checks that exactly one short "Please choose:" re-ask appears. Added `test_three_gibberish_reorder_replies_end_chat`. |

Tests: `uv run pytest -q` → 10 passed.

## 2026-11-30 – Off-topic reply at the "different order or cancel?" step gets the food-agent message

### Bug
The customer ordered "4 rajkachori", which is not on the menu. The bot asked them to place a different order or cancel. They replied "give me cricket updates for india team" and then "i want cricket update". Both times the bot only said "Sorry, I couldn't act on that reply." and then repeated its question. After the second reply the chat ended because the order attempts were used up. The bot never said it is a food-ordering agent, which `prompt.md` requires for input unrelated to food. It also never warned that each reply was using up an order attempt.

### Root cause
- `OrderLLM.interpret_decision` (`llm.py`) had no way to mark a reply as off-topic. Its prompt grouped "requests unrelated to food ordering" under `unclear`.
- `UserDecisionNode` (`nodes.py`) answered every `unclear` reply with the fixed text "Sorry, I couldn't act on that reply." and took away one attempt without saying so.
- `TakeOrderNode` already gives the "I'm a food-ordering agent" reply, but only on the first order prompt. The decision prompt never got the same handling.

Ending the chat after 3 attempts is correct according to `prompt.md`, and TC4 also counts an unrelated question as an attempt. What was wrong is the reply the customer got along the way.

### Fix
| File | Change |
|---|---|
| `llm.py` | `interpret_decision` has a new action, `unrelated`, for off-topic questions or requests such as sports, news, weather or code. `unclear` now covers only gibberish or food-related replies the bot cannot interpret. |
| `nodes.py` | For an `unrelated` reply, `UserDecisionNode` now says it is a food-ordering AI agent and not a general-purpose assistant, and that the reply used one order attempt, with the number left. The `unclear` reply also states the attempts left. Both still cost one attempt, as before. |
| `tests/test_scenarios.py` | Added `test_unrelated_reply_at_decision_gets_food_agent_message`, which replays the reported chat. |

Tests: `uv run pytest -q` → 9 passed.

## 2026-11-29 – Unclear reply to "order anything else?" no longer ends the chat

### Bug
After an order finished, the bot asked "Would you like to order anything else?". The customer typed "raja", and the bot said "Goodbye" and quit. The customer never said they were done.

### Root cause
- `OrderLLM.interpret_reorder` (`llm.py`) told the LLM that `no` means "they decline, **or the reply is unrelated to ordering food**". "raja" is not a dish, so the LLM correctly returned `no`.
- Any action not on the allowed list, including broken JSON (`{}`), also fell back to `no`.
- `ReorderNode` (`nodes.py`) treats every reply that is not `new_order` or `yes` as goodbye.

As a result, "I don't understand you" and "I'm done" led to the same outcome: the chat ended.

### Fix
| File | Change |
|---|---|
| `llm.py` | `interpret_reorder` now has a fourth action, `unclear`, for gibberish, unrelated or uninterpretable replies. `no` is only returned for a clear decline ("no", "nothing", "that's all", "bye", "exit"). Invalid or missing actions fall back to `unclear` instead of `no`. |
| `nodes.py` | `ReorderNode` keeps asking for clarification ("Sorry, I didn't catch that… or say 'no' to finish") while the reply is `unclear`. Only an explicit `no` ends the chat. |
| `tests/test_scenarios.py` | Added `test_unclear_reorder_reply_is_asked_again_not_exit`, which replays "raja" followed by "no". |

### Behaviour after the fix
- Reply is unclear: the bot asks again and gives an example of a valid reply.
- Reply is a clear "no" or "bye": goodbye, END.
- Reply names a dish, or says "yes": next order, same as before.

The reorder prompt has no attempt limit, so the chat ends only when the customer says so. This is different from order attempts, which `prompt.md` limits to 3.

Tests: `uv run pytest -q` → 8 passed.

## 2026-11-29 – Chat ends when order attempts are exhausted

### Bug
When a customer used up all 3 order attempts (for example, three inputs that were not food orders), the bot apologised with "all order attempts have been used up". It then still asked "Would you like to order anything else?" and waited for more input. The spec in `prompt.md` says the system must go to END at that point.

**Cause:** `graph.py` had a fixed edge `apologize → reorder`, so every apology went on to the reorder prompt, whatever the reason for it.

### Fix
| File | Change |
|---|---|
| `state.py` | Added `ORDER_STAGE_STATUSES` and `order_attempts_exhausted(state)`. The helper returns true when `order_retries <= 0` and the status is `INVALID`, `PARTIAL` or `NOT_AVAILABLE`. |
| `routers.py` | Added `Router.after_apologize`. It goes to END when order attempts are exhausted and to `reorder` otherwise. |
| `graph.py` | Replaced the fixed `apologize → reorder` edge with a conditional edge that uses `after_apologize`. |
| `nodes.py` | `ApologizeNode` now adds "Thank you for visiting! Goodbye. 👋" when the chat ends there. |
| `tests/test_scenarios.py` | `run_scenario` now checks that every scripted user reply was used, so any extra prompt fails the test. TC1 and TC4 no longer pass a reorder reply. Added `test_three_unrelated_inputs_end_without_reorder_prompt` as a regression test for this bug. |

### Behaviour after the fix
- Order attempts exhausted: apology, goodbye, END.
- Customer cancels, or cooking/serving fails after all retries: apology, then "order anything else?" (unchanged).

Tests: `uv run pytest -q` → 7 passed.
