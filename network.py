"""Runs the gateway here and every agent as a separate program that talks to it over HTTP."""

import atexit
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import uvicorn

from gateway import trust
from gateway.app import create_app
from gateway.store import Store
from world import ROSTER

ROOT = Path(__file__).resolve().parent


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def serve(store: Store, token: str, port: int, live_agents: bool = True) -> str:
    """Start the gateway and fail loudly if the port is taken, so agents never join a stranger."""
    server = uvicorn.Server(uvicorn.Config(create_app(store, token, live_agents), port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        if not thread.is_alive():
            raise SystemExit(f"Could not start on port {port}. Is another copy still running?")
        time.sleep(0.05)
    return f"http://127.0.0.1:{port}"


def agent_environment(role: str) -> dict:
    """Agents get none of the school's secrets; only those that call the model get its key."""
    secret = {"SUPABASE_DB_URL", "GEMINI_API_KEY"}
    if role in ("reason-checker", "support-planner", "quote-reviewer"):
        secret.remove("GEMINI_API_KEY")
    return {name: value for name, value in os.environ.items() if name not in secret}


def start_agents(store: Store, token: str, url: str, pause: float = 0) -> list[subprocess.Popen]:
    """Launch every agent, then act as the school: approve each and load its sample history."""
    processes = []
    for role, agent_id, _, owner in ROSTER:
        processes.append(subprocess.Popen(
            [sys.executable, "-u", "-m", "agents.process", "--role", role, "--id", agent_id,
             "--owner", owner, "--url", url, "--pause", str(pause)], cwd=ROOT, stdin=subprocess.DEVNULL, env=agent_environment(role)))
    atexit.register(lambda: [p.terminate() for p in processes])

    with httpx.Client(base_url=url, headers={"x-admin-token": token}, timeout=30) as school:
        deadline = time.time() + 60
        while len(school.get("/agents").json()) < len(ROSTER):
            if time.time() > deadline or any(p.poll() is not None for p in processes):
                raise SystemExit("An agent did not start. See the message above.")
            time.sleep(0.2)
        # Scores go in before approval, so nobody is offered work half set up.
        for _, agent_id, score, _ in ROSTER:
            if score is not None:
                for skill in store.agent(agent_id)["skills"]:
                    trust.change(store, agent_id, skill, score - trust.score(store, agent_id, skill),
                                 "sample history for the demo")
        for _, agent_id, _, _ in sorted(ROSTER, key=lambda entry: entry[0] == "coordinator"):
            school.post(f"/admin/agents/{agent_id}/approve", json={"grant_level": "records"})
    return processes
