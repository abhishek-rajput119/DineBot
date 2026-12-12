"""Chat state kept by the browser (no database).

After every turn the server signs the chat state and sends it to the browser as a token.
The browser sends the token back with the next message. The signature (HMAC with the
secret key) means a token that was changed in the browser is rejected.

The message history is not stored in the token: the browser keeps the transcript itself
and the graph only needs the counters, order and stock.
"""

from dataclasses import dataclass

from itsdangerous import BadSignature, URLSafeSerializer

from dinebot.menu import DEFAULT_MENU
from dinebot.state import Awaiting, FinalResult, OrderState, Status

TOKEN_VERSION = 1
_NOT_STORED = ("messages", "user_input")


class InvalidToken(Exception):
    pass


@dataclass
class Session:
    state: OrderState
    turns: int  # user turns used in this chat (limits LLM usage per chat)


class StateCodec:
    def __init__(self, secret_key: str) -> None:
        self._serializer = URLSafeSerializer(secret_key, salt="dinebot-chat-state")

    def dump(self, session: Session) -> str:
        state = {k: v for k, v in session.state.items() if k not in _NOT_STORED}
        return self._serializer.dumps({"v": TOKEN_VERSION, "turns": session.turns, "state": state})

    def load(self, token: str) -> Session:
        try:
            payload = self._serializer.loads(token)
        except BadSignature as exc:
            raise InvalidToken("chat token is invalid or was modified") from exc
        if not isinstance(payload, dict) or payload.get("v") != TOKEN_VERSION:
            raise InvalidToken("chat token is from an older version")
        state = payload["state"]
        state["messages"] = []
        state["user_input"] = ""
        state["status"] = Status(state["status"])
        state["awaiting"] = Awaiting(state["awaiting"])
        if state.get("final_result"):
            state["final_result"] = FinalResult(state["final_result"])
        # A token made before a menu change still carries the old dishes. Match it to the
        # current menu: keep this chat's stock for dishes still on it, drop removed dishes,
        # add new ones at full stock.
        stock = state.get("menu_stock") or {}
        state["menu_stock"] = {dish: stock.get(dish, qty) for dish, qty in DEFAULT_MENU.items()}
        return Session(state=state, turns=int(payload["turns"]))


def public_view(state: OrderState, max_orders: int) -> dict:
    """What the frontend shows next to the chat (menu, current order, counters)."""
    return {
        "awaiting": str(state["awaiting"]),
        "status": str(state["status"]),
        "order": dict(state["order"]),
        "retries": {"order": state["order_retries"], "cook": state["cook_retries"],
                    "serve": state["serve_retries"]},
        "menu": state["menu_stock"],
        "history": state["order_history"],
        "orders": {"used": len(state["order_history"]), "max": max_orders},
    }
