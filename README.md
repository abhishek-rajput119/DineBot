# DineBot – Restaurant Order Management Agent (LangGraph + Groq)

A food-ordering chat agent, available as a web app (Flask, deployable to Vercel) and as a console app.

Single-dish order flow: `take_order → order_confirm → (user_decision) → cook ⇄ serve → complete | apologize → reorder → (next order | END)`. If all order attempts are used up, `apologize` goes straight to END with no reorder prompt. Stock is deducted when an order is served; each new order gets fresh retry counters.

The graph is **turn-based**: each run handles one user reply. An `ask_*` node shows a question, sets `awaiting` and ends the run; the next run starts at the node that reads that answer (`Router.entry`). This lets the same graph run in the console and behind a stateless web server.

See [CHANGELOG.md](CHANGELOG.md) for the history of changes.

## Run locally
```bash
uv sync
# .env needs GROQ_API_KEY (and optionally DINEBOT_SECRET_KEY)
uv run flask --app backend.app run --debug   # web app on http://127.0.0.1:5000
uv run dinebot                               # console app
uv run pytest -v                             # tests (scenario tests use the real LLM; web tests are offline)
```

## Deploy to Vercel
1. Import the repo in Vercel (framework preset: **Other**). `vercel.json` sends every route to `api/index.py`, and Vercel installs `requirements.txt`.
2. In **Project → Settings → Environment Variables** set:
   - `GROQ_API_KEY`: your Groq key (it stays on the server and never reaches the browser).
   - `DINEBOT_SECRET_KEY`: a long random string, e.g. the output of `python -c "import secrets; print(secrets.token_hex(32))"`. It is required: it signs the chat state, and every server instance must use the same key.
3. Deploy, then open the URL.

Check these on the first deploy:
- **Streaming:** replies should type out word by word. If a reply appears all at once, the response is being buffered; check the function logs and Vercel's current Python streaming support.
- **Time limit:** `maxDuration` is 60 s per turn (one turn makes at most a few LLM calls). Raise it in `vercel.json` if your plan allows and you see timeouts.
- If you change dependencies in `pyproject.toml`, update `requirements.txt` too.

## How the web app keeps state (no database)
After every turn the server signs the chat state (counters, current order, this chat's menu stock) and sends it to the browser as a token. The browser sends it back with the next message. A changed token fails the signature check and is rejected. The browser keeps the transcript and token in `sessionStorage`, so a page refresh keeps the chat and closing the tab ends it. Each chat has its own menu stock.

Limits on the public link: 3 orders per chat (`Settings.max_orders_per_chat`; the chat then ends), messages up to 300 characters, and 40 turns per chat (`backend/app.py`).

## API
`POST /api/chat` returns a Server-Sent Events stream.
- Body `{}` starts a new chat; `{"token": ..., "message": ...}` sends the next reply.
- Events: `message` (complete text), `message_start` / `token` / `message_end` (LLM text, streamed), `state` (`token` + `view`: status, retries, order, menu, history), `error`, `done`.
- Errors before streaming: 400 (bad token or message), 409 (chat ended), 429 (turn limit).

## Layout
| Path | Purpose |
|---|---|
| `src/dinebot/` | Core agent (shared by web and console) |
| `src/dinebot/config.py` | `Settings`: model, retry counts, failure probabilities, reorder attempts |
| `src/dinebot/menu.py` | `Menu`: stock lookup |
| `src/dinebot/state.py` | `OrderState`, `OrderDetails`, `Status`, `FinalResult`, `Awaiting` |
| `src/dinebot/llm.py` | `OrderLLM`: order extraction, decision parsing, streamed user messages |
| `src/dinebot/nodes.py` | One class per graph node; nodes send messages through LangGraph's stream writer |
| `src/dinebot/routers.py` | Conditional-edge logic (`Router`) |
| `src/dinebot/graph.py` | `RestaurantOrderAgent`: builds the graph, `turn()` runs one user turn, `run()` runs a whole chat |
| `src/dinebot/console.py` / `simulator.py` | Console and scripted I/O, cook/serve outcomes (`ScriptedIO`, `ScriptedSimulator` for tests) |
| `backend/app.py` | Flask app: page, `/api/chat`, `/api/health` |
| `backend/sessions.py` | Signs and checks the chat-state token |
| `backend/streaming.py` | Turns graph events into SSE |
| `frontend/` | `templates/index.html`, `static/css/app.css` (dark theme), `static/js/chat.js` |
| `api/index.py`, `vercel.json`, `requirements.txt` | Vercel deployment |
