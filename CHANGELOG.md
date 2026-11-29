# Changelog

All changes to DineBot are recorded here, newest first.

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
