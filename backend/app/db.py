import os
import shutil
import time
from pathlib import Path
from uuid import uuid4

from sqlalchemy import (JSON, Boolean, Float, ForeignKey, Integer, String, Text,
                        UniqueConstraint, create_engine, event, func, select, update)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

ROOT = Path(os.getenv("CHORDLAB_DATA", "./data")).resolve()
ROOT.mkdir(exist_ok=True, parents=True)
for name in ("uploads", "audio", "playback", "inference", "exports", "models", "stems"):
    (ROOT / name).mkdir(exist_ok=True)
URL = os.getenv("DATABASE_URL") or "sqlite:///" + (ROOT / "chordlab.db").as_posix()
engine = create_engine(URL, pool_pre_ping=True)
PUBLIC_ORIGIN = os.getenv("CHORDLAB_ORIGIN", "http://127.0.0.1:5173").rstrip("/")
SECURE_COOKIE = PUBLIC_ORIGIN.startswith("https://")
MB = 1024 * 1024
CHUNK = 4 * MB
DEFAULT_MAX_BYTES = int(os.getenv("CHORDLAB_MAX_MB", "500")) * MB
DEFAULT_MAX_SECONDS = int(os.getenv("CHORDLAB_MAX_SECONDS", "1800"))
DEFAULT_QUOTA = int(os.getenv("CHORDLAB_QUOTA_MB", "2048")) * MB
MIN_FREE = int(os.getenv("CHORDLAB_MIN_FREE_MB", "512")) * MB
PARALLEL_PER_USER = int(os.getenv("CHORDLAB_ACTIVE_JOBS_PER_USER", "3"))
GUEST_PASSWORD = "!guest"
GUEST_SECONDS = 86400
MAX_GUEST_JOBS = 6
GUEST_STORAGE_BYTES = 512 * MB
GUEST_POOL_BYTES = 2048 * MB


def initialize():
    if URL.startswith("sqlite"):
        with engine.connect() as conn:
            conn.exec_driver_sql("PRAGMA journal_mode=WAL")
    Base.metadata.create_all(engine)
    if engine.dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    with engine.begin() as conn:
        conn.execute(insert(Setting).values([
            {"name": "video_import_lock", "value": 1},
            {"name": "guest_jobs_lock", "value": 1},
        ]).on_conflict_do_nothing())


if URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def configure_sqlite(conn, record):
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=15000")


def uid():
    return uuid4().hex


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password: Mapped[str] = mapped_column(Text)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    retention_days: Mapped[int] = mapped_column(Integer, default=30)

    @property
    def is_guest(self):
        return self.password == GUEST_PASSWORD


class Login(Base):
    __tablename__ = "sessions"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires: Mapped[float] = mapped_column(Float, index=True)


class Invite(Base):
    __tablename__ = "invites"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires: Mapped[float] = mapped_column(Float)


