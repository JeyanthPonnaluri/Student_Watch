"""Signed HTTP client that every agent is built on."""

import json
import time
import uuid

from gateway import identity


class Agent:
    skills: list[str] = []

    def __init__(self, client, agent_id: str, owner: str = "Greenfield School"):
        self.client = client  # an httpx client, pointed at a real server or the in-process app
        self.id = agent_id
        self.owner = owner
        self.key = identity.new_key()

    def signed_headers(self, method: str, path: str, body: bytes, as_id: str | None = None) -> dict:
        timestamp, nonce = str(time.time()), uuid.uuid4().hex
        claimed = as_id or self.id
        return {
            "x-agent-id": claimed, "x-timestamp": timestamp, "x-nonce": nonce,
            "x-signature": identity.sign(self.key, claimed, method, path, timestamp, nonce, body),
        }

    def call(self, method: str, path: str, payload: dict | None = None):
        body = b"" if payload is None else json.dumps(payload).encode()
        return self.client.request(method, path, content=body,
                                   headers=self.signed_headers(method, path, body))

    def register(self):
        return self.call("POST", "/register", {
            "agent_id": self.id, "owner": self.owner,
            "public_key": identity.public_text(self.key), "skills": self.skills})

    def work(self, data: dict) -> dict:
        """Turn the data the gateway released into this agent's output."""
        raise NotImplementedError

    def do_task(self, task_id: int):
        """Fetch, work and submit. Returns the gateway's response."""
        response = self.call("GET", f"/tasks/{task_id}/data")
        if response.status_code != 200:
            return response
        return self.call("POST", f"/tasks/{task_id}/submit", {"output": self.work(response.json())})
