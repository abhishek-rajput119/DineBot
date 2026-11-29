"""Conditional-edge routing functions. Each reads the state and returns the next node name."""

from .state import OrderState, Status, order_attempts_exhausted

TAKE_ORDER = "take_order"
ORDER_CONFIRM = "order_confirm"
USER_DECISION = "user_decision"
COOK = "cook"
SERVE = "serve"
COMPLETE = "complete"
APOLOGIZE = "apologize"
REORDER = "reorder"
END_CHAT = "__end__"


class Router:
    @staticmethod
    def after_take_order(state: OrderState) -> str:
        if state["status"] == Status.INVALID:
            return TAKE_ORDER if state["order_retries"] > 0 else APOLOGIZE
        return ORDER_CONFIRM

    @staticmethod
    def after_order_confirm(state: OrderState) -> str:
        status = state["status"]
        if status == Status.CONFIRMED:
            return COOK
        if status == Status.PARTIAL:
            return USER_DECISION  # can still accept partial even with 0 attempts left
        return USER_DECISION if state["order_retries"] > 0 else APOLOGIZE

    @staticmethod
    def after_user_decision(state: OrderState) -> str:
        status = state["status"]
        if status == Status.CONFIRMED:
            return COOK
        if status == Status.PENDING:
            return ORDER_CONFIRM
        if status == Status.CANCELLED or state["order_retries"] <= 0:
            return APOLOGIZE
        return USER_DECISION  # unclear reply, attempts remain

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
    def after_apologize(state: OrderState) -> str:
        # Order attempts used up -> the chat ends; no "order anything else?" prompt.
        return END_CHAT if order_attempts_exhausted(state) else REORDER

    @staticmethod
    def after_reorder(state: OrderState) -> str:
        if state["status"] != Status.PENDING:
            return END_CHAT  # customer declined; previous order's status is kept
        return ORDER_CONFIRM if state["order"]["dish_name"] else TAKE_ORDER
