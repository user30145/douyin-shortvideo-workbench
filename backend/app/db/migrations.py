from sqlalchemy import text

from app.db.session import engine


DOUYIN_VIDEO_COLUMNS = {
    "download_progress": "INTEGER NOT NULL DEFAULT 0",
    "download_speed": "FLOAT NOT NULL DEFAULT 0",
    "download_error": "TEXT",
    "download_retry_count": "INTEGER NOT NULL DEFAULT 0",
    "file_size": "INTEGER",
    "profile_status": "VARCHAR(24) NOT NULL DEFAULT 'current'",
}

DOUYIN_TRANSCRIPT_COLUMNS = {
    "dialogue_json": "TEXT",
    "dialogue_status": "VARCHAR(24) NOT NULL DEFAULT 'pending'",
    "dialogue_model": "VARCHAR(255)",
    "dialogue_error": "TEXT",
    "dialogue_updated_at": "DATETIME",
}

WRITING_PROJECT_COLUMNS = {
    "deleted_at": "DATETIME",
}


def ensure_local_schema() -> None:
    """Apply additive SQLite columns required by local desktop upgrades."""
    with engine.begin() as connection:
        existing = {
            row[1]
            for row in connection.execute(text("PRAGMA table_info(douyin_videos)"))
        }
        for name, definition in DOUYIN_VIDEO_COLUMNS.items():
            if name not in existing:
                connection.execute(text(f"ALTER TABLE douyin_videos ADD COLUMN {name} {definition}"))

        transcript_existing = {
            row[1]
            for row in connection.execute(text("PRAGMA table_info(douyin_transcripts)"))
        }
        for name, definition in DOUYIN_TRANSCRIPT_COLUMNS.items():
            if name not in transcript_existing:
                connection.execute(text(f"ALTER TABLE douyin_transcripts ADD COLUMN {name} {definition}"))

        writing_existing = {
            row[1]
            for row in connection.execute(text("PRAGMA table_info(writing_projects)"))
        }
        for name, definition in WRITING_PROJECT_COLUMNS.items():
            if name not in writing_existing:
                connection.execute(text(f"ALTER TABLE writing_projects ADD COLUMN {name} {definition}"))
