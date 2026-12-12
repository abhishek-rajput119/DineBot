"""Builds and runs the LangGraph workflow.

The graph is turn-based: `turn(state, user_input)` runs it once, from the node that reads the
user's reply to the next question, and yields the messages produced along the way. The same
graph powers the console (`run`) and the web backend, which stores the state between turns.
"""

from collections.abc import Iterator

from langgraph.graph import END, START, StateGraph

from . import routers as r
from .config import Settings
from .console import UserIO
from .llm import OrderLLM
from .menu import Menu
from .nodes import (ApologizeNode, AskDecisionNode, AskOrderNode, AskReorderNode, CompleteNode,
                    CookNode, OrderConfirmNode, ReorderNode, ServeNode, TakeOrderNode,
                    UserDecisionNode)
from .simulator import OutcomeSimulator
from .state import Awaiting, OrderState, fresh_order_fields, initial_state


class RestaurantOrderAgent:
    def __init__(
        self,
        settings: Settings,
        llm: OrderLLM | None = None,
        cook_simulator=None,
        serve_simulator=None,
    ) -> None:
        self.settings = settings
        self.menu = Menu()  # default menu, used for dish names and display
        self.llm = llm or OrderLLM(settings.groq_api_key, settings.groq_model, self.menu)
        self.cook_simulator = cook_simulator or OutcomeSimulator(settings.cook_fail_probability)
        self.serve_simulator = serve_simulator or OutcomeSimulator(settings.serve_fail_probability)
        self.graph = self._build()

    def _build(self):
        llm = self.llm
        g = StateGraph(OrderState)
        g.add_node(r.ASK_ORDER, AskOrderNode(llm))
        g.add_node(r.TAKE_ORDER, TakeOrderNode(llm))
        g.add_node(r.ORDER_CONFIRM, OrderConfirmNode(llm))
        g.add_node(r.ASK_DECISION, AskDecisionNode(llm))
        g.add_node(r.USER_DECISION, UserDecisionNode(llm))
        g.add_node(r.COOK, CookNode(llm, self.cook_simulator))
        g.add_node(r.SERVE, ServeNode(llm, self.serve_simulator))
        s = self.settings
        g.add_node(r.COMPLETE, CompleteNode(llm, s.max_orders_per_chat))
        g.add_node(r.APOLOGIZE, ApologizeNode(llm, s.max_orders_per_chat))
        g.add_node(r.ASK_REORDER, AskReorderNode(llm, s.reorder_attempts, s.max_orders_per_chat))
        g.add_node(r.REORDER, ReorderNode(llm, self._fresh_fields))

        g.add_conditional_edges(START, r.Router.entry,
                                [r.ASK_ORDER, r.TAKE_ORDER, r.USER_DECISION, r.REORDER, END])
        # Ask nodes show a question and end the run; the reply arrives in the next run.
        for ask in (r.ASK_ORDER, r.ASK_DECISION, r.ASK_REORDER):
            g.add_edge(ask, END)
        g.add_conditional_edges(r.TAKE_ORDER, r.Router.after_take_order,
                                [r.ASK_ORDER, r.ORDER_CONFIRM, r.APOLOGIZE])
        g.add_conditional_edges(r.ORDER_CONFIRM, r.Router.after_order_confirm,
                                [r.COOK, r.ASK_DECISION, r.APOLOGIZE])
        g.add_conditional_edges(r.USER_DECISION, r.Router.after_user_decision,
                                [r.COOK, r.ORDER_CONFIRM, r.ASK_DECISION, r.APOLOGIZE])
        g.add_conditional_edges(r.COOK, r.Router.after_cook, [r.SERVE, r.COOK, r.APOLOGIZE])
        g.add_conditional_edges(r.SERVE, r.Router.after_serve, [r.COMPLETE, r.COOK, r.APOLOGIZE])
        for finished in (r.COMPLETE, r.APOLOGIZE):
            g.add_conditional_edges(finished, r.Router.after_order_finished, [r.ASK_REORDER, END])
        g.add_conditional_edges(r.REORDER, r.Router.after_reorder,
                                [r.ASK_ORDER, r.ORDER_CONFIRM, r.ASK_REORDER, END])
        return g.compile()

    def _fresh_fields(self) -> dict:
        s = self.settings
        return fresh_order_fields(s.order_retries, s.cook_retries, s.serve_retries, s.reorder_attempts)

    def new_state(self) -> OrderState:
        s = self.settings
        return initial_state(s.order_retries, s.cook_retries, s.serve_retries, s.reorder_attempts)

    def turn(self, state: OrderState, user_input: str | None = None) -> Iterator[dict]:
        """Run one user turn. Yields message events as they happen (see nodes.py), then
        {"type": "state", "state": <new state>} last."""
        final = state
        stream = self.graph.stream({**state, "user_input": user_input or ""},
                                   {"recursion_limit": 100}, stream_mode=["custom", "values"])
        for mode, chunk in stream:
            if mode == "custom":
                yield chunk
            else:
                final = chunk
        yield {"type": "state", "state": final}

    def run(self, io: UserIO) -> OrderState:
        """Drive a whole chat in-process (console and tests)."""
        state, reply = self.new_state(), None
        while True:
            for event in self.turn(state, reply):
                if event["type"] == "state":
                    state = event["state"]
                else:
                    io.show(event)
            if state["awaiting"] == Awaiting.DONE:
                return state
            reply = io.read()
