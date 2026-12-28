"""The hosted entry point: threads instead of processes, and no strangers joining."""

import time

import httpx

import cloud
import network
from agents.workers import SignalFinder


def test_the_hosted_demo_completes_a_task_and_refuses_new_agents(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    token = "a-test-token-long-enough"
    url = cloud.start(token, network.free_port(), host="127.0.0.1", pause=0)
    with httpx.Client(base_url=url, headers={"x-admin-token": token}) as teacher:
        teacher.post("/admin/tasks", json={})
        deadline = time.time() + 40
        while (task := teacher.get("/admin/state").json()["tasks"][0])["status"] == "open":
            assert time.time() < deadline, task["steps"]
            time.sleep(0.2)
        assert task["status"] == "awaiting_teacher" and len(task["plan"]) == 5
        assert teacher.get("/admin/state").json()["can_ask"]
    with httpx.Client(base_url=url) as stranger:
        refused = SignalFinder(stranger, "stranger").register()
        assert refused.status_code == 403 and "closed" in refused.json()["detail"]
