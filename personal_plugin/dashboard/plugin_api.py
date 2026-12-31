"""The dashboard host imports this file as a standalone module, outside the SDK package."""

from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import APIRouter
from hermes_sdk import API_VERSION
from hermes_sdk.services import DashboardServices

if TYPE_CHECKING or __package__:
    from .routes import mount
    from ..proactive.health import health_lamps
else:
    # Give the isolated dashboard module its own package path without mutating sys.path.
    __path__ = [str(Path(__file__).resolve().parents[1])]
    __package__ = __name__
    from .dashboard.routes import mount
    from .proactive.health import health_lamps


class PersonalBackend:
    def build_router(self, dashboard: DashboardServices) -> APIRouter:
        router = APIRouter()

        @router.get("/health")
        def health() -> dict:
            services = dashboard.services
            return {
                "status": "ok",
                "plugin": dashboard.plugin_id,
                "api_version": API_VERSION,
                "process_role": services.process_role,
                "subsystems": ["studio", "memory", "handoff", "connectors", "proactive"],
                "health": health_lamps(services.profile_home, services),
            }

        mount(router, dashboard)
        return router


dashboard_backend = PersonalBackend()
