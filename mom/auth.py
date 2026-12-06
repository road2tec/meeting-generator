import re
import time
from urllib.parse import urlparse

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db, login_manager
from .models import User

bp = Blueprint("auth", __name__)
_fails = {}          # (ip, email) -> [timestamps]   simple brute-force throttle
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@login_manager.user_loader
def load_user(uid):
    return db.session.get(User, int(uid))


@login_manager.unauthorized_handler
def unauthorized():
    if request.path.startswith("/api/"):
        return {"error": "Login required"}, 401
    return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))


def _blocked(key):
    now = time.time()
    _fails[key] = [t for t in _fails.get(key, []) if now - t < 600]
    return len(_fails[key]) >= 5


def _safe_next(target):
    if target and not urlparse(target).netloc and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("views.dashboard")


@bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("views.dashboard"))
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        pw = request.form.get("password", "")
        err = None
        if not name:
            err = "Please enter your name."
        elif not EMAIL.match(email):
            err = "Enter a valid e-mail address."
        elif len(pw) < 8 or pw.isdigit() or pw.isalpha():
            err = "Password must be at least 8 characters and mix letters with numbers or symbols."
        elif pw != request.form.get("confirm", ""):
            err = "Passwords do not match."
        elif User.query.filter_by(email=email).first():
            err = "An account with this e-mail already exists."
        if err:
            flash(err, "error")
            return render_template("register.html", name=name, email=email), 400
        u = User(name=name[:120], email=email, password_hash=generate_password_hash(pw))
        db.session.add(u)
        db.session.commit()
        login_user(u)
        return redirect(url_for("views.dashboard"))
    return render_template("register.html")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("views.dashboard"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        key = (request.remote_addr, email)
        if _blocked(key):
            flash("Too many failed attempts. Try again in a few minutes.", "error")
            return render_template("login.html", email=email), 429
        u = User.query.filter_by(email=email).first()
        if u and check_password_hash(u.password_hash, request.form.get("password", "")):
            _fails.pop(key, None)
            login_user(u, remember=bool(request.form.get("remember")))
            return redirect(_safe_next(request.args.get("next")))
        _fails.setdefault(key, []).append(time.time())
        flash("Invalid e-mail or password.", "error")
        return render_template("login.html", email=email), 401
    return render_template("login.html")


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    return redirect(url_for("auth.login"))