class Upload(Base):
    __tablename__ = "uploads"
    __table_args__ = (UniqueConstraint("owner", "resume"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    resume: Mapped[str] = mapped_column(String(64))
    filename: Mapped[str] = mapped_column(String(255))
    size: Mapped[int] = mapped_column(Integer)
    updated: Mapped[float] = mapped_column(Float, default=time.time)
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    audio_id: Mapped[str | None] = mapped_column(ForeignKey("audio_files.id", ondelete="CASCADE"))


class Audio(Base):
    __tablename__ = "audio_files"
    __table_args__ = (UniqueConstraint("owner", "sha256"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    suffix: Mapped[str] = mapped_column(String(8))
    created: Mapped[float] = mapped_column(Float, default=time.time)


class Job(Base):
    __tablename__ = "analysis_jobs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    audio_id: Mapped[str] = mapped_column(ForeignKey("audio_files.id"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    size: Mapped[int] = mapped_column(Integer)
    options: Mapped[dict] = mapped_column(JSON)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    state: Mapped[str] = mapped_column(String(24), index=True, default="queued")
    stage: Mapped[str] = mapped_column(String(32), default="queued")
    error: Mapped[str | None] = mapped_column(String(64))
    created: Mapped[float] = mapped_column(Float, default=time.time)
    updated: Mapped[float] = mapped_column(Float, default=time.time)
    lease: Mapped[str | None] = mapped_column(String(32))
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    cancel: Mapped[bool] = mapped_column(Boolean, default=False)


class Result(Base):
    __tablename__ = "analysis_results"
    id: Mapped[str] = mapped_column(ForeignKey("analysis_jobs.id", ondelete="CASCADE"), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)


class Revision(Base):
    __tablename__ = "edit_revisions"
    __table_args__ = (UniqueConstraint("job_id", "kind", "sequence"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    job_id: Mapped[str] = mapped_column(ForeignKey("analysis_jobs.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    sequence: Mapped[int] = mapped_column(Integer)
    payload: Mapped[list | None] = mapped_column(JSON)
    created: Mapped[float] = mapped_column(Float, default=time.time)


class MediaImport(Base):
    __tablename__ = "video_imports"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(1024))
    provider: Mapped[str] = mapped_column(String(20))
    state: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    options: Mapped[dict] = mapped_column(JSON)
    publish: Mapped[bool] = mapped_column(Boolean, default=True)
    lease: Mapped[str | None] = mapped_column(String(32))
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(48))
    audio_id: Mapped[str | None] = mapped_column(ForeignKey("audio_files.id", ondelete="SET NULL"), index=True)
    job_id: Mapped[str | None] = mapped_column(ForeignKey("analysis_jobs.id", ondelete="SET NULL"), unique=True)
    created: Mapped[float] = mapped_column(Float, default=time.time)
    updated: Mapped[float] = mapped_column(Float, default=time.time)
    expires: Mapped[float | None] = mapped_column(Float, index=True)
    expired: Mapped[bool] = mapped_column(Boolean, default=False)


class PublishedTrack(Base):
    __tablename__ = "public_tracks"
    job_id: Mapped[str] = mapped_column(ForeignKey("analysis_jobs.id", ondelete="CASCADE"), primary_key=True)
    title: Mapped[str] = mapped_column(String(140))
    provider: Mapped[str] = mapped_column(String(20))
    url: Mapped[str | None] = mapped_column(String(1024))


class PublishedReport(Base):
    __tablename__ = "public_reports"
    job_id: Mapped[str] = mapped_column(ForeignKey("public_tracks.job_id", ondelete="CASCADE"), primary_key=True)


class Export(Base):
    __tablename__ = "exports"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    job_id: Mapped[str] = mapped_column(ForeignKey("analysis_jobs.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    expires: Mapped[float] = mapped_column(Float, index=True)


class Setting(Base):
    __tablename__ = "system_settings"
    name: Mapped[str] = mapped_column(String(32), primary_key=True)
    value: Mapped[int] = mapped_column(Integer)


class Limit(Base):
    __tablename__ = "request_limits"
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    count: Mapped[int] = mapped_column(Integer)
    reset: Mapped[int] = mapped_column(Integer, index=True)


def lock_owner(db: Session, owner: str):
    # A write row lock serializes quota, deduplication and lifecycle updates by owner.
    db.execute(update(User).where(User.id == owner).values(retention_days=User.retention_days))


def limit_value(db, name, default):
    row = db.get(Setting, name)
    return row.value if row else default


def stored_bytes(db, owner):
    size = db.scalar(select(func.sum(Audio.size)).where(Audio.owner == owner)) or 0
    for job_id in db.scalars(select(Job.id).where(Job.owner == owner, Job.state == "complete")):
        for path in (ROOT / "stems").glob(job_id + "-*.m4a"):
            try:
                size += path.stat().st_size
            except FileNotFoundError:
                pass
    return size


def low_disk():
    return shutil.disk_usage(ROOT).free < MIN_FREE
