"""Suspect-Search domain API — routers mounted always-on (not license-gated).

Importing this package also registers the suspect-search permission catalog (via
..domain.permissions) so the role editor knows the new keys. Everything in this
scenario is CORE (cameras, search, live) — there are no license-gated modules.
"""

from ..domain import permissions as _perms  # noqa: F401 — registers perms on import
from . import cameras, dashboard, live, search
from ..frs_events.api import frs_router, ingest_router  # FRS events: gateway ingest + card grid
from ..frs_events.eocortex_api import router as eocortex_router  # Eocortex servers config + logs


def domain_routers():
    """CORE (always-on) suspect-search routers for create_base_app(extra_routers=...)."""
    return [cameras.router, search.router, live.router, dashboard.router, ingest_router, frs_router, eocortex_router]


__all__ = ["domain_routers"]
