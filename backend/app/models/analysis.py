from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class DouyinVideoAnalysis(Base):
    __tablename__ = "douyin_video_analysis"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    video_id: Mapped[str] = mapped_column(ForeignKey("douyin_videos.video_id"), unique=True, index=True)
    analysis_status: Mapped[str] = mapped_column(String(24), default="pending")
    content_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    themes_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    characters_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    structure_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    rhythm_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    performance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    performance_level: Mapped[str | None] = mapped_column(String(20), nullable=True)
    performance_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    score_coverage: Mapped[float | None] = mapped_column(Float, nullable=True)
    score_detail_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_structure_score_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    reusable_patterns_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    selection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    visual_analysis_status: Mapped[str] = mapped_column(String(24), default="not_available")
    analysis_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    prompt_version: Mapped[str] = mapped_column(String(20), default="v0.3")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class DouyinKeyframe(Base):
    __tablename__ = "douyin_keyframes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    video_id: Mapped[str] = mapped_column(ForeignKey("douyin_videos.video_id"), index=True)
    timestamp_seconds: Mapped[float] = mapped_column(Float)
    timestamp_text: Mapped[str] = mapped_column(String(24))
    image_path: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    related_structure: Mapped[str] = mapped_column(String(40))
    sort_order: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DouyinAccountAnalysis(Base):
    __tablename__ = "douyin_account_analysis"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("douyin_accounts.account_id"), index=True)
    analysis_version: Mapped[str] = mapped_column(String(20), default="v0.3")
    portrait_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    high_performance_video_ids_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    learning_sample_video_ids_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    statistics_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DouyinMechanismDecision(Base):
    __tablename__ = "douyin_mechanism_decisions"
    __table_args__ = (UniqueConstraint("account_id", "mechanism_id", name="uq_account_mechanism"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("douyin_accounts.account_id"), index=True)
    mechanism_id: Mapped[str] = mapped_column(String(24), index=True)
    user_decision: Mapped[str] = mapped_column(String(24), default="undecided")
    user_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    candidate_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
