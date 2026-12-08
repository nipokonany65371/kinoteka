"""Rejestr ważności logowań. W bazie przechowujemy tylko skrót losowego tokenu."""
import hashlib
import secrets
import time

from flask import current_app, request, session
from flask_login import current_user, login_user, logout_user
from sqlalchemy import case, delete, or_, select, update

from .extensions import db
from .models import LoginSession
from .security import log_event, start_admin_session


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _idle_seconds():
    return int(current_app.permanent_session_lifetime.total_seconds())


def start_login(user):
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    db.session.execute(delete(LoginSession).where(or_(
        LoginSession.expires_at <= now, LoginSession.last_seen <= now - _idle_seconds()
    )))
    db.session.add(LoginSession(
        token_hash=_digest(token), user_id=user.id, role=user.role, last_seen=now,
        expires_at=now + 3600 * current_app.config["SESSION_MAX_HOURS"],
    ))
    db.session.commit()
    session.clear()
    login_user(user)
    session.permanent = True
    session["login_token"] = token
    session["audit_ref"] = secrets.token_hex(8)
    if user.is_admin:
        start_admin_session()
    log_event("login_success")


def end_login(event):
    token = session.get("login_token")
    if token:
        db.session.execute(delete(LoginSession).where(LoginSession.token_hash == _digest(token)))
        db.session.commit()
    log_event(event, account_id=session.get("_user_id"))
    logout_user()
    session.clear()


def validate_login():
    if "_user_id" not in session or request.endpoint in {"main.live", "main.health"}:
        return
    token = session.get("login_token")
    if not token or not current_user.is_authenticated:
        end_login("session_revoked")
        return

    now = int(time.time())
    # Warunki są częścią UPDATE. Równoległe żądanie nie odtworzy usuniętej sesji.
    conditions = (
        LoginSession.token_hash == _digest(token),
        LoginSession.user_id == current_user.id,
        LoginSession.role == current_user.role,
        LoginSession.last_seen > now - _idle_seconds(),
        LoginSession.expires_at > now,
    )
    if request.endpoint in {"static", "movies.poster"}:
        valid = db.session.scalar(select(LoginSession.user_id).where(*conditions)) is not None
    else:
        # Zegar żądania, które czekało na blokadę, może być starszy.
        statement = update(LoginSession).where(*conditions).values(
            last_seen=case((LoginSession.last_seen < now, now), else_=LoginSession.last_seen)
        )
        valid = db.session.execute(statement).rowcount == 1
        db.session.commit()
    if not valid:
        end_login("session_expired_or_revoked")
