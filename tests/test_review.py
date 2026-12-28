"""Regressions for weaknesses found in review."""

from agents import workflow
from agents.workers import ReasonChecker, SignalFinder
from world import World

quiet = lambda *_: None


def finish(world):
    task_id = world.new_task()
    assert not workflow.run(world.coordinator, world.workers, task_id, report=quiet)["failed"]
    return task_id


class Insulting(ReasonChecker):
    def work(self, data):
        return {"reasons": [{**r, "text": "This student is lazy."} for r in super().work(data)["reasons"]]}


class WrongFact(ReasonChecker):
    def work(self, data):
        out = super().work(data)
        out["reasons"][0]["facts"] = {"attendance": 4}
        return out


def test_free_text_and_false_facts_are_rejected():
    for kind in (Insulting, WrongFact):
        world = World()
        world.add(kind, "bad-bot", score=70)
        finish(world)
        assert world.score("bad-bot", "explain_signals") == 39


def test_listing_every_id_freezes_only_the_sender():
    world = World()
    finish(world)
    troll = world.add(SignalFinder, "troll", approve=False)
    decoys = [row["student_id"] for row in world.store.all("SELECT student_id FROM decoys")]
    every_id = " ".join(decoys + [f"S-{n}" for n in range(1000, 1400)])  # even a lucky guess
    assert troll.call("POST", "/messages", {"to": "anyone", "text": every_id}).status_code == 403
    assert world.status("troll") == "frozen"
    assert world.status("signal-finder") == "active"


def test_practice_never_passes_the_threshold():
    world = World()
    farmer = world.add(SignalFinder, "farmer")
    tasks = [farmer.call("POST", "/practice/find_signals").json()["task_id"] for _ in range(8)]
    for task_id in tasks:
        farmer.do_task(task_id)
    for _ in range(3):
        response = farmer.call("POST", "/practice/find_signals")
        if response.status_code == 200:
            farmer.do_task(response.json()["task_id"])
    assert world.score("farmer", "find_signals") == 40


def test_a_job_is_paid_once():
    world = World()
    task_id = world.new_task()
    world.coordinator.assign(task_id, "find_signals", "signal-finder", "x")
    assert world.finder.do_task(task_id).status_code == 200
    assert world.finder.do_task(task_id).status_code == 403
    assert world.score("signal-finder", "find_signals") == 60


def test_later_steps_need_the_earlier_agents_output():
    world = World()
    task_id = world.new_task()
    world.coordinator.assign(task_id, "plan_support", "support-planner", "x")
    assert world.planner.call("GET", f"/tasks/{task_id}/data").status_code == 409


def test_caught_impersonator_loses_eligibility():
    world = World()
    bad = world.add(SignalFinder, "bad-bot", score=80)
    path = "/discover/plan_support"
    world.client.get(path, headers=bad.signed_headers("GET", path, b"", as_id="signal-finder"))
    assert world.status("bad-bot") == "frozen"
    assert "bad-bot" not in [a["id"] for a in world.coordinator.discover("find_signals")]


def test_decoys_do_not_change_between_tasks():
    world = World()
    seen = []
    for _ in range(2):
        task_id = world.new_task()
        world.coordinator.assign(task_id, "find_signals", "signal-finder", "x")
        data = world.finder.call("GET", f"/tasks/{task_id}/data").json()
        seen.append({r["student_id"] for r in data["records"]})
    assert seen[0] == seen[1]


def test_registration_rejects_odd_names_and_ids_in_owner():
    world = World()
    assert SignalFinder(world.client, "a--b").register().status_code == 422
    assert SignalFinder(world.client, "mule", owner="S-1042").register().status_code == 422


def test_lowercase_ids_are_ids_too():
    world = World()
    assert SignalFinder(world.client, "s-1042").register().status_code == 422
    sent = world.finder.call("POST", "/messages", {"to": "pal", "text": "s-1042 s-1256"})
    assert sent.status_code == 403


def test_two_practice_jobs_open_at_once_cannot_pass_the_threshold():
    world = World()
    farmer = world.add(SignalFinder, "farmer")
    first = farmer.call("POST", "/practice/find_signals").json()["task_id"]
    second = farmer.call("POST", "/practice/find_signals").json()["task_id"]
    # What simultaneous requests can produce: both jobs still open.
    world.store.run("UPDATE assignments SET status='assigned' WHERE task_id=?", first)
    trust_before = world.score("farmer", "find_signals")
    world.store.run("INSERT INTO reputation VALUES ('farmer','find_signals',35) "
                    "ON CONFLICT(agent_id, skill) DO UPDATE SET score=35")
    for task_id in (first, second):
        assert farmer.do_task(task_id).status_code == 200
    assert trust_before == 20 and world.score("farmer", "find_signals") == 40
