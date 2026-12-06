import os
import secrets
from datetime import timedelta
from pathlib import Path

from flask import Flask, jsonify, render_template, request

from .extensions import csrf, db, login_manager


def _load_dotenv(path: Path):
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if v.strip():
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def create_app(test_config=None):
    root = Path(__file__).resolve().parent.parent
    _load_dotenv(root / ".env")
    data = Path(os.environ.get("MOM_DATA_DIR", root / "data"))
    (data / "uploads").mkdir(parents=True, exist_ok=True)

    secret = os.environ.get("SECRET_KEY")
    if not secret:                       # persist a random key so sessions survive restarts
        kf = data / "secret.key"
        if not kf.exists():
            kf.write_text(secrets.token_hex(32))
        secret = kf.read_text().strip()

    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=secret,
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{(data / 'mom.db').as_posix()}",
        UPLOAD_DIR=str(data / "uploads"),
        MAX_CONTENT_LENGTH=int(os.environ.get("MAX_UPLOAD_MB", 500)) * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(days=7),
        REMEMBER_COOKIE_HTTPONLY=True,
    )
    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"

    from . import models  # noqa
    from .auth import bp as auth_bp
    from .views import bp as views_bp
    from .api import bp as api_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(views_bp)
    app.register_blueprint(api_bp)

    with app.app_context():
        db.create_all()
        # recover meetings left mid-processing by a restart
        for m in models.Meeting.query.filter(models.Meeting.status.in_(["queued", "transcribing", "analyzing"])).all():
            m.status, m.error = "failed", "Processing was interrupted by a server restart. Delete and re-upload."
        db.session.commit()

    @app.after_request
    def headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        if request.path.startswith(("/api/", "/meetings/")):
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    @app.errorhandler(404)
    def nf(e):
        if request.path.startswith("/api/"):
            return jsonify(error="Not found"), 404
        return render_template("error.html", code=404, msg="Page not found"), 404

    @app.errorhandler(413)
    def too_big(e):
        return jsonify(error="File too large"), 413

    @app.errorhandler(400)
    def bad(e):
        if request.path.startswith("/api/"):
            return jsonify(error=getattr(e, "description", "Bad request")), 400
        return render_template("error.html", code=400, msg=getattr(e, "description", "Bad request")), 400

    from .services.reminders import start_scheduler
    if not app.config.get("TESTING"):
        start_scheduler(app)
    return app
