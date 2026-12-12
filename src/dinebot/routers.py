"""Conditional-edge routing functions. Each reads the state and returns the next node name."""

from .state import Awaiting, OrderState, Status

ASK_ORDER = "ask_order"
TAKE_ORDER = "take_order"
ORDER_CONFIRM = "order_confirm"
ASK_DECISION = "ask_decision"
USER_DECISION = "user_decision"
COOK = "cook"
SERVE = "serve"
COMPLETE = "complete"
APOLOGIZE = "apologize"
ASK_REORDER = "ask_reorder"
REORDER = "reorder"
END_CHAT = "__end__"


class Router:
    @staticmethod
    def entry(state: OrderState) -> str:
        """Each run handles one user turn: start at the node that reads the pending answer."""
        return {
            Awaiting.NOTHING: ASK_ORDER,
            Awaiting.ORDER: TAKE_ORDER,
            Awaiting.DECISION: USER_DECISION,
            Awaiting.REORDER: REORDER,
            Awaiting.DONE: END_CHAT,
        }[Awaiting(state["awaiting"])]

    @staticmethod
    def after_take_order(state: OrderState) -> str:
        if state["status"] == Status.INVALID:
            return ASK_ORDER if state["order_retries"] > 0 else APOLOGIZE
        return ORDER_CONFIRM

    @staticmethod
    def after_order_confirm(state: OrderState) -> str:
        status = state["status"]
        if status == Status.CONFIRMED:
            return COOK
        if status == Status.PARTIAL:
            return ASK_DECISION  # can still accept partial even with 0 attempts left
        return ASK_DECISION if state["order_retries"] > 0 else APOLOGIZE

    @staticmethod
    def after_user_decision(state: OrderState) -> str:
        status = state["status"]
        if status == Status.CONFIRMED:
            return COOK
        if status == Status.PENDING:
            return ORDER_CONFIRM
        if status == Status.CANCELLED or state["order_retries"] <= 0:
            return APOLOGIZE
        return ASK_DECISION  # unclear reply, attempts remain

    @staticmethod
    def after_cook(state: OrderState) -> str:
        if state["status"] == Status.READY:
            return SERVE
        return COOK if state["cook_retries"] > 0 else APOLOGIZE

    @staticmethod
    def after_serve(state: OrderState) -> str:
        if state["status"] == Status.COMPLETE:
            return COMPLETE
        # Serve failed: re-cook (which consumes a cook retry) only if both budgets remain.
        if state["serve_retries"] > 0 and state["cook_retries"] > 0:
            return COOK
        return APOLOGIZE

    @staticmethod
    def after_order_finished(state: OrderState) -> str:
        """After complete / apologize. The node sets DONE when the chat must end: order attempts
        used up, or the chat's order limit reached. Then there is no "order anything else?"."""
        return END_CHAT if state["awaiting"] == Awaiting.DONE else ASK_REORDER

    @staticmethod
    def after_reorder(state: OrderState) -> str:
        if state["awaiting"] == Awaiting.DONE:
            return END_CHAT  # customer declined, or too many unclear replies
        if state["status"] != Status.PENDING:
            return ASK_REORDER  # unclear reply: ask again (previous order's status is kept)
        return ORDER_CONFIRM if state["order"]["dish_name"] else ASK_ORDER
