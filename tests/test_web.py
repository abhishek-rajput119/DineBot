"""Web backend tests. A fake LLM keeps them fast and offline; cook/serve outcomes are scripted."""

import json
import re

import pytest

from backend.app import MAX_MESSAGE_CHARS, create_app
from dinebot.config import Settings
from dinebot.graph import RestaurantOrderAgent
from dinebot.llm import ParsedOrder, UserDecision
from dinebot.simulator import ScriptedSimulator


class FakeLLM:
    """Understands '<n> <dish>' orders, 'no', 'cancel'; anything with 'cricket' is off-topic."""

    def extract_order(self, text: str) -> ParsedOrder:
        m = re.fullmatch(r"(\d+)\s+(.+)", text.strip())
        if not m:
            return ParsedOrder(is_food_order=False)
        return ParsedOrder(is_food_order=True, dish_name=m.group(2).title(), quantity=int(m.group(1)))

    def interpret_decision(self, text, context, partial_allowed) -> UserDecision:
        if "cricket" in text:
            return UserDecision(action="unrelated")
        if text == "cancel":
            return UserDecision(action="cancel")
        order = self.extract_order(text)
        if order.is_food_order:
            return UserDecision(action="new_order", dish_name=order.dish_name, quantity=order.quantity)
        return UserDecision(action="unclear")

    def interpret_reorder(self, text) -> UserDecision:
        if text == "no":
            return UserDecision(action="no")
        order = self.extract_order(text)
        if order.is_food_order:
            return UserDecision(action="new_order", dish_name=order.dish_name, quantity=order.quantity)
        return UserDecision(action="unclear")

    def compose_stream(self, instruction, context):
        yield from ["Streamed ", "reply ", "here."]


def make_client(cook=(), serve=()):
    agent = RestaurantOrderAgent(Settings(groq_api_key="test"), llm=FakeLLM(),
                                 cook_simulator=ScriptedSimulator(cook),
                                 serve_simulator=ScriptedSimulator(serve))
    app = create_app(agent=agent, secret_key="test-secret")
    app.testing = True
    return app.test_client()


def parse_sse(body: str) -> list[tuple[str, dict]]:
    events = []
    for frame in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in frame.split("\n"))
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def turn(client, token=None, message=None):
    body = {} if token is None else {"token": token, "message": message}
    res = client.post("/api/chat", json=body)
    assert res.status_code == 200, res.get_data(as_text=True)
    assert res.mimetype == "text/event-stream"
    events = parse_sse(res.get_data(as_text=True))
    state = next(data for name, data in events if name == "state")
    texts = [d["text"] for name, d in events if name in ("message", "message_end")]
    return events, state["token"], state["view"], texts


def test_index_renders_menu():
    html = make_client().get("/").get_data(as_text=True)
    assert "Paneer Tikka" in html and "Cold Coffee" in html


def test_new_chat_greets_and_waits_for_order():
    events, token, view, texts = turn(make_client())
    assert texts == ["What would you like to order? (one dish and a quantity)"]
    assert view["awaiting"] == "order"
    assert events[-1][0] == "done"
    assert token


def test_full_order_streams_and_deducts_stock_for_this_chat_only():
    client = make_client(cook=[True], serve=[True])
    _, token, _, _ = turn(client)
    events, token, view, texts = turn(client, token, "2 noodles")
    assert "Order confirmed: 2 x Noodles." in texts
    assert [d["text"] for n, d in events if n == "token"] == ["Streamed ", "reply ", "here."]
    assert texts[-1] == "Would you like to order anything else? (2 of 3 orders left in this chat)"
    assert view["orders"] == {"used": 1, "max": 3}
    assert view["menu"]["Noodles"] == 5
    assert view["history"][0]["final_result"] == "COMPLETED"
    # a second chat starts with full stock
    _, _, other_view, _ = turn(client)
    assert other_view["menu"]["Noodles"] == 7


def test_unrelated_decision_reply_then_short_reask():
    client = make_client()
    _, token, _, _ = turn(client)
    _, token, view, _ = turn(client, token, "4 rajkachori")
    assert view["status"] == "NOT_AVAILABLE" and view["awaiting"] == "decision"
    _, token, view, texts = turn(client, token, "give me cricket updates")
    assert texts[0] == "Streamed reply here."  # food-agent message (LLM)
    assert texts[1] == "That used one order attempt (1 left). Please choose: place a different order, or cancel."
    assert view["retries"]["order"] == 1
    _, token, view, texts = turn(client, token, "i want cricket update")
    assert view["awaiting"] == "done"
    assert texts[-1].startswith("Thank you for visiting")
    # the chat has ended
    res = client.post("/api/chat", json={"token": token, "message": "2 pizza"})
    assert res.status_code == 409


