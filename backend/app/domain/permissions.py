"""Suspect-Search domain permissions — registered into the shared catalog at import time.

Mirrors the People-Analytics ``PaPerm`` shape: cameras (read/manage), detections
(read/manage) and feature settings. Imported by app/api so registration happens
on startup and the keys appear in the role editor.
"""

from __future__ import annotations

from edge.auth import PERMISSIONS, Permission


class SusPerm:
    """Suspect-Search permission keys."""

    # Cameras (video sources) + live monitoring
    CAMERA_READ = "suspect.camera.read"
    CAMERA_MANAGE = "suspect.camera.manage"
    # Detections (indexed sightings) + search
    DETECTION_READ = "suspect.detection.read"
    DETECTION_MANAGE = "suspect.detection.manage"
    # Feature settings
    SETTINGS_MANAGE = "suspect.settings.manage"


PERMISSIONS.register(
    Permission(SusPerm.CAMERA_READ, "View cameras / live monitoring", "Suspect · Cameras"),
    Permission(SusPerm.CAMERA_MANAGE, "Add / edit / delete cameras", "Suspect · Cameras"),
    Permission(SusPerm.DETECTION_READ, "Run search / view detections", "Suspect · Detections"),
    Permission(SusPerm.DETECTION_MANAGE, "Purge detections / manage retention", "Suspect · Detections"),
    Permission(SusPerm.SETTINGS_MANAGE, "Manage Suspect Search settings", "Suspect · Settings"),
)
