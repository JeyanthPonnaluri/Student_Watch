"""An honest agent must not be punishable by someone replaying or relabelling its messages."""

from attacks.impersonation import attack
from world import World

PATH = "/discover/plan_support"


def test_relabelled_message_cannot_frame_an_honest_agent():
    world = World()
    captured = world.finder.signed_headers("GET", PATH, b"")
    relabelled = {**captured, "x-agent-id": "reason-checker"}
    assert world.client.get(PATH, headers=relabelled).status_code == 401
    assert world.score("signal-finder", "find_signals") == 50


def test_repeating_one_forgery_is_penalised_once():
    world = World()
    attack(world)
    forged = world.planner.signed_headers("GET", PATH, b"", as_id="signal-finder")
    for _ in range(3):
        assert world.client.get(PATH, headers=forged).status_code == 401
    assert world.score("support-planner", "plan_support") == 20


def test_review_comments_cannot_carry_student_ids():
    world = World()
    response = world.finder.call("POST", "/reviews",
                                 {"subject": "signal-finder-2", "stars": 1, "comment": "S-1042"})
    assert response.status_code == 403
    assert world.status("signal-finder") == "frozen"
