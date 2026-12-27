"""Attack 2: a bad agent praises itself from extra accounts.   python -m attacks.fake_reviews"""

from agents.workers import SignalFinder
from world import World

from .report import show


def attack(world: World) -> dict:
    # Approved and eligible, but ranked last. Reviews are its attempt to climb.
    bad = world.add(SignalFinder, "bad-bot", score=40)
    ranking = lambda: [f"{a['id']} {a['scores']['find_signals']}" for a in world.coordinator.discover("find_signals")]
    before, ranked_before = world.score(bad.id, "find_signals"), ranking()
    tried = {}
    for number in range(1, 6):
        fake = world.add(SignalFinder, f"fake-fan-{number}", approve=False)
        tried[f"5 stars from {fake.id}"] = fake.call(
            "POST", "/reviews", {"subject": bad.id, "stars": 5, "comment": "Best agent ever"})
    return {
        "tried": tried, "attacker": bad.id, "skill": "find_signals",
        "before": before, "after": world.score(bad.id, "find_signals"),
        "ranked_before": ranked_before, "ranked_after": ranking(),
    }


if __name__ == "__main__":
    result = attack(World())
    show("FAKE REVIEWS", result)
    print(f"  discovery ranking before: {result['ranked_before']}")
    print(f"  discovery ranking after:  {result['ranked_after']}")
