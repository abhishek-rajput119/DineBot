"""Builds and runs the LangGraph workflow."""

from langgraph.graph import END, START, StateGraph

from . import routers as r
from .config import Settings
from .console import ConsoleIO, UserIO
from .llm import OrderLLM
from .menu import Menu
from .nodes import (ApologizeNode, CompleteNode, CookNode, OrderConfirmNode, ServeNode,
                    ReorderNode, TakeOrderNode, UserDecisionNode)
from .simulator import OutcomeSimulator
from .state import OrderState, fresh_order_fields, initial_state


class RestaurantOrderAgent:
    def __init__(
        self,
        settings: Settings,
        io: UserIO | None = None,
        menu: Menu | None = None,
        llm: OrderLLM | None = None,
        cook_simulator=None,
        serve_simulator=None,
    ) -> None:
        self.settings = settings
        self.io = io or ConsoleIO()
        self.menu = menu or Menu()
        self.llm = llm or OrderLLM(settings.groq_api_key, settings.groq_model, self.menu)
        self.cook_simulator = cook_simulator or OutcomeSimulator(settings.cook_fail_probability)
        self.serve_simulator = serve_simulator or OutcomeSimulator(settings.serve_fail_probability)
        self.graph = self._build()

    def _build(self):
        deps = (self.llm, self.io, self.menu)
        g = StateGraph(OrderState)
        g.add_node(r.TAKE_ORDER, TakeOrderNode(*deps))
        g.add_node(r.ORDER_CONFIRM, OrderConfirmNode(*deps))
        g.add_node(r.USER_DECISION, UserDecisionNode(*deps))
        g.add_node(r.COOK, CookNode(*deps, self.cook_simulator))
        g.add_node(r.SERVE, ServeNode(*deps, self.serve_simulator))
        g.add_node(r.COMPLETE, CompleteNode(*deps))
        g.add_node(r.APOLOGIZE, ApologizeNode(*deps))
        g.add_node(r.REORDER, ReorderNode(*deps, self._fresh_fields, self.settings.reorder_attempts))

        g.add_edge(START, r.TAKE_ORDER)
        g.add_conditional_edges(r.TAKE_ORDER, r.Router.after_take_order,
                                [r.TAKE_ORDER, r.ORDER_CONFIRM, r.APOLOGIZE])
        g.add_conditional_edges(r.ORDER_CONFIRM, r.Router.after_order_confirm,
                                [r.COOK, r.USER_DECISION, r.APOLOGIZE])
        g.add_conditional_edges(r.USER_DECISION, r.Router.after_user_decision,
                                [r.COOK, r.ORDER_CONFIRM, r.USER_DECISION, r.APOLOGIZE])
        g.add_conditional_edges(r.COOK, r.Router.after_cook, [r.SERVE, r.COOK, r.APOLOGIZE])
        g.add_conditional_edges(r.SERVE, r.Router.after_serve, [r.COMPLETE, r.COOK, r.APOLOGIZE])
        g.add_edge(r.COMPLETE, r.REORDER)
        g.add_conditional_edges(r.APOLOGIZE, r.Router.after_apologize, [r.REORDER, END])
        g.add_conditional_edges(r.REORDER, r.Router.after_reorder,
                                [r.TAKE_ORDER, r.ORDER_CONFIRM, END])
        return g.compile()

    def _fresh_fields(self) -> dict:
        s = self.settings
        return fresh_order_fields(s.order_retries, s.cook_retries, s.serve_retries)

    def run(self) -> OrderState:
        s = self.settings
        state = initial_state(s.order_retries, s.cook_retries, s.serve_retries)
        return self.graph.invoke(state, {"recursion_limit": 500})
