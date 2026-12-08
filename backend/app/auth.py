import hashlib
import re
import secrets
import time

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Cookie, Depends, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from .db import Limit, Login, SECURE_COOKIE, User, engine

PASSWORDS = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=1)
TIMING_HASH = PASSWORDS.hash("chordlab-authentication-placeholder")
COOKIE = "__Host-chordlab" if SECURE_COOKIE else "chordlab"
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


def current(request: Request, session: str | None = Cookie(default=None, alias=COOKIE)) -> User:
    with Session(engine) as db:
        user = user_from_token(db, session)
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
    try:
        PASSWORDS.verify(user.password if user else TIMING_HASH, password)
    except (VerificationError, InvalidHashError):
        return None
    return user


def login(db, response: Response, user: User, old_token: str | None = None):
    if old_token and len(old_token) == 43:
        db.execute(delete(Login).where(Login.digest == digest(old_token)))
    token = secrets.token_urlsafe(32)
    db.add(Login(digest=digest(token), owner=user.id, expires=time.time() + SESSION_SECONDS))
    db.commit()
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, secure=SECURE_COOKIE,
                        httponly=True, samesite="strict", path="/")
