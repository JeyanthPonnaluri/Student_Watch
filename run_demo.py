"""Three agents complete one task.

python run_demo.py           run once in the terminal
python run_demo.py --serve   also open a dashboard at http://127.0.0.1:8000
"""

import argparse
import os
import threading
import time

import uvicorn

from agents import workflow
from agents.gemini import GeminiQuotePicker, GeminiWriter
from gateway.app import create_app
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
    parser.add_argument("--pause", type=float, default=0, help="seconds before each step")
    parser.add_argument("--supabase", action="store_true",
                        help="store in Supabase (SUPABASE_DB_URL); clears this project's tables first")
    args = parser.parse_args()

    load_env()
    store = None
    if args.supabase:
        from gateway.postgres import PostgresStore  # the driver is only needed for this option

        url = os.environ.get("SUPABASE_DB_URL")
        if not url:
            parser.error("put SUPABASE_DB_URL in .env first")
        store = PostgresStore(url, fresh=True)
    world = World(store=store)
    if key := os.environ.get("GEMINI_API_KEY"):
        world.planner.writer = GeminiWriter(key)
        world.explainer.picker = GeminiQuotePicker(key)
    server = None
    if args.serve:
        app = create_app(world.store, world.token)
        server = threading.Thread(target=uvicorn.run, args=(app,),
                                  kwargs={"port": 8000, "log_level": "warning"}, daemon=True)
        server.start()
        print(f"Open the dashboard: http://127.0.0.1:8000/#token={world.token}\nAdmin token: {world.token}\n")
        if args.pause:
            input("Sign in on the dashboard, then press Enter to start the agents...")

    task_id = world.new_task()
    print(f"Task {task_id}: who may need support this month?")
    state = workflow.run(world.coordinator, world.workers, task_id, pause=args.pause)
    print(f"Quotes chosen using: {world.explainer.source}")
    print(f"Support plan written using: {world.planner.source}")
    print("Waiting for the teacher to approve the plan." if not state["failed"]
          else "The task could not be completed.")

    if server:
        print("Press Ctrl+C to quit.")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
