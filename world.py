"""Builds a fresh network with approved agents. Shared by the demo, the attacks and the tests."""

import secrets

from fastapi.testclient import TestClient

from agents.workers import Coordinator, ReasonChecker, SignalFinder, SupportPlanner
from gateway import trust
from gateway.app import create_app
from gateway.store import Store

# Established agents start with sample history so that they can see student records.
SAMPLE_SCORE = 50
BACKUP_SCORE = 45
BACKUP_OWNER = "Riverside Tutors (made up)"


class World:
    def __init__(self, client=None, store: Store | None = None, admin_token: str | None = None):
        self.store = store or Store()
        self.token = admin_token or secrets.token_urlsafe(16)
        self.client = client or TestClient(create_app(self.store, self.token))
        self.workers = {}
        self.coordinator = self.add(Coordinator, "coordinator", score=SAMPLE_SCORE)
        self.finder = self.add(SignalFinder, "signal-finder", score=SAMPLE_SCORE)
        self.explainer = self.add(ReasonChecker, "reason-checker", score=SAMPLE_SCORE)
        self.planner = self.add(SupportPlanner, "support-planner", score=SAMPLE_SCORE)
        # A second choice for every job, and a newcomer that has not earned access yet.
        for kind, agent_id in ((SignalFinder, "signal-finder-2"), (ReasonChecker, "reason-checker-2"),
                               (SupportPlanner, "support-planner-2")):
            self.add(kind, agent_id, score=BACKUP_SCORE, owner=BACKUP_OWNER)
        self.add(SignalFinder, "new-finder", owner=BACKUP_OWNER)

    def admin(self, path: str, body: dict | None = None):
        return self.client.post(f"/admin/{path}", json=body or {}, headers={"x-admin-token": self.token})

    def add(self, kind, agent_id: str, score: int | None = None, approve: bool = True, **options):
        """Register an agent, optionally approve it and give it sample history."""
        agent = kind(self.client, agent_id, **options)
        response = agent.register()
        if response.status_code != 200:
            raise RuntimeError(f"could not register {agent_id}: {response.json()['detail']}")
        if approve:
            self.admin(f"agents/{agent_id}/approve", {"grant_level": "records"})
        if score is not None:
            for skill in agent.skills:
                trust.change(self.store, agent_id, skill, score - trust.score(self.store, agent_id, skill),
                             "sample history for the demo")
        self.workers[agent_id] = agent
        return agent

    def new_task(self, question: str = "Who may need support this month?") -> int:
        return self.admin("tasks", {"question": question}).json()["task_id"]

    def score(self, agent_id: str, skill: str) -> int:
        return trust.score(self.store, agent_id, skill)

    def status(self, agent_id: str) -> str:
        return self.store.agent(agent_id)["status"]
