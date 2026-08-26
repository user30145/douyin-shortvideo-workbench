import asyncio
import time
from collections.abc import Callable
from pathlib import Path

import httpx

from app.core.config import DOWNLOAD_RETRY
from app.db.session import SessionLocal
from app.models.douyin import DouyinVideo
from app.services.crawlercli_collector import CrawlerCliError, run_crawlercli_json
from app.services.ffmpeg_service import probe_duration
from app.services.douyin_storage import video_destination


ProgressCallback = Callable[[str, dict], None]
RETRY_DELAYS = (2, 5, 10)
CHUNK_SIZE = 1024 * 256


def _update_video(video_id: str, **changes) -> None:
    db = SessionLocal()
    try:
        video = db.get(DouyinVideo, video_id)
        if not video:
            return
        for name, value in changes.items():
            setattr(video, name, value)
        db.commit()
    finally:
        db.close()


def _video_source(video_id: str) -> tuple[str, Path]:
    db = SessionLocal()
    try:
        video = db.get(DouyinVideo, video_id)
        if not video:
            raise RuntimeError("作品不存在，请先完成账号解析")
        return video.original_url, video_destination(db, video)
    finally:
        db.close()


def _existing_download(video_id: str, destination: Path) -> bool:
    duration = probe_duration(destination)
    if not duration:
        return False
    size = destination.stat().st_size
    _update_video(
        video_id,
        video_local_path=str(destination),
        duration=duration,
        file_size=size,
        download_status="success",
        download_progress=100,
        download_speed=0.0,
        download_error=None,
        error_message=None,
    )
    return True


async def _resolve_media(video_id: str) -> dict:
    rows = await asyncio.to_thread(
        run_crawlercli_json,
        ["douyin", "post", video_id],
        90,
    )
    row = next(
        (item for item in rows if str(item.get("aweme_id") or "") == video_id),
        None,
    )
    if not row or not row.get("play_url"):
        raise RuntimeError("作品页面没有提供可访问的视频地址")
    return row


async def download_video(
    client: httpx.AsyncClient,
    video_id: str,
    on_progress: ProgressCallback | None = None,
    retry_limit: int = DOWNLOAD_RETRY,
) -> dict:
    notify = on_progress or (lambda _video_id, _state: None)
    original_url, destination = _video_source(video_id)
    if await asyncio.to_thread(_existing_download, video_id, destination):
        state = {"status": "success", "progress": 100, "speed": 0.0, "skipped": True}
        notify(video_id, state)
        return {"video_id": video_id, **state}

    partial = destination.with_suffix(".mp4.part")
    attempts = max(1, retry_limit + 1)
    last_error = "下载失败"
    for attempt in range(attempts):
        if partial.exists():
            partial.unlink()
        _update_video(
            video_id,
            download_status="downloading",
            download_progress=0,
            download_speed=0.0,
            download_error=None,
            download_retry_count=attempt,
            error_message=None,
        )
        notify(video_id, {"status": "downloading", "progress": 0, "speed": 0.0, "retry_count": attempt})
        try:
            info = await _resolve_media(video_id)
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/127 Safari/537.36",
                "Referer": original_url,
            }
            started = time.perf_counter()
            downloaded = 0
            last_report = started
            async with client.stream("GET", str(info["play_url"]), headers=headers) as response:
                response.raise_for_status()
                total = int(response.headers.get("content-length") or 0)
                with partial.open("wb") as output:
                    async for chunk in response.aiter_bytes(CHUNK_SIZE):
                        output.write(chunk)
                        downloaded += len(chunk)
                        now = time.perf_counter()
                        if now - last_report >= 0.5:
                            speed = downloaded / max(now - started, 0.001) / 1024 / 1024
                            progress = min(99, int(downloaded * 100 / total)) if total else 0
                            _update_video(
                                video_id,
                                download_progress=progress,
                                download_speed=round(speed, 2),
                                file_size=downloaded,
                            )
                            notify(video_id, {"status": "downloading", "progress": progress, "speed": speed, "file_size": downloaded, "retry_count": attempt})
                            last_report = now
            duration = await asyncio.to_thread(probe_duration, partial)
            if not duration:
                raise RuntimeError("下载文件无法被 FFmpeg 读取")
            partial.replace(destination)
            size = destination.stat().st_size
            elapsed = max(time.perf_counter() - started, 0.001)
            average_speed = size / elapsed / 1024 / 1024
            _update_video(
                video_id,
                duration=duration,
                video_local_path=str(destination),
                file_size=size,
                download_status="success",
                download_progress=100,
                download_speed=0.0,
                download_error=None,
                download_retry_count=attempt,
                error_message=None,
            )
            state = {"status": "success", "progress": 100, "speed": 0.0, "average_speed": round(average_speed, 2), "file_size": size, "retry_count": attempt}
            notify(video_id, state)
            return {"video_id": video_id, **state}
        except (httpx.HTTPError, CrawlerCliError, OSError, RuntimeError) as exc:
            last_error = str(exc)
            _update_video(
                video_id,
                download_error=last_error,
                download_retry_count=attempt,
                download_speed=0.0,
                error_message=last_error,
            )
            if attempt < attempts - 1:
                delay = RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)]
                notify(video_id, {"status": "retrying", "progress": 0, "speed": 0.0, "retry_count": attempt + 1, "error": last_error})
                await asyncio.sleep(delay)

    if partial.exists():
        partial.unlink()
    _update_video(
        video_id,
        download_status="failed",
        download_progress=0,
        download_speed=0.0,
        download_error=last_error,
        download_retry_count=retry_limit,
        error_message=last_error,
    )
    state = {"status": "failed", "progress": 0, "speed": 0.0, "retry_count": retry_limit, "error": last_error}
    notify(video_id, state)
    return {"video_id": video_id, **state}
