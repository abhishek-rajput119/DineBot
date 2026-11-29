# DineBot – Restaurant Order Management Agent (LangGraph + Groq)

Single-dish order flow: `take_order → order_confirm → (user_decision) → cook ⇄ serve → complete | apologize → reorder → (next order | END)`. If all order attempts are used up, `apologize` goes straight to END with no reorder prompt. Stock is deducted when an order is served; each new order gets fresh retry counters.

See [CHANGELOG.md](CHANGELOG.md) for the history of changes.

## Run
```bash
uv sync
uv run dinebot                   # requires GROQ_API_KEY in .env
uv run pytest -v                 # scenario tests (TC1–TC6 + regressions; uses the real LLM)
```

## Layout (`src/dinebot/`)
| File | Purpose |
|---|---|
| `config.py` | `Settings` – model, retry counts, failure probabilities |
| `menu.py` | `Menu` – stock lookup |
| `state.py` | `OrderState`, `OrderDetails`, `Status`, `FinalResult` |
| `llm.py` | `OrderLLM` – order extraction, decision parsing, user messages |
| `nodes.py` | One class per graph node |
| `routers.py` | Conditional-edge logic (`Router`) |
| `graph.py` | `RestaurantOrderAgent` – builds & runs the graph |
| `console.py` / `simulator.py` | Injectable I/O and cook/serve outcomes (`ScriptedIO`, `ScriptedSimulator` for tests) |
