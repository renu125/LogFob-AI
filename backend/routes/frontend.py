from pathlib import Path
from flask import Blueprint, send_from_directory, current_app
from .common import error

bp = Blueprint("frontend", __name__)

@bp.get("/")
def frontend_index():
    return send_from_directory(current_app.static_folder, "index.html")

@bp.get("/<path:frontend_path>")
def frontend_files(frontend_path):
    if frontend_path.startswith("api/"):
        return error("API endpoint not found.",404)
    candidate = (Path(current_app.static_folder) / frontend_path).resolve()
    if candidate.is_file() and Path(current_app.static_folder) in candidate.parents:
        return send_from_directory(current_app.static_folder, frontend_path)
    return send_from_directory(current_app.static_folder, "index.html")
