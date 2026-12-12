"""Graph nodes. Each node is a callable class that returns a partial state update.

The chat is turn-based so it can run behind a web server: an *ask* node shows a question,
sets `awaiting` and ends the graph run; the next run starts at the matching *reply* node,
which reads `state["user_input"]`.

Nodes never print. They send events through LangGraph's stream writer, which the console
or the web backend turns into output:
  {"type": "message", "node", "text"}        a complete message
  {"type": "message_start", "node"}          start of an LLM-written (streamed) message
  {"type": "token", "text"}                  next piece of that message
  {"type": "message_end", "node", "text"}    end of it, with the full text
"""

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.config import get_stream_writer

from .llm import OrderLLM
from .menu import Menu
from .simulator import OutcomeSimulator
from .state import Awaiting, FinalResult, OrderDetails, OrderState, Status, order_attempts_exhausted

GOODBYE = "Thank you for visiting! Goodbye. 👋"
ORDER_LIMIT = "You've reached the limit of {max} orders for this chat."


def orders_left(state: OrderState, max_orders: int) -> int:
    """Orders the customer can still place in this chat (finished orders count, whatever the result)."""
    return max(max_orders - len(state["order_history"]), 0)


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

    def __init__(self, llm: OrderLLM) -> None:
        self.llm = llm

    def say(self, text: str) -> AIMessage:
        get_stream_writer()({"type": "message", "node": self.name, "text": text})
        return AIMessage(content=text, name=self.name)

    def say_llm(self, instruction: str, context: str) -> AIMessage:
        """LLM-written message, streamed token by token."""
        write = get_stream_writer()
        write({"type": "message_start", "node": self.name})
        parts = []
        for piece in self.llm.compose_stream(instruction, context):
            parts.append(piece)
            write({"type": "token", "text": piece})
        text = "".join(parts).strip()
        write({"type": "message_end", "node": self.name, "text": text})
        return AIMessage(content=text, name=self.name)

    @staticmethod
    def heard(state: OrderState) -> HumanMessage:
        return HumanMessage(content=state["user_input"])


# ---- ordering ---------------------------------------------------------------

class AskOrderNode(BaseNode):
    name = "ask_order"

    def __call__(self, state: OrderState) -> dict:
        prompt = ("What would you like to order? (one dish and a quantity)"
                  if state["status"] == Status.PENDING
                  else "Please tell me the dish and quantity you'd like to order.")
        return {"messages": [self.say(prompt)], "awaiting": Awaiting.ORDER}


class TakeOrderNode(BaseNode):
    """Reads the user's order and lets the LLM extract dish + quantity."""

    name = "take_order"

    def __call__(self, state: OrderState) -> dict:
        reply = state["user_input"]
        messages = [self.heard(state)]
        parsed = self.llm.extract_order(reply)

        if not parsed.is_food_order or not parsed.dish_name or parsed.quantity <= 0:
            if not parsed.is_food_order:
                messages.append(self.say_llm(
                    "The user's message is unrelated to food ordering. Tell them you are a food-ordering "
                    "AI agent, not a general-purpose assistant, and invite them to place an order.",
                    f"user_message={reply!r}, order_attempts_left={state['order_retries'] - 1}",
                ))
            else:
                messages.append(self.say(
                    "I couldn't understand a valid dish and quantity (quantity must be at least 1)."))
            return {"messages": messages, "status": Status.INVALID,
                    "order_retries": state["order_retries"] - 1}

        order = OrderDetails(dish_name=parsed.dish_name, required_quantity=parsed.quantity,
                             available_quantity="0")
        return {"messages": messages, "order": order, "status": Status.PENDING}


class OrderConfirmNode(BaseNode):
    """Checks this chat's menu stock and decides CONFIRMED / PARTIAL / NOT_AVAILABLE."""

    name = "order_confirm"

    def __call__(self, state: OrderState) -> dict:
        menu = Menu(state["menu_stock"])
        order = dict(state["order"])
        canonical = menu.canonical_name(order["dish_name"])
        if canonical:
            order["dish_name"] = canonical
        available = menu.available_quantity(order["dish_name"])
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


