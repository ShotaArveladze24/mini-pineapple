from datetime import date, datetime, timedelta

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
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
    all_day: Mapped[bool] = mapped_column(Boolean, default=False)  # shown without a time (imported all-day events)
    source: Mapped[str] = mapped_column(String(20), default="")  # "" = added here, "gcal" = Google Calendar
    external_id: Mapped[str] = mapped_column(String(300), default="")  # calendar feed + event id / to-do task uid
    doctor_id: Mapped[int | None] = mapped_column(ForeignKey("doctor.id", ondelete="SET NULL"), nullable=True, index=True)
    outcome: Mapped[str] = mapped_column(Text, default="")  # visits: what the doctor said
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    doctor: Mapped["Doctor | None"] = relationship(back_populates="visits")

    @property
    def remind_at(self) -> datetime:
        return self.starts_at - timedelta(minutes=self.remind_minutes_before)


class Doctor(Base):
    """A doctor (or clinic) with contacts; visits are calendar appointments linked to it."""

    __tablename__ = "doctor"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    specialty: Mapped[str] = mapped_column(String(100), default="")
    phone: Mapped[str] = mapped_column(String(60), default="")
    email: Mapped[str] = mapped_column(String(150), default="")
    website: Mapped[str] = mapped_column(String(300), default="")
    address: Mapped[str] = mapped_column(String(300), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    visits: Mapped[list[Event]] = relationship(back_populates="doctor", order_by="Event.starts_at", passive_deletes=True)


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
    private: Mapped[bool] = mapped_column(Boolean, default=False)  # hidden from the family digest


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
    role: Mapped[str] = mapped_column(String(20), default="parent")  # parent (full access) | family (digest only)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class KV(Base):
    __tablename__ = "kv"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


class CareEvent(Base):
    """Feeding, diaper, sleep, pumping."""

    __tablename__ = "care_event"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)  # feed | diaper | sleep | pump
    # feed: breast_left | breast_right | bottle_formula | bottle_breastmilk | solids
    # diaper: wet | dirty | both
    detail: Mapped[str] = mapped_column(String(30), default="")
    start_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    end_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # None = timer running
    amount_ml: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(20), default="web")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Medicine(Base):
    __tablename__ = "medicine"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(20), default="regular")  # regular | as_needed
    dose_text: Mapped[str] = mapped_column(String(100), default="")  # e.g. "1 drop", "400 IU"
    times: Mapped[str] = mapped_column(String(100), default="")  # regular: "08:00,20:00"
    mg_per_kg: Mapped[float | None] = mapped_column(Float, nullable=True)  # dose per kg, from your doctor
    max_mg_per_kg_day: Mapped[float | None] = mapped_column(Float, nullable=True)
    concentration_mg_per_ml: Mapped[float | None] = mapped_column(Float, nullable=True)
    min_interval_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_doses_per_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    doses: Mapped[list["MedicineDose"]] = relationship(
        back_populates="medicine", cascade="all, delete-orphan", order_by="MedicineDose.given_at.desc()"
    )


class MedicineDose(Base):
    __tablename__ = "medicine_dose"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicine.id", ondelete="CASCADE"), index=True)
    given_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    amount_text: Mapped[str] = mapped_column(String(100), default="")
    amount_mg: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    medicine: Mapped[Medicine] = relationship(back_populates="doses")


class HealthEntry(Base):
    __tablename__ = "health_entry"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, index=True)
    temperature_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    method: Mapped[str] = mapped_column(String(20), default="")  # rectal | ear | armpit | forehead
    symptoms: Mapped[str] = mapped_column(String(300), default="")
    notes: Mapped[str] = mapped_column(Text, default="")


class Milestone(Base):
    __tablename__ = "milestone"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    achieved_on: Mapped[date] = mapped_column(Date, index=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    photo_id: Mapped[int | None] = mapped_column(ForeignKey("photo.id", ondelete="SET NULL"), nullable=True)
    photo: Mapped[Photo | None] = relationship()


class Document(Base):
    __tablename__ = "document"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(30), default="other")
    filename: Mapped[str] = mapped_column(String(300))  # relative to documents dir
    original_name: Mapped[str] = mapped_column(String(300), default="")
    mime: Mapped[str] = mapped_column(String(100), default="application/octet-stream")
    size: Mapped[int] = mapped_column(Integer, default=0)
    notes: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(20), default="web")
    telegram_unique_id: Mapped[str] = mapped_column(String(100), default="", index=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class StockItem(Base):
    __tablename__ = "stock_item"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    unit: Mapped[str] = mapped_column(String(30), default="pcs")
    quantity: Mapped[float] = mapped_column(Float, default=0)
    low_threshold: Mapped[float] = mapped_column(Float, default=0)
    step: Mapped[float] = mapped_column(Float, default=1)
    consume_on: Mapped[str] = mapped_column(String(20), default="")  # "diaper": -1 per diaper logged
    alerted: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str] = mapped_column(Text, default="")


