"""Static SPA mounting for main console and lightweight /embed entrypoints."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles


def mount_web_dist(app: FastAPI, web_dist_dir: Path | None) -> None:
    """Mount prebuilt Vite web/dist assets along with / and /embed SPA entry routes."""
    dist = web_dist_dir or (Path(__file__).resolve().parents[3] / "web" / "dist")
    index_file = dist / "index.html"
    if not index_file.exists():
        return
    assets_dir = dist / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="web-assets")

    @app.get("/", include_in_schema=False)
    def serve_spa_index() -> FileResponse:
        return FileResponse(index_file)

    @app.get("/embed", include_in_schema=False)
    def serve_embed_index() -> FileResponse:
        ancestors = os.environ.get("NOEMA_EMBED_FRAME_ANCESTORS", "").strip()
        headers = {"Content-Security-Policy": f"frame-ancestors {ancestors}"} if ancestors else None
        return FileResponse(index_file, headers=headers)

    @app.get("/favicon.ico", include_in_schema=False)
    def serve_favicon() -> Response:
        return Response(status_code=204)
