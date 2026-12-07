from flask import Blueprint, flash, redirect, render_template, url_for
from flask_login import current_user
from sqlalchemy import delete, select

from .extensions import db
from .login_sessions import end_login
from .models import LoginSession, User
from .security import log_event

# Prefiks (/panel-<token>) nadaje create_app, a dostęp pilnuje admin_area_gate (bez niego 404).
bp = Blueprint("admin", __name__)


@bp.route("/", strict_slashes=False)
def index():
    users = db.session.scalars(select(User).order_by(User.created_at)).all()
    return render_template("admin/index.html", users=users)


@bp.post("/users/<int:user_id>/toggle-active")
def toggle_active(user_id):
    user = db.get_or_404(User, user_id)
    if user.id == current_user.id:
        flash("Nie możesz zablokować samego siebie.")
    else:
        user.is_active = not user.is_active
        if not user.is_active:
            db.session.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
        db.session.commit()
        log_event("user_blocked" if not user.is_active else "user_unblocked", target=user.username)
        flash(f"Konto {user.username} {'odblokowane' if user.is_active else 'zablokowane'}.")
    return redirect(url_for("admin.index"))


@bp.post("/logout")
def logout():
    end_login("admin_logout")
    flash("Wylogowano z panelu.")
    return redirect(url_for("movies.index"))
