import hashlib
import re
import secrets
import time

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from .db import GUEST_SECONDS, Limit, Login, SECURE_COOKIE, User, engine

PASSWORDS = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=1)
TIMING_HASH = PASSWORDS.hash("chordlab-authentication-placeholder")
COOKIE = "__Host-chordlab" if SECURE_COOKIE else "chordlab"
GUEST_COOKIE = "__Host-chordlab-guest" if SECURE_COOKIE else "chordlab-guest"
SESSION_SECONDS = 7 * 86400
USERNAME = re.compile(r"[a-z0-9][a-z0-9._-]{2,63}")


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def fail(code, message):
    raise HTTPException(code, message)


def db_session():
    with Session(engine, expire_on_commit=False) as db:
        yield db


def rate(key, maximum, seconds=60):
    now = int(time.time())
    create = pg_insert if engine.dialect.name == "postgresql" else sqlite_insert
    command = create(Limit).values(key=key, count=1, reset=now + seconds)
    command = command.on_conflict_do_update(
        index_elements=[Limit.key], set_={"count": Limit.count + 1},
        where=(Limit.reset > now) & (Limit.count < maximum),
    ).returning(Limit.count)
    with Session(engine) as db:
        db.execute(delete(Limit).where(Limit.key == key, Limit.reset <= now))
        allowed = db.execute(command).scalar_one_or_none()
        db.commit()
    if allowed is None:
        fail(429, "RATE_LIMIT")


def request_identity(request: Request):
    return request.client.host if request.client else "unknown"


def user_from_token(db, token):
    if not token or len(token) != 43:
        return None
    return db.scalar(select(User).join(Login, Login.owner == User.id)
                     .where(Login.digest == digest(token), Login.expires > time.time()))


def browser_user(db, request):
    account = user_from_token(db, request.cookies.get(COOKIE))
    if account and not account.is_guest:
        return account
    guest = user_from_token(db, request.cookies.get(GUEST_COOKIE))
    return guest if guest and guest.is_guest else None


def current(request: Request) -> User:
    with Session(engine) as db:
        user = browser_user(db, request)
        if user is None:
            fail(401, "AUTH_REQUIRED")
        db.expunge(user)
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        rate("user:" + user.id, 240)
    return user


def admin(user: User = Depends(current)):
    if not user.is_admin:
        fail(403, "ADMIN_REQUIRED")
    return user


def verify_login(db, username, password):
    user = db.scalar(select(User).where(User.username == username.lower()))
    if user and user.is_guest:
        user = None
    try:
        PASSWORDS.verify(user.password if user else TIMING_HASH, password)
    except (VerificationError, InvalidHashError):
        return None
    return user


def login(db, response: Response, user: User, old_token: str | None = None):
    if old_token and len(old_token) == 43:
        db.execute(delete(Login).where(Login.digest == digest(old_token)))
    token = secrets.token_urlsafe(32)
    cookie, ttl = (GUEST_COOKIE, GUEST_SECONDS) if user.is_guest else (COOKIE, SESSION_SECONDS)
    db.add(Login(digest=digest(token), owner=user.id, expires=time.time() + ttl))
    db.commit()
    response.set_cookie(cookie, token, max_age=ttl, secure=SECURE_COOKIE,
                        httponly=True, samesite="strict", path="/")
