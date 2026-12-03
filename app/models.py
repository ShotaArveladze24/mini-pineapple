from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _now() -> datetime:
    from .services import now

    return now()


class BabyProfile(Base):
    __tablename__ = "baby_profile"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), default="Baby")
    birth_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    sex: Mapped[str] = mapped_column(String(10), default="")


class Measurement(Base):
    __tablename__ = "measurement"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    measured_on: Mapped[date] = mapped_column(Date, index=True)
    weight_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    height_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    head_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")


class Event(Base):
    """Appointment (meeting / visit) or deadline, medical or bureaucratic."""

    __tablename__ = "event"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20), default="appointment")  # appointment | deadline
    category: Mapped[str] = mapped_column(String(20), default="other")  # medical | bureaucratic | other
    starts_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    location: Mapped[str] = mapped_column(String(200), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    remind_minutes_before: Mapped[int] = mapped_column(Integer, default=1440)
    reminded: Mapped[bool] = mapped_column(Boolean, default=False)
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Playlist(Base):
    __tablename__ = "playlist"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    videos: Mapped[list["Video"]] = relationship(
        back_populates="playlist", cascade="all, delete-orphan", order_by="Video.position"
    )


class Video(Base):
    __tablename__ = "video"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    playlist_id: Mapped[int] = mapped_column(ForeignKey("playlist.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(500))
    title: Mapped[str] = mapped_column(String(300), default="")
    source: Mapped[str] = mapped_column(String(20), default="other")
    notes: Mapped[str] = mapped_column(Text, default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    added_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    playlist: Mapped[Playlist] = relationship(back_populates="videos")


class KnowledgeRepo(Base):
    __tablename__ = "knowledge_repo"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")
    articles: Mapped[list["Article"]] = relationship(
        back_populates="repo", cascade="all, delete-orphan", order_by="Article.title"
    )


class Article(Base):
    __tablename__ = "article"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    repo_id: Mapped[int] = mapped_column(ForeignKey("knowledge_repo.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[str] = mapped_column(String(300), default="")
    source_url: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    repo: Mapped[KnowledgeRepo] = relationship(back_populates="articles")


class Photo(Base):
    __tablename__ = "photo"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    filename: Mapped[str] = mapped_column(String(300))  # relative to photo_dir
    thumb_filename: Mapped[str] = mapped_column(String(300), default="")  # relative to thumb_dir
    caption: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(20), default="web")  # web | telegram
    telegram_unique_id: Mapped[str] = mapped_column(String(100), default="", index=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)


class VaccineDose(Base):
    """One planned or given vaccine dose (from the national schedule or added manually)."""

    __tablename__ = "vaccine_dose"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    schedule_key: Mapped[str] = mapped_column(String(50), default="", index=True)  # "" = custom entry
    vaccine: Mapped[str] = mapped_column(String(50))  # short code, e.g. DTPa-IPV-Hib-HBV
    name: Mapped[str] = mapped_column(String(200))  # human-readable
    dose_label: Mapped[str] = mapped_column(String(50), default="")
    category: Mapped[str] = mapped_column(String(20), default="custom")  # basic | complementary | passive | custom
    age_label: Mapped[str] = mapped_column(String(50), default="")
    due_date: Mapped[date] = mapped_column(Date, index=True)
    window_end: Mapped[date | None] = mapped_column(Date, nullable=True)  # last recommended day
    due_manual: Mapped[bool] = mapped_column(Boolean, default=False)  # don't recalculate from birth date
    given_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    skipped: Mapped[bool] = mapped_column(Boolean, default=False)
    product: Mapped[str] = mapped_column(String(100), default="")
    lot: Mapped[str] = mapped_column(String(50), default="")
    given_by: Mapped[str] = mapped_column(String(100), default="")
    notes: Mapped[str] = mapped_column(Text, default="")  # personal notes
    guidance: Mapped[str] = mapped_column(Text, default="")  # schedule notes (age limits etc.)
    reminded: Mapped[bool] = mapped_column(Boolean, default=False)
    sort: Mapped[int] = mapped_column(Integer, default=0)


class TelegramChat(Base):
    __tablename__ = "telegram_chat"
    chat_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class KV(Base):
    __tablename__ = "kv"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
