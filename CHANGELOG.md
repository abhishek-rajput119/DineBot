# Changelog

All changes to DineBot are recorded here, newest first.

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
