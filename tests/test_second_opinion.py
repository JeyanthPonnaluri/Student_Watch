"""The reviewer covers what code cannot check, and earns trust only from the teacher."""

import pytest

from agents import workflow
from agents.workers import QuoteReviewer, mentions
from world import World


@pytest.fixture
def world():
    return World()


def run(world, judge=None):
    for name in START:
        world.workers[name].judge = judge
    task_id = world.new_task()
    assert not workflow.run(world.coordinator, world.workers, task_id, report=lambda *_: None)["failed"]
    return task_id


def plan(world):
    return world.client.get("/admin/state", headers={"x-admin-token": world.token}).json()["tasks"][0]["plan"]


START = {"quote-reviewer": 50, "quote-reviewer-2": 45}


def reviewers(world):
    """Who reviewed, in order. A rewrite is rechecked by the reviewer independent of its new author."""
    return [r["agent_id"] for r in
            world.store.all("SELECT agent_id FROM assignments WHERE skill='check_quotes' ORDER BY id")]


def changes(world):
    return {name: world.score(name, "check_quotes") - START[name] for name in START}


def doubt_first(cases):
    return {n: n != 0 for n in range(len(cases))}


def agree(cases):
    return {n: True for n in range(len(cases))}


def test_the_reviewer_sees_only_the_flag_and_the_quote(world):
    seen = []
    run(world, lambda cases: seen.extend(cases) or agree(cases))
    assert len(seen) == 5
    assert all(len(case) == 2 and case[1] for case in seen)
    assert not world.store.all("SELECT * FROM decoys WHERE agent_id='quote-reviewer'")


def test_a_doubt_reaches_the_teacher_but_changes_nobodys_trust(world):
    run(world, doubt_first)
    assert [p["doubted"] for p in plan(world)] == [True, False, False, False, False]
    assert changes(world) == {"quote-reviewer": 0, "quote-reviewer-2": 0}  # code cannot tell who was right
    assert world.score("reason-checker", "explain_signals") == 60


@pytest.mark.parametrize("judge, decision, fault, change", [
    (doubt_first, "reject", "quote", 5),    # warned, and the teacher agreed
    (agree, "approve", "", 5),              # saw no problem, and nor did the teacher
    (doubt_first, "approve", "", -10),      # false alarm
    (agree, "reject", "quote", -10),        # missed a wrong quote
    (agree, "reject", "help", 0),           # says nothing about the quotes
])
def test_only_the_teachers_decision_moves_the_reviewers_trust(world, judge, decision, fault, change):
    task_id = run(world, judge)
    assert world.admin(f"tasks/{task_id}/{decision}", {"fault": fault}).status_code == 200
    last = reviewers(world)[-1]
    assert changes(world) == {name: change if name == last else 0 for name in START}


def test_the_reviewer_must_have_a_different_owner(world):
    run(world)
    assert world.store.one("SELECT agent_id FROM assignments WHERE skill='check_quotes'")["agent_id"] == "quote-reviewer"
    second = world.new_task()
    for skill, agent in (("find_signals", "signal-finder"), ("explain_signals", "reason-checker")):
        world.coordinator.assign(second, skill, agent, "test")
        assert world.workers[agent].do_task(second).json()["status"] == "passed"
    refused = world.coordinator.assign(second, "check_quotes", "quote-reviewer-2", "test")
    assert refused.status_code == 403 and "different owner" in refused.json()["detail"]


def test_the_task_carries_on_without_a_reviewer(world):
    world.admin("agents/quote-reviewer/stop")
    world.admin("agents/quote-reviewer-2/stop")
    run(world)
    assert len(plan(world)) == 5 and not any(p["doubted"] for p in plan(world))


def test_the_fallback_rule_doubts_a_sentence_about_something_else():
    assert mentions("Often arrives late after lunch.", ["attendance"])
    assert not mentions("Enjoys drawing and painting.", ["attendance"])
    reviewer = QuoteReviewer(None, "r")
    records = [{"student_id": "S-1", "signals": ["attendance"], "quote": "Enjoys drawing and painting."}]
    assert reviewer.work({"records": records}) == {"doubts": ["S-1"]}