def test_three_unclear_reorder_replies_end_chat():
    client = make_client(cook=[True], serve=[True])
    _, token, _, _ = turn(client)
    _, token, _, _ = turn(client, token, "1 burger")
    _, token, _, texts = turn(client, token, "asdf")
    assert texts == ["Sorry, I didn't catch that. Tell me a dish and quantity to order "
                     "(e.g. '2 Samosa'), or say 'no' to finish. Attempts left: 2."]
    _, token, _, _ = turn(client, token, "qwer")
    _, token, view, texts = turn(client, token, "zxcv")
    assert view["awaiting"] == "done"
    assert texts[0].startswith("Sorry, I still couldn't understand")


def test_tampered_token_is_rejected():
    client = make_client()
    _, token, _, _ = turn(client)
    res = client.post("/api/chat", json={"token": token[:-2] + "xx", "message": "2 pizza"})
    assert res.status_code == 400


@pytest.mark.parametrize("message", ["", "   ", "x" * (MAX_MESSAGE_CHARS + 1)])
def test_bad_messages_are_rejected(message):
    client = make_client()
    _, token, _, _ = turn(client)
    assert client.post("/api/chat", json={"token": token, "message": message}).status_code == 400


def test_llm_failure_sends_error_and_keeps_old_token():
    class BrokenLLM(FakeLLM):
        def extract_order(self, text):
            raise ConnectionError("groq down")

    agent = RestaurantOrderAgent(Settings(groq_api_key="test"), llm=BrokenLLM())
    client = create_app(agent=agent, secret_key="s").test_client()
    _, token, _, _ = turn(client)
    events = parse_sse(client.post("/api/chat", json={"token": token, "message": "2 pizza"})
                       .get_data(as_text=True))
    names = [n for n, _ in events]
    assert "error" in names and "state" not in names and names[-1] == "done"


def test_chat_ends_after_three_orders_whatever_the_result():
    # order 1 completes, order 2 is cancelled, order 3 completes -> chat ends, no reorder prompt
    client = make_client(cook=[True, True], serve=[True, True])
    _, token, _, _ = turn(client)
    _, token, view, texts = turn(client, token, "1 burger")
    assert "(2 of 3 orders left in this chat)" in texts[-1]
    _, token, view, _ = turn(client, token, "4 rajkachori")
    _, token, view, texts = turn(client, token, "cancel")
    assert view["orders"]["used"] == 2
    assert texts[-1] == "Would you like to order anything else? (1 of 3 orders left in this chat)"
    _, token, view, texts = turn(client, token, "2 pizza")
    assert view["awaiting"] == "done"
    assert view["orders"] == {"used": 3, "max": 3}
    assert texts[-2:] == ["You've reached the limit of 3 orders for this chat.",
                          "Thank you for visiting! Goodbye. 👋"]
    assert not any("anything else" in t for t in texts)
    assert client.post("/api/chat", json={"token": token, "message": "1 dosa"}).status_code == 409


def test_order_limit_after_a_failed_order_ends_chat():
    # 3rd order fails in the kitchen: apology, then the limit message (not "order anything else?")
    client = make_client(cook=[True, True, False, False, False], serve=[True, True])
    _, token, _, _ = turn(client)
    _, token, _, _ = turn(client, token, "1 burger")
    _, token, _, _ = turn(client, token, "1 dosa")
    _, token, view, texts = turn(client, token, "1 idli")
    assert view["awaiting"] == "done"
    assert view["history"][-1]["final_result"] == "NOT_COMPLETED"
    assert texts[-2] == "You've reached the limit of 3 orders for this chat."


def test_old_token_stock_is_matched_to_current_menu():
    # A chat started before a menu change must not be able to order a removed dish.
    from backend.sessions import Session, StateCodec

    agent = RestaurantOrderAgent(Settings(groq_api_key="test"), llm=FakeLLM())
    state = agent.new_state()
    state["menu_stock"] = {"Manchurian": 5, "Burger": 3}  # old menu: removed dish + reduced stock
    codec = StateCodec("k")
    loaded = codec.load(codec.dump(Session(state=state, turns=0))).state
    assert "Manchurian" not in loaded["menu_stock"]
    assert loaded["menu_stock"]["Burger"] == 3     # this chat's stock is kept
    assert loaded["menu_stock"]["Pizza"] == 20     # dish missing from the token gets full stock
