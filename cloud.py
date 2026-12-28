"""The hosted demo: gateway and agents in one program, small enough for a 512 MB server.

    ADMIN_TOKEN=... PORT=10000 python cloud.py

Open https://<your-address>/#token=<ADMIN_TOKEN>. Data is held in memory, so a restart begins again.
Locally, use run_demo.py, which gives each agent its own process.
"""

import os
import threading

import network
from gateway.store import Store
from run_demo import load_env
from world import ROSTER


def start(token: str, port: int, host: str = "0.0.0.0", pause: float = 2) -> str:
    """Return the address the agents use. Registration closes once our own agents have joined."""
    store = Store()
    url = network.serve(store, token, port, host=host, max_agents=len(ROSTER))
    network.start_threads(store, token, url, pause=pause)  # the pause leaves time to press Stop
    return url


def main() -> None:
    load_env()
    token = os.environ.get("ADMIN_TOKEN", "")
    if len(token) < 16:
        raise SystemExit("set ADMIN_TOKEN to a long random value (16 characters or more)")
    start(token, int(os.environ.get("PORT", "10000")))
    print(f"{len(ROSTER)} agents are ready.", flush=True)
    threading.Event().wait()


if __name__ == "__main__":
    main()
