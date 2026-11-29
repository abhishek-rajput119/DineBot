# Changelog

All changes to DineBot are recorded here, newest first.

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
