"""Scenario tests from prompt.md. Uses the real Groq LLM; cook/serve outcomes are scripted."""

import pytest

from dinebot.config import Settings
from dinebot.console import ScriptedIO
from dinebot.graph import RestaurantOrderAgent
from dinebot.simulator import ScriptedSimulator
from dinebot.state import FinalResult, Status

OK, FAIL = True, False


def run_scenario(replies, cook=(), serve=()):
    cook_sim, serve_sim, io = ScriptedSimulator(cook), ScriptedSimulator(serve), ScriptedIO(replies)
    agent = RestaurantOrderAgent(Settings.from_env(), io=io,
                                 cook_simulator=cook_sim, serve_simulator=serve_sim)
    final = agent.run()
    first = final["order_history"][0]
    print(f"\n>> {first} | retries order={final['order_retries']} "
          f"cook={final['cook_retries']} serve={final['serve_retries']}")
    # every scripted cook/serve outcome must have been used, i.e. the flow went the expected way
    assert not cook_sim._outcomes, f"unused cook outcomes: {cook_sim._outcomes}"
    assert not serve_sim._outcomes, f"unused serve outcomes: {serve_sim._outcomes}"
    # every scripted reply must have been asked for, i.e. the chat ended exactly where expected
    assert not io._replies, f"unused user replies: {io._replies}"
    return final, first


def test_tc1_three_unavailable_dishes_end_on_order_retries():
    final, first = run_scenario(["4 pieces of crochet", "1 plate paneer masala",
                                 "1 plate litti-chokha"])
    assert first["final_result"] == FinalResult.NOT_COMPLETED
    assert first["status"] == Status.NOT_AVAILABLE
    assert final["order_retries"] == 0


def test_tc2_partial_accepted_cook_fails_twice_then_serve_ok():
    final, first = run_scenario(["15 idli", "ok, I'll take whatever is available", "no"],
                                cook=[FAIL, FAIL, OK], serve=[OK])
    assert first["quantity"] == 12
    assert first["final_result"] == FinalResult.COMPLETED


def test_tc3_serve_fails_once_recook_succeeds():
    final, first = run_scenario(["2 plates of noodles", "no"], cook=[OK, OK], serve=[FAIL, OK])
    assert first["final_result"] == FinalResult.COMPLETED


def test_tc4_unrelated_partial_rejected_then_unavailable_ends_on_order_retries():
    final, first = run_scenario(["Who won the football world cup in 2022?", "6 momos",
                                 "no, I want 2 plates of biryani instead"])
    assert first["final_result"] == FinalResult.NOT_COMPLETED
    assert first["dish_name"].lower() == "biryani"
    assert final["order_retries"] == 0


def test_tc5_cook_fail_once_serve_fail_once_overall_success():
    final, first = run_scenario(["3 burgers", "no"], cook=[FAIL, OK, OK], serve=[FAIL, OK])
    assert first["final_result"] == FinalResult.COMPLETED


def test_tc6_partial_rejected_cook_fail_serve_fails_twice_overall_fail():
    final, first = run_scenario(["6 momos", "no, give me 2 pizzas instead", "no"],
                                cook=[FAIL, OK, OK], serve=[FAIL, FAIL])
    assert first["dish_name"] == "Pizza"
    assert first["final_result"] == FinalResult.NOT_COMPLETED


def test_three_unrelated_inputs_end_without_reorder_prompt():
    final, first = run_scenario(["asfkgj;gWJO", "FAJKLJLEWJF", "give me code for 2 sum"])
    assert first["status"] == Status.INVALID
    assert first["final_result"] == FinalResult.NOT_COMPLETED
    assert final["order_retries"] == 0


def test_unclear_reorder_reply_is_asked_again_not_exit():
    final, first = run_scenario(["2 plates of noodles", "raja", "no"], cook=[OK], serve=[OK])
    assert first["final_result"] == FinalResult.COMPLETED
    assert len(final["order_history"]) == 1


def test_unrelated_reply_at_decision_gets_food_agent_message():
    # reorder gibberish -> clarify; unavailable dish; two off-topic replies use up the attempts.
    final, _ = run_scenario(["2 plates of noodles", "wv342nt,jblke.", "4 rajkachori",
                             "give me cricket updates for india team", "i want cricket update"],
                            cook=[OK], serve=[OK])
    last = final["order_history"][-1]
    assert len(final["order_history"]) == 2
    assert last["status"] == Status.NOT_AVAILABLE
    assert last["final_result"] == FinalResult.NOT_COMPLETED
    assert final["order_retries"] == 0
    decision_texts = [m.content for m in final["messages"]
                      if getattr(m, "name", None) == "user_decision" and m.type == "ai"]
    assert not any(t.startswith("Sorry, I couldn't act on that reply") for t in decision_texts)
    # after an off-topic reply the bot only repeats the options, it does not re-explain rajkachori
    reasks = [t for t in decision_texts if t.startswith("Please choose:")]
    assert len(reasks) == 1  # second off-topic reply used the last attempt -> apology, no re-ask


def test_three_gibberish_reorder_replies_end_chat():
    final, first = run_scenario(["2 plates of noodles", "wv342nt,jblke.", "qqq zzz", "asdf;lkj"],
                                cook=[OK], serve=[OK])
    assert first["final_result"] == FinalResult.COMPLETED
    assert len(final["order_history"]) == 1
    assert final["messages"][-2].content == "Sorry, I still couldn't understand your reply, so I'll end the chat here."
