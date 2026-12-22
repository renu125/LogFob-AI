import os, sys
from pathlib import Path
from datetime import timedelta
from flask import Flask, jsonify
from flask_cors import CORS

# Dual-mode imports.
#  * Package mode  - `gunicorn backend.app:app`, `from backend.app import app`, pytest, scripts/*.py
#                    (__package__ == "backend"): sibling modules are imported relatively.
#  * Top-level mode - Vercel service with root "backend" and entrypoint "app:app" imports this file
#                    as the top-level module `app` (__package__ is empty), so relative imports
#                    would raise "attempted relative import with no known parent package".
if __package__:
    from .config import Config
    from .models import db
    from .database import init_database
    from .routes import register_routes
    from .routes.common import sibling as _sibling, _upload_folder  # used by tests
else:
    _BACKEND_DIR = str(Path(__file__).resolve().parent)
    if _BACKEND_DIR not in sys.path:
        sys.path.insert(0, _BACKEND_DIR)
    from config import Config
    from models import db
    from database import init_database
    from routes import register_routes
    from routes.common import sibling as _sibling, _upload_folder  # used by tests

def create_app(test_config=None):
    frontend_dist = (Path(__file__).resolve().parent.parent / "frontend" / "dist").resolve()
    app = Flask(__name__, static_folder=str(frontend_dist), static_url_path="")
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    CORS(app, origins=app.config["CORS_ORIGINS"], supports_credentials=True)

    app.config.setdefault("SESSION_COOKIE_HTTPONLY", True)
    app.config.setdefault("SESSION_COOKIE_SAMESITE", "Lax")
    app.config.setdefault("SESSION_COOKIE_SECURE", False)
    app.config.setdefault("PERMANENT_SESSION_LIFETIME", timedelta(hours=12))
    db.init_app(app)

    register_routes(app)
    with app.app_context():
        init_database(db)

    @app.errorhandler(413)
    def too_large(e): return jsonify({"error":"File exceeds the 15 MB upload limit."}),413
    @app.errorhandler(500)
    def internal_error(e):
        db.session.rollback()
        return jsonify({"error":"An internal server error occurred. Check the backend logs."}),500
    return app

app=create_app()
if __name__=="__main__":
    app.run(host=os.getenv("HOST","127.0.0.1"),port=int(os.getenv("PORT","5000")),debug=os.getenv("FLASK_DEBUG","false").lower()=="true")
