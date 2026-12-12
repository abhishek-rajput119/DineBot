"""Groq-backed LLM helper: order extraction, decision interpretation, streamed user messages."""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from groq import Groq

from .menu import Menu


@dataclass
class ParsedOrder:
    is_food_order: bool
    dish_name: str = ""
    quantity: int = 0


DecisionAction = Literal["accept_partial", "new_order", "cancel", "unrelated", "unclear", "yes", "no"]


@dataclass
class UserDecision:
    action: DecisionAction
    dish_name: str = ""
    quantity: int = 0


class OrderLLM:
    def __init__(self, api_key: str, model: str, menu: Menu) -> None:
        self._client = Groq(api_key=api_key)
        self._model = model
        self._menu = menu

    # ---- low-level -------------------------------------------------------

    def _chat(self, system: str, user: str, json_mode: bool = False) -> str:
        kwargs = {"response_format": {"type": "json_object"}} if json_mode else {}
        response = self._client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=0,
            **kwargs,
        )
        return response.choices[0].message.content or ""

    def _stream(self, system: str, user: str) -> Iterator[str]:
        stream = self._client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=0,
            stream=True,
        )
        for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content

    def _chat_json(self, system: str, user: str) -> dict:
        try:
            return json.loads(self._chat(system, user, json_mode=True))
        except (json.JSONDecodeError, TypeError):
            return {}

    @staticmethod
    def _to_int(value) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    def _menu_names(self) -> str:
        return ", ".join(self._menu.dish_names())

    # ---- tasks -----------------------------------------------------------

    def extract_order(self, user_text: str) -> ParsedOrder:
        system = f"""
            You extract food orders for a restaurant ordering agent.
            An order is ONE dish and a quantity. Respond with JSON only:
            {{"is_food_order": bool, "dish_name": str, "quantity": int}}
            Rules:
            - If the message is not about ordering food, set is_food_order=false, dish_name="", quantity=0.
            - If the dish clearly refers to one of these menu dishes, use the exact menu spelling: {self._menu_names()}.
            Otherwise keep the dish name exactly as the user wrote it (do NOT substitute a different dish).
            - If no quantity is stated, use 1. Convert number words to integers.
            - If several dishes are mentioned, take only the first one.
        """
        data = self._chat_json(system, user_text)
        return ParsedOrder(
            is_food_order=bool(data.get("is_food_order")),
            dish_name=str(data.get("dish_name") or "").strip(),
            quantity=self._to_int(data.get("quantity")),
        )

    def interpret_decision(self, user_text: str, context: str, partial_allowed: bool) -> UserDecision:
        options = '"accept_partial", "new_order", "cancel", "unrelated", "unclear"' if partial_allowed \
            else '"new_order", "cancel", "unrelated", "unclear"'
        system = f"""
            You interpret a restaurant customer's reply after their order could not be fully served.
            Context: {context}
            Respond with JSON only: {{"action": one of [{options}], "dish_name": str, "quantity": int}}
            - accept_partial: the customer agrees to take the available (smaller) quantity of the same dish.
            - new_order: the customer names ANY dish (even one NOT on the menu - availability is checked later),
            fill dish_name & quantity; quantity defaults to 1.
            If the dish clearly refers to one of these menu dishes, use the exact menu spelling: {self._menu_names()}.
            - cancel: the customer does not want to order anymore.
            - unrelated: a question or request that has nothing to do with food ordering
            (e.g. sports/cricket scores, news, weather, coding, general knowledge).
            - unclear: anything else - gibberish or a food-related reply you cannot interpret.
        """
        data = self._chat_json(system, user_text)
        action = data.get("action")
        allowed = {"new_order", "cancel", "unrelated", "unclear"} | ({"accept_partial"} if partial_allowed else set())
        if action not in allowed:
            action = "unclear"
        return UserDecision(
            action=action,
            dish_name=str(data.get("dish_name") or "").strip(),
            quantity=self._to_int(data.get("quantity")),
        )

    def interpret_reorder(self, user_text: str) -> UserDecision:
        """Action is 'new_order' (dish given), 'yes' (wants to order, no dish yet),
        'no' (explicit decline) or 'unclear' (anything else - the caller asks again)."""
        system = f"""
            The customer was asked "Would you like to order anything else?".
            Respond with JSON only: {{"action": "new_order" | "yes" | "no" | "unclear", "dish_name": str, "quantity": int}}
            - new_order: they name ANY dish (even one not on the menu); fill dish_name & quantity (default 1).
            If the dish clearly refers to one of these menu dishes, use the exact menu spelling: {self._menu_names()}.
            - yes: they want to order more but did not name a dish.
            - no: they clearly decline or say they are done (e.g. "no", "nothing", "that's all", "bye", "exit").
            - unclear: anything else - gibberish, unrelated text, or a reply you cannot interpret.
        """
        data = self._chat_json(system, user_text)
        action = data.get("action")
        if action not in {"new_order", "yes", "no", "unclear"}:
            action = "unclear"  # never end the chat on a reply we could not interpret
        return UserDecision(action=action, dish_name=str(data.get("dish_name") or "").strip(),
                            quantity=self._to_int(data.get("quantity")))

    def compose_stream(self, instruction: str, context: str) -> Iterator[str]:
        """Customer-facing message, yielded piece by piece as the LLM writes it."""
        system = f"""
            You are a polite restaurant food-ordering assistant. Reply in 1-2 short sentences.
            Base your reply only on this context, do not invent facts. Context: {context}
        """
        started = False
        for piece in self._stream(system, instruction):
            if not started:  # drop leading whitespace, like str.strip() did
                piece = piece.lstrip()
                if not piece:
                    continue
                started = True
            yield piece