# ---- partial / not available ------------------------------------------------

def decision_choices(state: OrderState) -> list[str]:
    choices = []
    if state["status"] == Status.PARTIAL:
        choices.append(f"accept the available {state['order']['available_quantity']}")
    if state["order_retries"] > 0:
        choices.append("place a different order")
    choices.append("cancel")
    return choices


class AskDecisionNode(BaseNode):
    """Partial / unavailable order: ask the user to accept partial, re-order or cancel."""

    name = "ask_decision"

    def __call__(self, state: OrderState) -> dict:
        choices = ", or ".join(decision_choices(state))
        if state["decision_reask"]:
            # The status was already explained and the last reply was unrelated/unclear (which
            # cost one attempt): state the count and repeat the options, no re-explanation.
            # The count is fixed text, never LLM-written, so it is always right.
            message = self.say(f"That used one order attempt ({state['order_retries']} left). "
                               f"Please choose: {choices}.")
        else:
            message = self.say_llm(
                "Explain the order status to the customer (partial or not available, using the quantities) "
                f"and ask them to choose: {choices}. "
                f"Mention they have {state['order_retries']} order attempt(s) left.",
                describe_state(state),
            )
        return {"messages": [message], "awaiting": Awaiting.DECISION, "decision_reask": False}


class UserDecisionNode(BaseNode):
    """Reads the reply to the accept / re-order / cancel question."""

    name = "user_decision"

    def __call__(self, state: OrderState) -> dict:
        reply = state["user_input"]
        messages = [self.heard(state)]
        partial_allowed = state["status"] == Status.PARTIAL
        new_order_allowed = state["order_retries"] > 0
        decision = self.llm.interpret_decision(reply, describe_state(state), partial_allowed)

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

        # Unrelated / unclear reply (or a new order with no attempts left): costs one attempt,
        # status unchanged. ask_decision then states the attempts left (or apologize ends the order).
        if decision.action == "unrelated":
            messages.append(self.say_llm(
                "The user's reply is unrelated to food ordering. Tell them you are a food-ordering AI "
                "agent, not a general-purpose assistant, so you cannot help with that. "
                "Do not mention attempts or retries.",
                f"user_message={reply!r}",
            ))
        else:
            messages.append(self.say("Sorry, I couldn't act on that reply."))
        return {"messages": messages, "order_retries": max(state["order_retries"] - 1, 0),
                "decision_reask": True}


# ---- kitchen ----------------------------------------------------------------

class CookNode(BaseNode):
    name = "cook"

    def __init__(self, llm: OrderLLM, simulator: OutcomeSimulator) -> None:
        super().__init__(llm)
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

    def __init__(self, llm: OrderLLM, simulator: OutcomeSimulator) -> None:
        super().__init__(llm)
        self.simulator = simulator

    def __call__(self, state: OrderState) -> dict:
        if self.simulator.succeeds():
            return {"messages": [self.say("🍽️  Served!")], "status": Status.COMPLETE}

        serve_left = state["serve_retries"] - 1
        text = f"🍽️  Serving failed. Serve retries left: {serve_left}."
        if serve_left > 0 and state["cook_retries"] == 0:
            text += " No cook retries left to re-cook."
        return {"messages": [self.say(text)], "status": Status.SERVE_FAILED, "serve_retries": serve_left}


# ---- end of an order ----------------------------------------------------------

def history_entry(state: OrderState, result: FinalResult) -> dict:
    order = state["order"]
    return {"dish_name": order["dish_name"], "quantity": order["required_quantity"],
            "status": str(state["status"]), "final_result": str(result)}


class CompleteNode(BaseNode):
    name = "complete"

    def __init__(self, llm: OrderLLM, max_orders: int) -> None:
        super().__init__(llm)
        self.max_orders = max_orders

    def __call__(self, state: OrderState) -> dict:
        order = state["order"]
        menu = Menu(state["menu_stock"])
        menu.deduct(order["dish_name"], order["required_quantity"])
        messages = [self.say_llm("Tell the customer their order is complete and enjoy the meal.",
                                 describe_state(state))]
        update = {"final_result": FinalResult.COMPLETED, "menu_stock": menu.stock(),
                  "order_history": [history_entry(state, FinalResult.COMPLETED)]}
        if orders_left(state, self.max_orders) <= 1:  # this was the last order allowed in the chat
            messages += [self.say(ORDER_LIMIT.format(max=self.max_orders)), self.say(GOODBYE)]
            update["awaiting"] = Awaiting.DONE
        return {"messages": messages, **update}


