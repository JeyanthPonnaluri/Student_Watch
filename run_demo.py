"""Three agents complete one task, each agent in its own process.

python run_demo.py           run once in the terminal
python run_demo.py --serve   also open a dashboard at http://127.0.0.1:8000
"""

import argparse
import os
import secrets
import time

import httpx

import network
from agents import workflow
from agents.gemini import GeminiQuoteJudge, GeminiQuotePicker, GeminiWriter
from gateway.store import Store
from world import World


def load_env(path: str = ".env") -> None:
    """Read KEY=value lines from a local, git-ignored file."""
    if os.path.exists(path):
        with open(path) as handle:
            for line in handle:
                name, found, value = line.strip().partition("=")
                if found and not name.startswith("#"):
                    os.environ.setdefault(name, value.strip().strip("\"'"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve", action="store_true", help="keep a dashboard running")
    parser.add_argument("--port", type=int, default=8000, help="dashboard port, if 8000 is busy")
    parser.add_argument("--pause", type=float, default=0, help="seconds each agent waits before delivering")
    parser.add_argument("--one-process", action="store_true", help="run every agent inside this program")
    parser.add_argument("--supabase", action="store_true",
                        help="store in Supabase (SUPABASE_DB_URL), one process; clears this project's tables first")
    args = parser.parse_args()

    load_env()
    store = Store()
    if args.supabase:
        from gateway.postgres import PostgresStore  # the driver is only needed for this option

        url = os.environ.get("SUPABASE_DB_URL")
        if not url:
            parser.error("put SUPABASE_DB_URL in .env first")
        store = PostgresStore(url, fresh=True)
    # Polling by eight processes is too slow for a database this far away.
    one_process = args.one_process or args.supabase

    token = secrets.token_urlsafe(16)
    world = World(store=store, admin_token=token) if one_process else None
    url = network.serve(store, token, args.port if args.serve else network.free_port(),
                        live_agents=not one_process)
    if not one_process:
        processes = network.start_agents(store, token, url, pause=args.pause)
        print(f"{len(store.all('SELECT id FROM agents'))} agents are running, each in its own process.")
    if args.serve:
        print(f"Open the dashboard: {url}/#token={token}\nAdmin token: {token}\n")
        if args.pause:
            input("Sign in on the dashboard, then press Enter to start the agents...")

    with httpx.Client(base_url=url, headers={"x-admin-token": token}, timeout=30) as teacher:
        task_id = teacher.post("/admin/tasks", json={}).json()["task_id"]
    print(f"Task {task_id}: who may need support this month?", flush=True)

    if one_process:
        if key := os.environ.get("GEMINI_API_KEY"):
            world.planner.writer = GeminiWriter(key)
            world.explainer.picker = GeminiQuotePicker(key)
            for name in ("quote-reviewer", "quote-reviewer-2"):
                world.workers[name].judge = GeminiQuoteJudge(key)
        workflow.run(world.coordinator, world.workers, task_id, pause=args.pause)
        print(f"Quotes chosen using: {world.explainer.source}")
        print(f"Support plan written using: {world.planner.source}")
    else:
        while store.one("SELECT status FROM tasks WHERE id=?", task_id)["status"] == "open":
            if args.serve:
                break  # the dashboard shows progress, and a stopped network leaves the task open
            if any(process.poll() is not None for process in processes):
                raise SystemExit("An agent process stopped before the task finished.")
            time.sleep(0.3)
    if not args.serve:
        status = store.one("SELECT status FROM tasks WHERE id=?", task_id)["status"]
        print("Waiting for the teacher to approve the plan." if status == "awaiting_teacher"
              else "The task could not be completed.")
        return

    print("Press Ctrl+C to quit.", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
