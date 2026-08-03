"""FRS Events — a self-contained feature inside the suspect app.

Receives face-recognition events from the Eocortex gateway (POST /api/v1/ai/event/insert),
stores the cropped face + event, generates its OWN arcface embedding (logic vendored
from the FRS scenario, kept separate so suspect stays independent) and indexes it in
Qdrant for cross-event face search (the Investigate module). Tables are prefixed
``frs_``.
"""
