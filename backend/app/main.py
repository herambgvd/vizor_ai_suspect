"""neubit.ai Suspect Search backend — the edge platform base + (later) suspect feature modules.

Run:   uvicorn app.main:app --reload
Docker: see ../docker-compose.yml (migrations run first).

For now this is the pure edge base (auth / branding / license / messaging / reports /
system / audit / realtime) so the shared EDGE UI works out of the box. The suspect
domain + feature modules get registered in app/registry.py and app/api as they are built.
"""

from contextlib import asynccontextmanager

from edge.app import create_base_app
from edge.auth.service import AuthService
from edge.core.config import get_settings
from edge.core.logging import get_logger
from edge.db.base import get_sessionmaker

from .registry import build_registry

log = get_logger("suspect")


@asynccontextmanager
async def lifespan(app):
    settings = get_settings()
    if settings.bootstrap_admin_email and settings.bootstrap_admin_password:
        async with get_sessionmaker()() as db:
            created = await AuthService(db).ensure_admin(
                settings.bootstrap_admin_email, settings.bootstrap_admin_password
            )
            if created:
                log.info("bootstrapped first admin: %s", settings.bootstrap_admin_email)
    # Ensure the FRS-events face vector collection exists so Investigate can query
    # it even before the first event is embedded (never break startup on failure).
    try:
        from .frs_events import index as _frs_index

        _frs_index.ensure_collection()
    except Exception as exc:  # noqa: BLE001
        log.warning("frs_events qdrant ensure_collection skipped: %s", exc)
    yield


from .api import domain_routers  # noqa: E402 — after lifespan is defined

app = create_base_app(
    build_registry(),
    title="neubit.ai Suspect Search",
    extra_routers=domain_routers(),
    lifespan=lifespan,
)
