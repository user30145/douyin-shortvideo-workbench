from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class DouyinAccount(Base):
    __tablename__ = "douyin_accounts"

    account_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    platform: Mapped[str] = mapped_column(String(20), default="douyin")
    account_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    douyin_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    profile_url: Mapped[str] = mapped_column(Text)
    avatar_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    bio: Mapped[str | None] = mapped_column(Text, nullable=True)
    following_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    follower_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_likes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    works_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DouyinVideo(Base):
    __tablename__ = "douyin_videos"

    video_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("douyin_accounts.account_id"), index=True)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    publish_time: Mapped[str | None] = mapped_column(String(64), nullable=True)
    original_url: Mapped[str] = mapped_column(Text)
    cover_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    like_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    comment_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    favorite_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    share_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    video_local_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    download_status: Mapped[str] = mapped_column(String(24), default="pending")
    download_progress: Mapped[int] = mapped_column(Integer, default=0)
    download_speed: Mapped[float] = mapped_column(Float, default=0.0)
    download_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    download_retry_count: Mapped[int] = mapped_column(Integer, default=0)
    file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    asr_status: Mapped[str] = mapped_column(String(24), default="pending")
    asr_task_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    profile_status: Mapped[str] = mapped_column(String(24), default="current")
    collected_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DouyinTranscript(Base):
    __tablename__ = "douyin_transcripts"

    video_id: Mapped[str] = mapped_column(ForeignKey("douyin_videos.video_id"), primary_key=True)
    raw_text: Mapped[str] = mapped_column(Text, default="")
    timestamp_text: Mapped[str] = mapped_column(Text, default="")
    raw_text_path: Mapped[str] = mapped_column(Text)
    timestamp_text_path: Mapped[str] = mapped_column(Text)
    dialogue_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    dialogue_status: Mapped[str] = mapped_column(String(24), default="pending")
    dialogue_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    dialogue_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    dialogue_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
