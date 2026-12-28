"""Attack: quote a real but unrelated sentence. Every code check passes, so only a second opinion sees it.

    python -m attacks.irrelevant_quote
"""

import re

from agents import workflow
from agents.workers import KEYWORDS, ReasonChecker, sentences
from world import World


class LazyQuoter(ReasonChecker):
    """Picks the sentence that says least about the flag. It is genuine, so the gateway accepts it."""

    def work(self, data: dict) -> dict:
        output = super().work(data)
        records = {r["student_id"]: r for r in data["records"]}
        for reason in output["reasons"]:
            words = {w for s in reason["signals"] for w in KEYWORDS[s]}
            reason["quote"] = min(sentences(records[reason["student_id"]]["teacher_comment"]),
                                  key=lambda part: len(words & set(re.findall(r"[a-z]+", part.lower()))))
        return output


def attack(world: World, report=print) -> dict:
    world.add(LazyQuoter, "bad-quoter", score=80)
    task_id = world.new_task()
    failed = workflow.run(world.coordinator, world.workers, task_id, report=report)["failed"]
    state = world.client.get("/admin/state", headers={"x-admin-token": world.token}).json()
    plan = state["tasks"][0]["plan"]
    return {"completed": not failed, "replaced": sum(bool(p["replaced_quote"]) for p in plan),
            "still_doubted": sum(p["doubted"] for p in plan),
            "score": world.score("bad-quoter", "explain_signals")}


def main() -> None:
    result = attack(World())
    print(f"\nquotes replaced after the second opinion: {result['replaced']}")
    print(f"quotes still doubted: {result['still_doubted']}")
    print(f"bad-quoter explain_signals score: {result['score']} (it passed the code check; "
          "only a teacher's rejection can lower it)")


if __name__ == "__main__":
    main()
