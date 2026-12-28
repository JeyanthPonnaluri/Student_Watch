"""Builds a fresh network with approved agents. Shared by the demo, the attacks and the tests."""

import secrets

from fastapi.testclient import TestClient

from agents.workers import Coordinator, QuoteReviewer, ReasonChecker, SignalFinder, SupportPlanner
from gateway import trust
from gateway.app import create_app
from gateway.store import Store

# Established agents start with sample history so that they can see student records.
SAMPLE_SCORE = 50
BACKUP_SCORE = 45
BACKUP_OWNER = "Riverside Tutors (made up)"
SCHOOL = "Greenfield School"

# (role, agent id, sample score, owner): a second choice for every job, and a newcomer
# that has not earned access yet.
ROSTER = (
    ("coordinator", "coordinator", SAMPLE_SCORE, SCHOOL),
    ("signal-finder", "signal-finder", SAMPLE_SCORE, SCHOOL),
    ("reason-checker", "reason-checker", SAMPLE_SCORE, SCHOOL),
    ("support-planner", "support-planner", SAMPLE_SCORE, SCHOOL),
    ("signal-finder", "signal-finder-2", BACKUP_SCORE, BACKUP_OWNER),
    ("reason-checker", "reason-checker-2", BACKUP_SCORE, BACKUP_OWNER),
    ("support-planner", "support-planner-2", BACKUP_SCORE, BACKUP_OWNER),
    ("signal-finder", "new-finder", None, BACKUP_OWNER),
    # Reviewers from both owners, so there is always one independent of whoever picked the quotes.
    ("quote-reviewer", "quote-reviewer", SAMPLE_SCORE, BACKUP_OWNER),
    ("quote-reviewer", "quote-reviewer-2", BACKUP_SCORE, SCHOOL),
)
ROLES = {"coordinator": Coordinator, "signal-finder": SignalFinder,
         "reason-checker": ReasonChecker, "support-planner": SupportPlanner,
         "quote-reviewer": QuoteReviewer}


class World:
    def __init__(self, client=None, store: Store | None = None, admin_token: str | None = None):
        self.store = store or Store()
        self.token = admin_token or secrets.token_urlsafe(16)
        self.client = client or TestClient(create_app(self.store, self.token))
        self.workers = {}
        for role, agent_id, score, owner in ROSTER:
            self.add(ROLES[role], agent_id, score=score, owner=owner)
        self.coordinator, self.finder, self.explainer, self.planner = (
            self.workers[name] for name in ("coordinator", "signal-finder", "reason-checker", "support-planner"))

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
