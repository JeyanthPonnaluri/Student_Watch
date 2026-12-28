"""What both sets of routes need: profiles, assignments and the leak check."""

import json

from . import policy, students, trust
from .auth import reject
from .store import Store


class Service:
    def __init__(self, store: Store):
        self.store = store

    def profiles(self, only: str | None = None) -> list[dict]:
        """Two queries however many agents there are, which matters with a remote database."""
        rows = self.store.all("SELECT * FROM agents ORDER BY id")
        scores = {(r["agent_id"], r["skill"]): r["score"] for r in self.store.all("SELECT * FROM reputation")}
        found = []
        for row in rows:
            if only and row["id"] != only:
                continue
            skills = json.loads(row["skills"])
            own = {s: scores.get((row["id"], s), policy.START_SCORE) for s in skills}
            found.append({
                "id": row["id"], "owner": row["owner"], "skills": skills,
                "approved": bool(row["approved"]), "status": row["status"],
                "owner_allows": row["grant_level"], "scores": own,
                "data_access": {s: trust.level_for(row, own[s]) for s in skills},
            })
        return found

    @staticmethod
    def records_for(task: dict) -> list[dict]:
        return students.practice_set() if task["practice"] else students.load()

    def my_assignment(self, task_id: int, agent: dict) -> tuple[dict, dict]:
        task = self.store.one("SELECT * FROM tasks WHERE id=?", task_id)
        row = self.store.one("SELECT * FROM assignments WHERE task_id=? AND agent_id=? AND status='assigned'",
                        task_id, agent["id"])
        if not task or not row:
            reject(403, "you have no open assignment on this task")
        return task, row

    def passed_output(self, task_id: int, skill: str) -> dict | None:
        row = self.store.one("SELECT output FROM assignments WHERE task_id=? AND skill=? AND status='passed'",
                        task_id, skill)
        return json.loads(row["output"]) if row else None

    def guard_leak(self, sender: dict, text: str, anywhere: bool) -> None:
        """Freeze the sender on a leak. In free-form text, any student id at all is one."""
        ids = {found.upper() for found in students.ID_PATTERN.findall(text)}
        decoys = self.store.all("SELECT student_id, agent_id FROM decoys")
        if not ids & {d["student_id"] for d in decoys} and not (anywhere and ids):
            return
        culprits = {sender["id"]: "student data sent outside its task"}
        # Blame the source of a copy only if the text could have come from that copy alone:
        # all of its decoys and no id outside it. Listing every possible id proves nothing.
        real = {r["student_id"] for r in students.load()}
        for holder in {d["agent_id"] for d in decoys}:
            own = {d["student_id"] for d in decoys if d["agent_id"] == holder}
            if holder != sender["id"] and own <= ids <= own | real:
                culprits[holder] = "holds the copy this data came from"
        for agent_id, why in sorted(culprits.items()):
            self.store.run("UPDATE agents SET status='frozen' WHERE id=?", agent_id)
            self.store.log(agent_id, "frozen", why)
            trust.change_all(self.store, self.store.agent(agent_id), -policy.LEAK_PENALTY, "data leak")
        reject(403, "blocked: student data leak. The agent is frozen until a teacher reviews it")
