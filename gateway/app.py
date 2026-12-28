"""Puts the gateway together. Agent routes need a signature; teacher routes need the admin token."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from .agent_routes import agent_routes
from .service import Service
from .store import Store
from .teacher_routes import teacher_routes

DASHBOARD = Path(__file__).resolve().parent.parent / "dashboard" / "index.html"


def create_app(store: Store, admin_token: str, live_agents: bool = False,
               max_agents: int | None = None) -> FastAPI:
    app = FastAPI(title="StudentWatch gateway")
    service = Service(store)
    app.include_router(agent_routes(service, max_agents))
    app.include_router(teacher_routes(service, admin_token, live_agents))

    @app.get("/")
    def dashboard():
        return FileResponse(DASHBOARD)

    return app