class DiaryEntry(Base):
    """A free-text note in the daily diary (the rest of the diary is built from the other logs)."""

    __tablename__ = "diary_entry"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, index=True)
    text: Mapped[str] = mapped_column(Text, default="")
    mood: Mapped[str] = mapped_column(String(10), default="")  # emoji, see diary.MOODS
    source: Mapped[str] = mapped_column(String(20), default="web")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


# ---------------------------------------------------------------- to-do list

class TodoProject(Base):
    """A folder of tasks; folders can contain sub-folders (parent_id)."""

    __tablename__ = "todo_project"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("todo_project.id", ondelete="CASCADE"), nullable=True, index=True)
    color: Mapped[str] = mapped_column(String(20), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class TodoLabel(Base):
    __tablename__ = "todo_label"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    color: Mapped[str] = mapped_column(String(20), default="")


class TodoTask(Base):
    __tablename__ = "todo_task"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str] = mapped_column(Text, default="")
    project_id: Mapped[int | None] = mapped_column(ForeignKey("todo_project.id", ondelete="CASCADE"), nullable=True, index=True)  # None = Inbox
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)  # "Date": when to do it
    due_time: Mapped[str] = mapped_column(String(5), default="")  # optional "HH:MM"
    deadline: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)  # last possible day
    priority: Mapped[int] = mapped_column(Integer, default=4)  # 1 = highest … 4 = none
    reminder_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # Telegram reminder
    reminded: Mapped[bool] = mapped_column(Boolean, default=False)
    location: Mapped[str] = mapped_column(String(200), default="")
    done: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    done_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    labels: Mapped[list["TodoLabel"]] = relationship(secondary="todo_task_label", order_by="TodoLabel.name", viewonly=True)
    attachments: Mapped[list["TodoAttachment"]] = relationship(cascade="all, delete-orphan", order_by="TodoAttachment.id")
    project: Mapped[TodoProject | None] = relationship()


class TodoTaskLabel(Base):
    __tablename__ = "todo_task_label"
    __table_args__ = (UniqueConstraint("task_id", "label_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("todo_task.id", ondelete="CASCADE"), index=True)
    label_id: Mapped[int] = mapped_column(ForeignKey("todo_label.id", ondelete="CASCADE"), index=True)


class TodoAttachment(Base):
    __tablename__ = "todo_attachment"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("todo_task.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(300))  # relative to the to-do files folder
    original_name: Mapped[str] = mapped_column(String(300), default="")
    mime: Mapped[str] = mapped_column(String(100), default="application/octet-stream")
    size: Mapped[int] = mapped_column(Integer, default=0)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class TodoFilter(Base):
    """A saved search shown in Favorites: keyword and/or labels (all of them must match)."""

    __tablename__ = "todo_filter"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    query: Mapped[str] = mapped_column(String(200), default="")  # keyword(s)
    labels: Mapped[str] = mapped_column(String(500), default="")  # label names, comma separated (AND)
    project_uid: Mapped[str] = mapped_column(String(32), default="")  # optional folder (with its sub-folders)
    priority: Mapped[int] = mapped_column(Integer, default=0)  # 0 = any
    when: Mapped[str] = mapped_column(String(20), default="")  # "", overdue, today, week, nodate
    status: Mapped[str] = mapped_column(String(10), default="open")  # open | done | all
    position: Mapped[int] = mapped_column(Integer, default=0)


# ---------------------------------------------------------------- finance

class ExpenseCategory(Base):
    __tablename__ = "expense_category"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    icon: Mapped[str] = mapped_column(String(10), default="💶")
    medical: Mapped[bool] = mapped_column(Boolean, default=False)  # bills that usually go to the health insurance
    position: Mapped[int] = mapped_column(Integer, default=0)


class Expense(Base):
    __tablename__ = "expense"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    spent_on: Mapped[date] = mapped_column(Date, index=True)
    amount: Mapped[float] = mapped_column(Float)
    description: Mapped[str] = mapped_column(String(300), default="")
    payee: Mapped[str] = mapped_column(String(150), default="")  # shop, pharmacy, doctor's office…
    category_id: Mapped[int | None] = mapped_column(ForeignKey("expense_category.id", ondelete="SET NULL"), nullable=True, index=True)
    doctor_id: Mapped[int | None] = mapped_column(ForeignKey("doctor.id", ondelete="SET NULL"), nullable=True, index=True)
    insurance: Mapped[bool] = mapped_column(Boolean, default=False)  # to be sent to the medical insurance
    submitted: Mapped[bool] = mapped_column(Boolean, default=False, index=True)  # sent to the insurance
    submitted_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    reimbursed: Mapped[float | None] = mapped_column(Float, nullable=True)  # amount paid back by the insurance
    notes: Mapped[str] = mapped_column(Text, default="")
    filename: Mapped[str] = mapped_column(String(300), default="")  # receipt, relative to the receipts folder
    original_name: Mapped[str] = mapped_column(String(300), default="")
    mime: Mapped[str] = mapped_column(String(100), default="")
    source: Mapped[str] = mapped_column(String(20), default="web")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    category: Mapped[ExpenseCategory | None] = relationship()
    doctor: Mapped[Doctor | None] = relationship()
