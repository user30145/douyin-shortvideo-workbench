import re
import shutil
from pathlib import Path

from app.core.config import DOUYIN_VIDEO_DIR
from app.db.session import SessionLocal
from app.models.douyin import DouyinAccount, DouyinVideo


INVALID_WINDOWS_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED_WINDOWS_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


def safe_folder_part(value: str | None, fallback: str) -> str:
    name = INVALID_WINDOWS_CHARS.sub("_", (value or "").strip()).rstrip(" .")
    name = re.sub(r"\s+", " ", name)[:80].rstrip(" .")
    if not name or name.upper() in RESERVED_WINDOWS_NAMES:
        name = fallback
    return name


def account_video_directory(account: DouyinAccount, *, create: bool = True) -> Path:
    author = safe_folder_part(account.account_name, "未命名作者")
    identity = safe_folder_part(account.douyin_id, account.account_id[-12:])
    destination = DOUYIN_VIDEO_DIR / f"{author}（{identity}）"
    if create:
        destination.mkdir(parents=True, exist_ok=True)
    return destination


def account_video_path(account: DouyinAccount, video_id: str) -> Path:
    return account_video_directory(account) / f"{video_id}.mp4"


def video_destination(db, video: DouyinVideo) -> Path:
    account = db.get(DouyinAccount, video.account_id)
    if not account:
        raise RuntimeError("作品所属账号不存在，请先重新解析账号")
    return account_video_path(account, video.video_id)


def organize_existing_videos(account_id: str | None = None) -> dict:
    """Move current profile videos into per-author folders and update DB paths."""
    root = DOUYIN_VIDEO_DIR.resolve()
    db = SessionLocal()
    moved = 0
    reused = 0
    missing = 0
    errors: list[dict] = []
    try:
        query = db.query(DouyinVideo).filter(
            DouyinVideo.profile_status.in_(("current", "stale")),
            DouyinVideo.download_status == "success",
        )
        if account_id:
            query = query.filter(DouyinVideo.account_id == account_id)
        for video in query.order_by(DouyinVideo.account_id, DouyinVideo.video_id).all():
            account = db.get(DouyinAccount, video.account_id)
            if not account:
                errors.append({"video_id": video.video_id, "error": "账号不存在"})
                continue
            destination = account_video_path(account, video.video_id).resolve()
            if root not in destination.parents:
                errors.append({"video_id": video.video_id, "error": "目标目录不安全"})
                continue
            configured = Path(video.video_local_path).resolve() if video.video_local_path else None
            legacy = (DOUYIN_VIDEO_DIR / f"{video.video_id}.mp4").resolve()
            source = configured if configured and configured.exists() else legacy if legacy.exists() else None
            if destination.exists():
                video.video_local_path = str(destination)
                video.file_size = destination.stat().st_size
                reused += 1
                continue
            if not source:
                missing += 1
                continue
            if root not in source.parents and source.parent != root:
                errors.append({"video_id": video.video_id, "error": "源文件不在视频目录内"})
                continue
            shutil.move(str(source), str(destination))
            video.video_local_path = str(destination)
            video.file_size = destination.stat().st_size
            moved += 1
        db.commit()
    finally:
        db.close()
    return {"moved": moved, "reused": reused, "missing": missing, "errors": errors}
