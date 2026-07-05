"""Suspect-Search domain API — routers mounted always-on.

Importing this package also registers the suspect-search permission catalog (via
..domain.permissions) so the role editor knows the new keys.
"""

from ..domain import permissions as _perms  # noqa: F401 — registers perms on import
from .cameras import router as cameras_router
from .search import router as search_router
from .settings import router as settings_router


def domain_routers():
    """Every suspect-search domain router, for create_base_app(extra_routers=...)."""
    return [cameras_router, search_router, settings_router]


__all__ = ["domain_routers"]
