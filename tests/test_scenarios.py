"""Scenario tests from prompt.md. Uses the real Groq LLM; cook/serve outcomes are scripted."""

import pytest

from restaurantmanagement.config import Settings
from restaurantmanagement.console import ScriptedIO
from restaurantmanagement.graph import RestaurantOrderAgent
from restaurantmanagement.simulator import ScriptedSimulator
from restaurantmanagement.state import FinalResult, Status

OK, FAIL = True, False


def run_scenario(replies, cook=(), serve=()):
    cook_sim, serve_sim = ScriptedSimulator(cook), ScriptedSimulator(serve)
    agent = RestaurantOrderAgent(Settings.from_env(), io=ScriptedIO(replies),
                                 cook_simulator=cook_sim, serve_simulator=serve_sim)
    final = agent.run()
    first = final["order_history"][0]
    print(f"\n>> {first} | retries order={final['order_retries']} "
          f"cook={final['cook_retries']} serve={final['serve_retries']}")
    # every scripted cook/serve outcome must have been used, i.e. the flow went the expected way
    assert not cook_sim._outcomes, f"unused cook outcomes: {cook_sim._outcomes}"
    assert not serve_sim._outcomes, f"unused serve outcomes: {serve_sim._outcomes}"
    return final, first


def test_tc1_three_unavailable_dishes_end_on_order_retries():
    final, first = run_scenario(["4 pieces of crochet", "1 plate paneer masala",
                                 "1 plate litti-chokha", "no"])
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
                                 "no, I want 2 plates of biryani instead", "no"])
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
