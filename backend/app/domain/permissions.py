"""Suspect Search domain permissions — registered into the shared catalog at import time.

Feature/scenario code declares its own permission keys so they appear in the role
editor and can gate routes. Imported by app/api so registration happens on startup.
"""

from __future__ import annotations

from edge.auth import PERMISSIONS, Permission


class ScenarioPerm:
    """Suspect Search permission keys. Extended per feature."""

    READ = "suspect.read"
    MANAGE = "suspect.manage"


PERMISSIONS.register(
    Permission(ScenarioPerm.READ, "View Suspect Search", "Suspect Search"),
    Permission(ScenarioPerm.MANAGE, "Manage Suspect Search", "Suspect Search"),
)
