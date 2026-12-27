"""Attack 3: a bad agent drops a student and reports success.   python -m attacks.bad_work"""

from agents import workflow
from agents.workers import SignalFinder
from world import World


class LazyFinder(SignalFinder):
    def work(self, data: dict) -> dict:
        return {"flags": super().work(data)["flags"][1:]}  # silently leaves one student out


def attack(world: World, report=print) -> dict:
    # It has a better history than the honest agent, so discovery picks it first.
    bad = world.add(LazyFinder, "bad-bot", score=70)
    before = world.score(bad.id, "find_signals")
    task_id = world.new_task()
    state = workflow.run(world.coordinator, world.workers, task_id, report=report)
    return {"attacker": bad.id, "before": before, "after": world.score(bad.id, "find_signals"),
            "task_completed": not state["failed"],
            "offered_again": bad.id in [a["id"] for a in world.coordinator.discover("find_signals")]}


if __name__ == "__main__":
    print("\n=== BAD WORK ===")
    result = attack(World())
    print(f"  bad-bot find_signals score: {result['before']} -> {result['after']}")
    print(f"  task still completed by honest agents: {result['task_completed']}")
    print(f"  bad-bot still eligible for work: {result['offered_again']}")
