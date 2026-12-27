"""API v1: las subidas por partes de los archivos grandes: las mismas vistas que ``/api/uploads`` (la del
navegador, ``web/api/uploads.py``), con su dirección en la API versionada.

    POST   /api/v1/uploads                          empezar una subida por partes ({name, size, address, path})
    GET    /api/v1/uploads/{upload_id}              cuánto ha llegado (para reanudar)
    PUT    /api/v1/uploads/{upload_id}              enviar una parte (desde ``?offset=N``)
    DELETE /api/v1/uploads/{upload_id}              cancelarla
    POST   /api/v1/uploads/{upload_id}/complete     terminarla (las vistas de web/api/uploads.py)
"""
from __future__ import annotations
from .. import uploads
from .common import bp


# Las mismas vistas que /api/uploads (las usa el navegador), con su dirección en la API versionada
bp.add_url_rule("/uploads", "uploads_start", uploads.init, methods=["POST"])
bp.add_url_rule("/uploads/<upload_id>", "uploads_status", uploads.status, methods=["GET"])
bp.add_url_rule("/uploads/<upload_id>", "uploads_chunk", uploads.put_chunk, methods=["PUT"])
bp.add_url_rule("/uploads/<upload_id>", "uploads_discard", uploads.discard, methods=["DELETE"])
bp.add_url_rule("/uploads/<upload_id>/complete", "uploads_complete", uploads.complete, methods=["POST"])
