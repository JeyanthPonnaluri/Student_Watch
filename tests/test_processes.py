"""The real thing: separate agent processes completing a task over HTTP."""

import time

import httpx
import pytest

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
        assert ("GEMINI_API_KEY" in environment) == (role in ("reason-checker", "support-planner", "quote-reviewer"))


@pytest.mark.parametrize("stop, resume", [("network/stop", "network/resume"),
                                          ("agents/coordinator/stop", "agents/coordinator/resume")])
def test_a_task_carries_on_after_a_stop_is_lifted(monkeypatch, stop, resume):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    store, token = Store(), "test-token"
    url = network.serve(store, token, network.free_port())
    processes = network.start_agents(store, token, url, pause=1)
    try:
        with httpx.Client(base_url=url, headers={"x-admin-token": token}) as teacher:
            def task():
                return teacher.get("/admin/state").json()["tasks"][0]

            def wait_for(condition, seconds=40):
                deadline = time.time() + seconds
                while not condition(task()):
                    assert time.time() < deadline, task()
                    time.sleep(0.1)

            teacher.post("/admin/tasks", json={})
            wait_for(lambda t: t["steps"])
            teacher.post(f"/admin/{stop}")
            time.sleep(3)  # long enough for the agent to finish and, on a network stop, be refused
            assert task()["status"] == "open"
            teacher.post(f"/admin/{resume}")
            wait_for(lambda t: t["status"] != "open")
            assert task()["status"] == "awaiting_teacher"
        refusals = store.all("SELECT id FROM log WHERE actor='coordinator' AND action='rejected'")
        assert len(refusals) <= 2  # waiting must not flood the activity log
    finally:
        for process in processes:
            process.terminate()
