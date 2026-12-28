"""One agent in its own process. Its private key is created here and never leaves.

    python -m agents.process --role signal-finder --id signal-finder --url http://127.0.0.1:8000

`run_demo.py` starts these; each one only talks to the gateway over HTTP.
"""

import argparse
import os
import time

import httpx

from gateway import policy
from world import ROLES

from . import workflow
from .gemini import GeminiQuoteJudge, GeminiQuotePicker, GeminiWriter
from .workers import Coordinator, QuoteReviewer, ReasonChecker, SupportPlanner

POLL_SECONDS = 0.3
DELIVERY_TIMEOUT = 60  # longer than the slowest model call


STOPPED = ("the network has been stopped", "agent is stopped", "agent is frozen")


class PatientCoordinator(Coordinator):
    """A teacher's stop is a pause, not a failure: wait for it to be lifted, then carry on."""

    waited = 0.0  # seconds spent stopped, which do not count against a delivery

    def call(self, method: str, path: str, payload: dict | None = None):
        parent = os.getppid()
        while stopped(response := super().call(method, path, payload)):
            started = time.time()
            # Ask on a quiet route until the stop is lifted, so the activity log does not fill up.
            while stopped(super().call("GET", "/tasks/open")):
                if os.getppid() != parent:
                    raise SystemExit
                time.sleep(POLL_SECONDS)
            self.waited += time.time() - started
        return response


def stopped(response) -> bool:
    return response.status_code == 403 and response.json().get("detail") in STOPPED


def over_the_network(coordinator: PatientCoordinator, pause: float):
    """Wait for the chosen agent, in its own process, to deliver through the gateway."""

    def deliver(agent_id: str, task_id: int, skill: str) -> tuple[bool, str]:
        deadline = time.time() + DELIVERY_TIMEOUT + pause - coordinator.waited
        while time.time() < deadline + coordinator.waited:
            response = coordinator.call("GET", f"/tasks/{task_id}/steps/{skill}")
            if response.status_code != 200:
                return False, response.json()["detail"]
            step = response.json()
            if step["status"] in ("passed", "failed"):
                return step["status"] == "passed", step["feedback"]
            if step["agent_status"] != "active":
                return False, f"agent is {step['agent_status']}"
            time.sleep(POLL_SECONDS)
        return False, "no answer in time"

    return deliver


def coordinate(coordinator: PatientCoordinator, pause: float) -> None:
    response = coordinator.call("GET", "/tasks/open")
    for task in response.json() if response.status_code == 200 else []:
        state = workflow.run(coordinator, None, task["id"], deliver=over_the_network(coordinator, pause),
                             report=lambda line: print(line, flush=True))
        if state["failed"]:
            coordinator.call("POST", f"/tasks/{task['id']}/give-up")


def work(agent, pause: float) -> None:
    response = agent.call("GET", "/work")
    for job in response.json() if response.status_code == 200 else []:
        data = agent.call("GET", f"/tasks/{job['task_id']}/data")
        if data.status_code != 200:
            continue
        output = agent.work(data.json())
        time.sleep(pause)  # gives a person time to press Stop during a live demo
        submitted = agent.call("POST", f"/tasks/{job['task_id']}/submit", {"output": output})
        if submitted.status_code == 200 and (source := getattr(agent, "source", None)):
            what = {"explain_signals": "quotes chosen", "check_quotes": "quotes reviewed",
                    "plan_support": "support plan written"}[agent.skills[0]]
            print(f"    [{agent.id}] {what} using: {source}", flush=True)


def create(role: str, agent_id: str, owner: str, url: str, key: str | None):
    """A registered agent with its own signing key. `key` is for the model, if this role uses it."""
    kind = PatientCoordinator if role == "coordinator" else ROLES[role]
    agent = kind(httpx.Client(base_url=url, timeout=30), agent_id, owner=owner)
    if key:
        if isinstance(agent, SupportPlanner):
            agent.writer = GeminiWriter(key)
        if isinstance(agent, ReasonChecker):
            agent.picker = GeminiQuotePicker(key)
        if isinstance(agent, QuoteReviewer):
            agent.judge = GeminiQuoteJudge(key)
    agent.register().raise_for_status()
    return agent


def run(agent, pause: float, keep_going=lambda: True) -> None:
    """Ask the gateway for work, do it, repeat."""
    step = coordinate if policy.SKILLS[0] in agent.skills else work
    while keep_going():
        try:
            step(agent, pause)
        except httpx.HTTPError:
            pass  # the gateway is busy or restarting
        except KeyboardInterrupt:
            break
        except Exception as error:  # one bad job must not take the agent off the network
            print(f"    [{agent.id}] failed: {type(error).__name__}", flush=True)
        time.sleep(POLL_SECONDS)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", choices=ROLES, required=True)
    parser.add_argument("--id", required=True)
    parser.add_argument("--owner", default="Greenfield School")
    parser.add_argument("--url", required=True)
    parser.add_argument("--pause", type=float, default=0)
    args = parser.parse_args()

    # The launcher passes the model key only to the agents that use it.
    agent = create(args.role, args.id, args.owner, args.url, os.environ.get("GEMINI_API_KEY"))
    launcher = os.getppid()
    run(agent, args.pause, lambda: os.getppid() == launcher)  # stop if the launcher has gone


if __name__ == "__main__":
    main()
