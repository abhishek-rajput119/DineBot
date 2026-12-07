"""LangGraph state definition."""

import operator
from enum import StrEnum
from typing import Annotated, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

from .menu import DEFAULT_MENU


class Status(StrEnum):
    PENDING = "PENDING"              # nothing processed yet
    INVALID = "INVALID"              # input was not a food order / unusable
    CONFIRMED = "CONFIRMED"          # dish fully available (or partial accepted)
    PARTIAL = "PARTIAL"              # dish on menu, but not enough quantity
    NOT_AVAILABLE = "NOT_AVAILABLE"  # dish not on menu or 0 in stock
    CANCELLED = "CANCELLED"          # user chose to stop ordering
    COOK_FAILED = "COOK_FAILED"
    READY = "READY"                  # cooked successfully
    SERVE_FAILED = "SERVE_FAILED"
    COMPLETE = "COMPLETE"            # served successfully


class FinalResult(StrEnum):
    COMPLETED = "COMPLETED"
    NOT_COMPLETED = "NOT_COMPLETED"


class Awaiting(StrEnum):
    """Which question the chat is waiting on. Each graph run handles one user turn:
    it starts at the node that reads the answer and stops at the next question."""

    NOTHING = ""            # new chat: nothing asked yet
    ORDER = "order"         # "What would you like to order?"
    DECISION = "decision"   # partial / not available: accept, re-order or cancel?
    REORDER = "reorder"     # "Would you like to order anything else?"
    DONE = "done"           # chat has ended


class OrderDetails(TypedDict):
    dish_name: str
    required_quantity: int
    available_quantity: str  # written by order_confirm from the menu ("0" if not on menu)


class OrderState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    order: OrderDetails
    status: Status
    order_retries: int
    cook_retries: int
    serve_retries: int
    final_result: FinalResult | None  # result of the current/latest order
    order_history: Annotated[list[dict], operator.add]  # one entry per finished order in this chat
    # --- turn-based chat fields ---
    awaiting: Awaiting
    user_input: str                 # the user's reply for this turn
    decision_reask: bool            # last decision reply was unrelated/unclear -> short re-ask
    reorder_attempts_left: int      # unclear replies left at "order anything else?"
    menu_stock: dict[str, int]      # stock for this chat only


ORDER_STAGE_STATUSES = (Status.INVALID, Status.PARTIAL, Status.NOT_AVAILABLE)


def order_attempts_exhausted(state: "OrderState") -> bool:
    """True when the order failed at the ordering stage because all order attempts were used up."""
    return state["order_retries"] <= 0 and state["status"] in ORDER_STAGE_STATUSES


def fresh_order_fields(order_retries: int, cook_retries: int, serve_retries: int,
                       reorder_attempts: int) -> dict:
    """Per-order fields, reset at the start of every new order in the same chat."""
    return {
        "order": OrderDetails(dish_name="", required_quantity=0, available_quantity="0"),
        "status": Status.PENDING,
        "order_retries": order_retries,
        "cook_retries": cook_retries,
        "serve_retries": serve_retries,
        "final_result": None,
        "decision_reask": False,
        "reorder_attempts_left": reorder_attempts,
    }


def initial_state(order_retries: int, cook_retries: int, serve_retries: int,
                  reorder_attempts: int) -> OrderState:
    return OrderState(messages=[], order_history=[], awaiting=Awaiting.NOTHING, user_input="",
                      menu_stock=dict(DEFAULT_MENU),
                      **fresh_order_fields(order_retries, cook_retries, serve_retries, reorder_attempts))
