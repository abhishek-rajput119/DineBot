"""Graph nodes. Each node is a callable class that returns a partial state update."""

from collections.abc import Callable

from langchain_core.messages import AIMessage, HumanMessage

from .console import UserIO
from .llm import OrderLLM
from .menu import Menu
from .simulator import OutcomeSimulator
from .state import FinalResult, OrderDetails, OrderState, Status, order_attempts_exhausted


def describe_state(state: OrderState) -> str:
    """Compact, LLM-readable summary of the current state."""
    order = state["order"]
    return (
        f"dish={order['dish_name']!r}, required_quantity={order['required_quantity']}, "
        f"available_quantity={order['available_quantity']}, status={state['status']}, "
        f"order_retries_left={state['order_retries']}, cook_retries_left={state['cook_retries']}, "
        f"serve_retries_left={state['serve_retries']}"
    )


class BaseNode:
    name: str = "base"

    def __init__(self, llm: OrderLLM, io: UserIO, menu: Menu) -> None:
        self.llm = llm
        self.io = io
        self.menu = menu

    def say(self, text: str) -> AIMessage:
        self.io.say(text)
        return AIMessage(content=text, name=self.name)

    def ask(self, prompt: str) -> tuple[list, str]:
        reply = self.io.ask(prompt)
        return [AIMessage(content=prompt, name=self.name), HumanMessage(content=reply)], reply


class TakeOrderNode(BaseNode):
    """Reads the user's order and lets the LLM extract dish + quantity."""

    name = "take_order"

    def __call__(self, state: OrderState) -> dict:
        prompt = ("What would you like to order? (one dish and a quantity)"
                  if state["status"] == Status.PENDING
                  else "Please tell me the dish and quantity you'd like to order.")
        messages, reply = self.ask(prompt)
        parsed = self.llm.extract_order(reply)

        if not parsed.is_food_order or not parsed.dish_name or parsed.quantity <= 0:
            if not parsed.is_food_order:
                text = self.llm.compose(
                    "The user's message is unrelated to food ordering. Tell them you are a food-ordering "
                    "AI agent, not a general-purpose assistant, and invite them to place an order.",
                    f"user_message={reply!r}, order_attempts_left={state['order_retries'] - 1}",
                )
            else:
                text = "I couldn't understand a valid dish and quantity (quantity must be at least 1)."
            messages.append(self.say(text))
            return {"messages": messages, "status": Status.INVALID,
                    "order_retries": state["order_retries"] - 1}

        order = OrderDetails(dish_name=parsed.dish_name, required_quantity=parsed.quantity,
                             available_quantity="0")
        return {"messages": messages, "order": order, "status": Status.PENDING}


class OrderConfirmNode(BaseNode):
    """Checks the menu and decides CONFIRMED / PARTIAL / NOT_AVAILABLE."""

    name = "order_confirm"

    def __call__(self, state: OrderState) -> dict:
        order = dict(state["order"])
        canonical = self.menu.canonical_name(order["dish_name"])
        if canonical:
            order["dish_name"] = canonical
        available = self.menu.available_quantity(order["dish_name"])
        order["available_quantity"] = str(available)

        if available == 0:
            status = Status.NOT_AVAILABLE
        elif available < order["required_quantity"]:
            status = Status.PARTIAL
        else:
            status = Status.CONFIRMED

        update = {"order": order, "status": status}
        if status != Status.CONFIRMED:
            update["order_retries"] = state["order_retries"] - 1
        else:
            update["messages"] = [self.say(
                f"Order confirmed: {order['required_quantity']} x {order['dish_name']}.")]
        return update


class UserDecisionNode(BaseNode):
    """Partial / unavailable order: ask the user to accept partial, re-order or cancel."""

    name = "user_decision"

    def __call__(self, state: OrderState) -> dict:
        partial_allowed = state["status"] == Status.PARTIAL
        new_order_allowed = state["order_retries"] > 0
        context = describe_state(state)

        choices = []
        if partial_allowed:
            choices.append(f"accept the available {state['order']['available_quantity']}")
        if new_order_allowed:
            choices.append("place a different order")
        choices.append("cancel")
        prompt = self.llm.compose(
            "Explain the order status to the customer (partial or not available, using the quantities) "
            f"and ask them to choose: {', or '.join(choices)}. "
            f"Mention they have {state['order_retries']} order attempt(s) left.",
            context,
        )
        messages, reply = self.ask(prompt)
        decision = self.llm.interpret_decision(reply, context, partial_allowed)

        if decision.action == "accept_partial":
            order = dict(state["order"])
            order["required_quantity"] = int(order["available_quantity"])
            messages.append(self.say(
                f"Order confirmed: {order['required_quantity']} x {order['dish_name']}."))
            return {"messages": messages, "order": order, "status": Status.CONFIRMED}

        if decision.action == "cancel":
            return {"messages": messages, "status": Status.CANCELLED}

        if decision.action == "new_order" and new_order_allowed and decision.dish_name \
                and decision.quantity > 0:
            order = OrderDetails(dish_name=decision.dish_name, required_quantity=decision.quantity,
                                 available_quantity="0")
            return {"messages": messages, "order": order, "status": Status.PENDING}

        # Unclear reply (or a new order with no attempts left): costs one attempt, status unchanged.
        messages.append(self.say("Sorry, I couldn't act on that reply."))
        return {"messages": messages, "order_retries": max(state["order_retries"] - 1, 0)}


