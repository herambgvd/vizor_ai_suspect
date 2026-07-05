"""Suspect-Search domain permissions — registered into the shared catalog at import time."""

from __future__ import annotations

from edge.auth import PERMISSIONS, Permission


class SuspectPerm:
    """Suspect-Search permission keys."""

    SEARCH = "suspect.search"
    CAMERA_READ = "suspect.camera.read"
    CAMERA_MANAGE = "suspect.camera.manage"
    SETTINGS_MANAGE = "suspect.settings.manage"


PERMISSIONS.register(
    Permission(SuspectPerm.SEARCH, "Run suspect archive search + indexing", "Suspect · Search"),
    Permission(SuspectPerm.CAMERA_READ, "View cameras / live", "Suspect · Cameras"),
    Permission(SuspectPerm.CAMERA_MANAGE, "Add / edit / delete cameras", "Suspect · Cameras"),
    Permission(SuspectPerm.SETTINGS_MANAGE, "Manage suspect-search settings", "Suspect · Settings"),
)
