"""The real thing: separate agent processes completing a task over HTTP."""

import time

import httpx

import network
from gateway.store import Store
from world import ROSTER


def test_agents_in_separate_processes_complete_the_task(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    store, token = Store(), "test-token"
    url = network.serve(store, token, network.free_port())
    processes = network.start_agents(store, token, url)
    try:
        assert len({p.pid for p in processes}) == len(ROSTER)
        with httpx.Client(base_url=url, headers={"x-admin-token": token}) as teacher:
            teacher.post("/admin/agents/signal-finder/stop")
            teacher.post("/admin/tasks", json={})
            deadline = time.time() + 40
            while (task := teacher.get("/admin/state").json()["tasks"][0])["status"] == "open":
                assert time.time() < deadline, task["steps"]
                time.sleep(0.2)
        assert task["status"] == "awaiting_teacher" and len(task["plan"]) == 5
        assert task["steps"][0]["agent_id"] == "signal-finder-2"  # discovery skipped the stopped one
    finally:
        for process in processes:
            process.terminate()


def test_agent_processes_are_not_handed_the_schools_secrets(monkeypatch):
    monkeypatch.setenv("SUPABASE_DB_URL", "made-up-database")
    monkeypatch.setenv("GEMINI_API_KEY", "made-up-key")
    for role, *_ in ROSTER:
        environment = network.agent_environment(role)
        assert "SUPABASE_DB_URL" not in environment
        assert ("GEMINI_API_KEY" in environment) == (role in ("reason-checker", "support-planner"))
