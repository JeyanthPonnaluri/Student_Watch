"""A doubted quote gets one rewrite by someone else, and nobody can farm trust from it."""

from agents import workflow
from attacks import irrelevant_quote
from world import World


def quiet(*_):
    pass


def run(world, judge):
    for name in ("quote-reviewer", "quote-reviewer-2"):
        world.workers[name].judge = judge
    task_id = world.new_task()
    assert not workflow.run(world.coordinator, world.workers, task_id, report=quiet)["failed"]
    return task_id


def authors(world, skill):
    return [r["agent_id"] for r in world.store.all("SELECT agent_id FROM assignments WHERE skill=? ORDER BY id", skill)]


def test_a_reviewer_that_always_doubts_gets_one_rewrite_and_no_more():
    world = World()
    run(world, lambda cases: {n: False for n in range(len(cases))})
    assert authors(world, "explain_signals") == ["reason-checker", "reason-checker-2"]
    assert len(authors(world, "check_quotes")) == 2
    assert world.score("reason-checker", "explain_signals") == 60
    assert world.score("reason-checker-2", "explain_signals") == 45  # a rewrite earns nothing


def plan(world):
    return world.client.get("/admin/state", headers={"x-admin-token": world.token}).json()["tasks"][0]["plan"]


def test_an_accepted_rewrite_replaces_only_the_questioned_quote():
    world, rounds = World(), []

    def doubt_the_first_once(cases):
        rounds.append(cases)
        return {n: n != 0 or len(rounds) > 1 for n in range(len(cases))}

    run(world, doubt_the_first_once)
    assert [bool(p["replaced_quote"]) for p in plan(world)] == [True, False, False, False, False]
    assert not any(p["doubted"] for p in plan(world))


def test_a_rewrite_that_is_also_doubted_leaves_the_first_quote_with_a_warning():
    world, seen = World(), []

    def doubt_the_first_always(cases):
        seen.append(cases[0][1])
        return {n: n != 0 for n in range(len(cases))}

    run(world, doubt_the_first_always)
    shown = plan(world)[0]
    assert seen[0] != seen[1]  # a different sentence was tried
    assert shown["quote"] == seen[0] and shown["doubted"] and not shown["replaced_quote"]


def test_no_rewrite_without_a_doubt():
    world = World()
    task_id = run(world, lambda cases: {n: True for n in range(len(cases))})
    assert authors(world, "explain_signals") == ["reason-checker"]
    refused = world.coordinator.assign(task_id, "explain_signals", "reason-checker-2", "again")
    assert refused.status_code == 404  # the finished task is no longer open


def test_an_unrelated_but_genuine_quote_is_caught_and_replaced():
    result = irrelevant_quote.attack(World(), report=quiet)
    assert result["completed"] and result["replaced"] >= 4 and result["still_doubted"] == 0
    assert result["score"] == 90
