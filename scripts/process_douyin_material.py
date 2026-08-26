"""Process one already-collected Douyin work.

The account collector deliberately stores metadata only.  This script is the
second, user-triggered half of the first page: download a selected work and/or
run the existing local ASR chain for an already-downloaded file.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import DOUYIN_METADATA_DIR  # noqa: E402
from app.db.session import Base, SessionLocal, engine  # noqa: E402
from app.models.douyin import DouyinVideo  # noqa: E402
from app.services.douyin_asr_service import transcribe_douyin_video  # noqa: E402
from app.services.douyin_storage import video_destination  # noqa: E402
from collect_douyin import detail, download, save_manifest, valid_video  # noqa: E402

ACTIONS = {"download", "download_and_transcribe", "transcribe"}


def _download(video_id: str) -> None:
    db = SessionLocal()
    video = db.get(DouyinVideo, video_id)
    if not video:
        db.close()
        raise RuntimeError("作品不存在，请先完成账号解析")
    destination = video_destination(db, video)
    if destination.exists() and valid_video(destination):
        video.video_local_path = str(destination)
        video.download_status = "success"
        video.error_message = None
        db.commit()
        db.close()
        return
    video.download_status = "downloading"
    video.error_message = None
    db.commit()
    item = {
        "url": video.original_url,
        "text": video.description or video.title or video_id,
    }
    db.close()

    try:
        info = detail(item, require_media=True)
        if not info.get("media_url"):
            raise RuntimeError("作品页面没有提供可访问的视频地址")
        download(info["media_url"], destination, info["original_url"])
        duration = valid_video(destination)
        if not duration:
            raise RuntimeError("下载文件无法被 FFmpeg 读取")

        db = SessionLocal()
        video = db.get(DouyinVideo, video_id)
        for key in (
            "title", "description", "publish_time", "original_url", "cover_url",
            "like_count", "comment_count", "favorite_count", "share_count",
        ):
            if info.get(key) is not None:
                setattr(video, key, info[key])
        video.duration = duration
        video.video_local_path = str(destination)
        video.download_status = "success"
        video.error_message = None
        db.commit()
        db.close()
        metadata = {key: value for key, value in info.items() if key != "media_url"}
        (DOUYIN_METADATA_DIR / f"{video_id}.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception as exc:
        db = SessionLocal()
        video = db.get(DouyinVideo, video_id)
        if video:
            video.download_status = "failed"
            video.error_message = str(exc)
            db.commit()
        db.close()
        raise


def _transcribe(video_id: str) -> None:
    db = SessionLocal()
    video = db.get(DouyinVideo, video_id)
    local_path = Path(video.video_local_path) if video and video.video_local_path else None
    if not video or video.download_status != "success" or not local_path or not local_path.exists():
        db.close()
        raise RuntimeError("本地没有可用视频，请先下载")
    db.close()
    transcribe_douyin_video(video_id)
    db = SessionLocal()
    video = db.get(DouyinVideo, video_id)
    error = video.error_message if video and video.asr_status != "success" else None
    db.close()
    if error:
        raise RuntimeError(error)


def process(video_id: str, action: str) -> dict:
    if action not in ACTIONS:
        raise ValueError(f"不支持的处理方式：{action}")
    if action in {"download", "download_and_transcribe"}:
        _download(video_id)
    if action in {"transcribe", "download_and_transcribe"}:
        _transcribe(video_id)
    db = SessionLocal()
    video = db.get(DouyinVideo, video_id)
    if not video:
        db.close()
        raise RuntimeError("处理完成后未找到作品记录")
    result = {
        "video_id": video.video_id,
        "account_id": video.account_id,
        "download_status": video.download_status,
        "asr_status": video.asr_status,
    }
    account_id = video.account_id
    db.close()
    save_manifest(account_id)
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--video-id", required=True)
    parser.add_argument("--action", required=True, choices=sorted(ACTIONS))
    args = parser.parse_args()
    Base.metadata.create_all(engine)
    print(json.dumps(process(args.video_id, args.action), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