class ApologizeNode(BaseNode):
    name = "apologize"

    def __init__(self, llm: OrderLLM, max_orders: int) -> None:
        super().__init__(llm)
        self.max_orders = max_orders

    def __call__(self, state: OrderState) -> dict:
        messages = [self.say_llm(
            "Apologize to the customer that their order could not be completed. Give the reason based on "
            "the status and retry counters (e.g. order attempts used up, order cancelled, cooking failed "
            "after all retries, serving failed after all retries, or serving failed and no cook retries "
            "were left to re-cook).",
            describe_state(state),
        )]
        update = {"final_result": FinalResult.NOT_COMPLETED,
                  "order_history": [history_entry(state, FinalResult.NOT_COMPLETED)]}
        if order_attempts_exhausted(state):  # graph ends here, so close the chat
            messages.append(self.say(GOODBYE))
            update["awaiting"] = Awaiting.DONE
        elif orders_left(state, self.max_orders) <= 1:  # this was the last order allowed in the chat
            messages += [self.say(ORDER_LIMIT.format(max=self.max_orders)), self.say(GOODBYE)]
            update["awaiting"] = Awaiting.DONE
        return {"messages": messages, **update}


# ---- another order? -----------------------------------------------------------

class AskReorderNode(BaseNode):
    """Offers another order. After an unclear reply it asks again, showing the attempts left."""

    name = "ask_reorder"

    PROMPT = "Would you like to order anything else? ({left} of {max} orders left in this chat)"
    CLARIFY = ("Sorry, I didn't catch that. Tell me a dish and quantity to order "
               "(e.g. '2 Samosa'), or say 'no' to finish. Attempts left: {left}.")

    def __init__(self, llm: OrderLLM, max_attempts: int, max_orders: int) -> None:
        super().__init__(llm)
        self.max_attempts = max_attempts
        self.max_orders = max_orders

    def __call__(self, state: OrderState) -> dict:
        left = state["reorder_attempts_left"]
        if left < self.max_attempts:
            prompt = self.CLARIFY.format(left=left)
        else:
            prompt = self.PROMPT.format(left=orders_left(state, self.max_orders), max=self.max_orders)
        return {"messages": [self.say(prompt)], "awaiting": Awaiting.REORDER}


class ReorderNode(BaseNode):
    """Reads the reply to "order anything else?" and starts the next order (fresh retry counters)."""

    name = "reorder"

    GIVE_UP = "Sorry, I still couldn't understand your reply, so I'll end the chat here."

    def __init__(self, llm: OrderLLM, fresh_fields) -> None:
        super().__init__(llm)
        self.fresh_fields = fresh_fields

    def __call__(self, state: OrderState) -> dict:
        messages = [self.heard(state)]
        decision = self.llm.interpret_reorder(state["user_input"])

        if decision.action == "unclear":
            # Each unclear reply costs one attempt; when they run out the chat ends.
            left = state["reorder_attempts_left"] - 1
            if left <= 0:
                messages += [self.say(self.GIVE_UP), self.say(GOODBYE)]
                return {"messages": messages, "reorder_attempts_left": 0, "awaiting": Awaiting.DONE}
            return {"messages": messages, "reorder_attempts_left": left}

        if decision.action == "new_order" and decision.dish_name and decision.quantity > 0:
            update = self.fresh_fields()
            update["order"] = OrderDetails(dish_name=decision.dish_name,
                                           required_quantity=decision.quantity, available_quantity="0")
            return {"messages": messages, **update}
        if decision.action == "yes":
            return {"messages": messages, **self.fresh_fields()}

        messages.append(self.say(GOODBYE))
        return {"messages": messages, "awaiting": Awaiting.DONE}
