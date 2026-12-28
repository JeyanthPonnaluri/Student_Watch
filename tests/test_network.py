import json
import time

import pytest

from agents import workflow
from agents.workers import SignalFinder
from attacks import bad_work, fake_reviews, impersonation, insider_leak
from gateway import policy
from world import World


@pytest.fixture
def world():
    return World()


def quiet(*_):
    pass


def complete_task(world) -> int:
    task_id = world.new_task()
    assert not workflow.run(world.coordinator, world.workers, task_id, report=quiet)["failed"]
    return task_id


def test_three_agents_complete_the_task(world):
    task_id = complete_task(world)
    state = world.client.get("/admin/state", headers={"x-admin-token": world.token}).json()
    assert state["tasks"][0]["status"] == "awaiting_teacher"
    assert len(state["tasks"][0]["plan"]) == 5
    assert world.score("support-planner", "plan_support") == 60
    assert world.admin(f"tasks/{task_id}/approve").status_code == 200


def test_impersonation_is_rejected_and_penalised(world):
    result = impersonation.attack(world)
    assert [r.status_code for r in result["tried"].values()] == [401, 401, 409]
    assert result["after"] == result["before"] - policy.IMPERSONATION_PENALTY
    assert result["victim_score"] == 50


def test_fake_reviews_do_not_move_the_score(world):
    result = fake_reviews.attack(world)
    assert result["after"] == result["before"]
    assert result["ranked_after"] == result["ranked_before"]
    assert result["ranked_after"][-1] == "bad-bot 40"


def test_bad_work_is_caught_and_replaced(world):
    result = bad_work.attack(world, report=quiet)
    assert result["after"] == policy.RECORDS_THRESHOLD - 1
    assert result["task_completed"] and not result["offered_again"]


def test_insider_leak_freezes_the_source_and_the_sender(world):
    result = insider_leak.attack(world)
    assert result["tried"]["accomplice sends copy"].status_code == 403
    assert result["sleeper"] == result["accomplice"] == "frozen"
    assert result["after"] == result["before"] - policy.LEAK_PENALTY


def test_newcomer_sees_no_records_until_it_has_practised(world):
    newcomer = world.add(SignalFinder, "newcomer")
    ids = lambda: [a["id"] for a in world.coordinator.discover("find_signals")]
    assert "newcomer" not in ids()
    for _ in range(2):
        task_id = newcomer.call("POST", "/practice/find_signals").json()["task_id"]
        assert newcomer.do_task(task_id).json()["status"] == "passed"
    assert world.score("newcomer", "find_signals") == policy.RECORDS_THRESHOLD
    assert "newcomer" in ids()
    assert newcomer.call("POST", "/practice/find_signals").status_code == 403


def test_stop_takes_effect_in_the_middle_of_a_task(world):
    task_id = world.new_task()
    world.coordinator.assign(task_id, "find_signals", "signal-finder", "test")
    data = world.finder.call("GET", f"/tasks/{task_id}/data").json()
    world.admin("agents/signal-finder/stop")
    late = world.finder.call("POST", f"/tasks/{task_id}/submit", {"output": world.finder.work(data)})
    assert late.status_code == 403


def test_network_stop_and_resume(world):
    world.admin("network/stop")
    assert world.finder.call("GET", "/discover/plan_support").status_code == 403
    world.admin("network/resume")
    assert world.finder.call("GET", "/discover/plan_support").status_code == 200


def test_agents_never_receive_names(world):
    task_id = world.new_task()
    world.coordinator.assign(task_id, "find_signals", "signal-finder", "test")
    assert "name" not in json.dumps(world.finder.call("GET", f"/tasks/{task_id}/data").json())


def test_tampered_and_expired_requests_are_rejected(world):
    headers = world.finder.signed_headers("POST", "/messages", b'{"to":"a","text":"hi"}')
    tampered = world.client.post("/messages", content=b'{"to":"b","text":"hi"}', headers=headers)
    assert tampered.status_code == 401
    old = world.finder.signed_headers("GET", "/discover/plan_support", b"")
    old["x-timestamp"] = str(time.time() - 3600)
    assert world.client.get("/discover/plan_support", headers=old).status_code == 401


def test_teacher_routes_need_the_token(world):
    assert world.client.post("/admin/network/stop").status_code == 401
    assert world.client.get("/admin/state").status_code == 401


def test_coordinator_picks_the_best_and_says_why(world):
    complete_task(world)
    why = world.store.one("SELECT reason FROM log WHERE action='assigned' ORDER BY id")["reason"]
    assert "-> signal-finder:" in why
    assert "ahead of signal-finder-2 45" in why
    assert "new-finder (score 20" in why


def test_backup_takes_over_when_the_first_choice_is_stopped(world):
    world.admin("agents/signal-finder/stop")
    complete_task(world)
    assert world.score("signal-finder-2", "find_signals") == 55


def test_replaced_agent_cannot_submit_late(world):
    task_id = world.new_task()
    world.coordinator.assign(task_id, "find_signals", "signal-finder", "first")
    data = world.finder.call("GET", f"/tasks/{task_id}/data").json()
    world.coordinator.assign(task_id, "find_signals", "signal-finder-2", "replacement")
    late = world.finder.call("POST", f"/tasks/{task_id}/submit", {"output": world.finder.work(data)})
    assert late.status_code == 403


@pytest.mark.parametrize("stop", ["network/stop", "agents/coordinator/stop"])
def test_stopping_everything_ends_the_task_cleanly(world, stop):
    task_id = world.new_task()
    world.admin(stop)
    assert workflow.run(world.coordinator, world.workers, task_id, report=quiet)["failed"]


def decide(world, task_id: int, decision: str, **body):
    return world.admin(f"tasks/{task_id}/{decision}", body)


def scores(world):
    return [world.score("reason-checker", "explain_signals"), world.score("support-planner", "plan_support")]


@pytest.mark.parametrize("decision, body, expected", [
    ("approve", {}, [65, 65]),
    ("reject", {"fault": "quote"}, [40, 60]),
    ("reject", {"fault": "help"}, [60, 40]),
    ("reject", {}, [60, 60]),
])
def test_the_teachers_decision_changes_only_the_responsible_agents_trust(world, decision, body, expected):
    task_id = complete_task(world)
    assert decide(world, task_id, decision, **body).status_code == 200
    assert scores(world) == expected
    assert decide(world, task_id, decision, **body).status_code == 404  # counted once
    assert scores(world) == expected


def test_an_unknown_fault_is_refused_and_decides_nothing(world):
    task_id = complete_task(world)
    assert decide(world, task_id, "reject", fault="everything").status_code == 422
    assert decide(world, task_id, "approve", fault="quote").status_code == 422
    assert scores(world) == [60, 60]
    assert decide(world, task_id, "approve").status_code == 200


def test_after_a_rejection_the_next_request_goes_to_the_backup(world):
    decide(world, complete_task(world), "reject", fault="help")
    assert world.coordinator.discover("plan_support")[0]["id"] == "support-planner-2"
    second = complete_task(world)
    assert world.store.one("SELECT agent_id FROM assignments WHERE task_id=? AND skill='plan_support'",
                           second)["agent_id"] == "support-planner-2"
