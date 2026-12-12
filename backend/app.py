"""Flask app: serves the frontend and runs chat turns.

Routes
  GET  /             the chat page
  POST /api/chat     one chat turn, streamed as Server-Sent Events
                     body: {}                          -> start a new chat
                           {"token": ..., "message": ...} -> next user turn
  GET  /api/health   health check

Run locally:  uv run flask --app backend.app run --debug
"""

import logging
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, Response, jsonify, render_template, request, stream_with_context

from dinebot.config import Settings
from dinebot.graph import RestaurantOrderAgent
from dinebot.menu import DEFAULT_MENU
from dinebot.state import Awaiting

from .sessions import InvalidToken, Session, StateCodec
from .streaming import stream_turn

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
MAX_MESSAGE_CHARS = 300   # keeps prompts small on a public link
MAX_TURNS_PER_CHAT = 40   # caps LLM calls one chat can make

log = logging.getLogger(__name__)


def _secret_key() -> str:
    key = os.getenv("DINEBOT_SECRET_KEY")
    if key:
        return key
    if os.getenv("VERCEL"):
        # Every serverless instance would pick a different random key and reject other
        # instances' tokens, so a fixed key is required in production.
        raise RuntimeError("DINEBOT_SECRET_KEY must be set in the Vercel environment variables.")
    log.warning("DINEBOT_SECRET_KEY is not set; using a random key (chats reset on restart).")
    return secrets.token_hex(32)


def _error(message: str, status: int):
    return jsonify({"error": message}), status


def create_app(agent: RestaurantOrderAgent | None = None, secret_key: str | None = None) -> Flask:
    load_dotenv()
    app = Flask(__name__, template_folder=str(FRONTEND / "templates"),
                static_folder=str(FRONTEND / "static"), static_url_path="/static")
    agent = agent or RestaurantOrderAgent(Settings.from_env())
    codec = StateCodec(secret_key or _secret_key())

    @app.get("/")
    def index():
        return render_template("index.html", menu=DEFAULT_MENU,
                               max_chars=MAX_MESSAGE_CHARS)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.post("/api/chat")
    def chat():
        data = request.get_json(silent=True) or {}
        token = data.get("token")
        message = str(data.get("message") or "").strip()

        if not token:  # new chat: the bot greets and asks for the first order
            session, message = Session(state=agent.new_state(), turns=0), None
        else:
            try:
                session = codec.load(token)
            except InvalidToken as exc:
                return _error(f"{exc}. Please start a new chat.", 400)
            if session.state["awaiting"] == Awaiting.DONE:
                return _error("This chat has ended. Please start a new chat.", 409)
            if not message:
                return _error("Please type a message.", 400)
            if len(message) > MAX_MESSAGE_CHARS:
                return _error(f"Please keep messages under {MAX_MESSAGE_CHARS} characters.", 400)
            if session.turns >= MAX_TURNS_PER_CHAT:
                return _error("This chat reached its message limit. Please start a new chat.", 429)

        events = agent.turn(session.state, message)
        turns = session.turns + (1 if message else 0)
        body = stream_with_context(stream_turn(events, codec, turns, agent.settings.max_orders_per_chat))
        return Response(body, mimetype="text/event-stream",
                        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    return app