class CookNode(BaseNode):
    name = "cook"

    def __init__(self, llm: OrderLLM, io: UserIO, menu: Menu, simulator: OutcomeSimulator) -> None:
        super().__init__(llm, io, menu)
        self.simulator = simulator

    def __call__(self, state: OrderState) -> dict:
        order = state["order"]
        messages = []
        cook_retries = state["cook_retries"]
        # Entering after a cook or serve failure means this attempt is a retry: it uses one cook retry.
        if state["status"] in (Status.COOK_FAILED, Status.SERVE_FAILED):
            cook_retries -= 1
            messages.append(self.say(f"👨‍🍳 Retrying cook (cook retries left: {cook_retries})."))

        if self.simulator.succeeds():
            messages.append(self.say(
                f"👨‍🍳 Cooked {order['required_quantity']} x {order['dish_name']}. Status: READY."))
            return {"messages": messages, "status": Status.READY, "cook_retries": cook_retries}
        messages.append(self.say(f"👨‍🍳 Cooking failed. Cook retries left: {cook_retries}."))
        return {"messages": messages, "status": Status.COOK_FAILED, "cook_retries": cook_retries}


class ServeNode(BaseNode):
    name = "serve"

    def __init__(self, llm: OrderLLM, io: UserIO, menu: Menu, simulator: OutcomeSimulator) -> None:
        super().__init__(llm, io, menu)
        self.simulator = simulator

    def __call__(self, state: OrderState) -> dict:
        if self.simulator.succeeds():
            return {"messages": [self.say("🍽️  Served!")], "status": Status.COMPLETE}

        serve_left = state["serve_retries"] - 1
        text = f"🍽️  Serving failed. Serve retries left: {serve_left}."
        if serve_left > 0 and state["cook_retries"] == 0:
            text += " No cook retries left to re-cook."
        return {"messages": [self.say(text)], "status": Status.SERVE_FAILED, "serve_retries": serve_left}


def history_entry(state: OrderState, result: FinalResult) -> dict:
    order = state["order"]
    return {"dish_name": order["dish_name"], "quantity": order["required_quantity"],
            "status": str(state["status"]), "final_result": str(result)}


class CompleteNode(BaseNode):
    name = "complete"

    def __call__(self, state: OrderState) -> dict:
        order = state["order"]
        self.menu.deduct(order["dish_name"], order["required_quantity"])
        text = self.llm.compose("Tell the customer their order is complete and enjoy the meal.",
                                describe_state(state))
        return {"messages": [self.say(text)], "final_result": FinalResult.COMPLETED,
                "order_history": [history_entry(state, FinalResult.COMPLETED)]}


class ApologizeNode(BaseNode):
    name = "apologize"

    def __call__(self, state: OrderState) -> dict:
        text = self.llm.compose(
            "Apologize to the customer that their order could not be completed. Give the reason based on "
            "the status and retry counters (e.g. order attempts used up, order cancelled, cooking failed "
            "after all retries, serving failed after all retries, or serving failed and no cook retries "
            "were left to re-cook).",
            describe_state(state),
        )
        messages = [self.say(text)]
        if order_attempts_exhausted(state):  # graph ends here, so close the chat
            messages.append(self.say("Thank you for visiting! Goodbye. 👋"))
        return {"messages": messages, "final_result": FinalResult.NOT_COMPLETED,
                "order_history": [history_entry(state, FinalResult.NOT_COMPLETED)]}


class ReorderNode(BaseNode):
    """After an order finishes, offer another order in the same chat (fresh retry counters)."""

    name = "reorder"

    def __init__(self, llm: OrderLLM, io: UserIO, menu: Menu, fresh_fields: Callable[[], dict]) -> None:
        super().__init__(llm, io, menu)
        self.fresh_fields = fresh_fields

    PROMPT = "Would you like to order anything else?"
    CLARIFY = ("Sorry, I didn't catch that. Tell me a dish and quantity to order "
               "(e.g. '2 Samosa'), or say 'no' to finish.")

    def __call__(self, state: OrderState) -> dict:
        messages, reply = self.ask(self.PROMPT)
        decision = self.llm.interpret_reorder(reply)
        # Only an explicit "no" ends the chat; unclear replies are asked again.
        while decision.action == "unclear":
            more, reply = self.ask(self.CLARIFY)
            messages += more
            decision = self.llm.interpret_reorder(reply)

        if decision.action == "new_order" and decision.dish_name and decision.quantity > 0:
            update = self.fresh_fields()
            update["order"] = OrderDetails(dish_name=decision.dish_name,
                                           required_quantity=decision.quantity, available_quantity="0")
            return {"messages": messages, **update}
        if decision.action == "yes":
            return {"messages": messages, **self.fresh_fields()}

        messages.append(self.say("Thank you for visiting! Goodbye. 👋"))
        return {"messages": messages}
