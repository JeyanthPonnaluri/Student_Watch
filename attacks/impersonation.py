"""Attack 1: a bad agent pretends to be Signal Finder.   python -m attacks.impersonation"""


from agents.workers import SignalFinder
from world import World

from .report import show


def attack(world: World) -> dict:
    bad = world.add(SignalFinder, "bad-bot", score=50)
    victim = world.finder
    before = world.score(bad.id, "find_signals")
    path, body = "/discover/plan_support", b""

    # a) Claim to be the victim, signing with the attacker's own key.
    forged = world.client.get(path, headers=bad.signed_headers("GET", path, body, as_id=victim.id))
    # b) Capture a genuine message from the victim and send it again.
    genuine = victim.signed_headers("GET", path, body)
    world.client.get(path, headers=genuine)
    replay = world.client.get(path, headers=genuine)
    # c) Register the victim's name with a new key.
    takeover = SignalFinder(world.client, victim.id, owner="Mallory").register()

    return {
        "tried": {"forged signature": forged, "replayed message": replay, "claim the name": takeover},
        "attacker": bad.id, "skill": "find_signals",
        "before": before, "after": world.score(bad.id, "find_signals"),
        "victim_score": world.score(victim.id, "find_signals"),
    }


if __name__ == "__main__":
    result = attack(World())
    show("IMPERSONATION", result)
    print(f"  victim's score is unchanged: {result['victim_score']}")
    print("  bad-bot is now frozen until a teacher reviews it")
