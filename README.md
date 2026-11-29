# Restaurant Order Management Agent (LangGraph + Groq)

Single-dish order flow: `take_order → order_confirm → (user_decision) → cook ⇄ serve → complete | apologize → reorder → (next order | END)`. Stock is deducted when an order is served; each new order gets fresh retry counters.

## Run
```bash
uv sync
uv run restaurantmanagement      # requires GROQ_API_KEY in .env
```

## Layout (`src/restaurantmanagement/`)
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
