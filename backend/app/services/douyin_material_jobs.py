import asyncio
import threading
import uuid
from datetime import datetime, timezone

import httpx

from app.core.config import (
    ASR_BATCH_SIZE,
    AUDIO_EXTRACT_CONCURRENCY,
    DOWNLOAD_CONCURRENCY,
    DOWNLOAD_CONCURRENCY_OPTIONS,
    DOWNLOAD_RETRY,
)
from app.db.session import SessionLocal
from app.models.douyin import DouyinVideo
from app.services.douyin_asr_service import prepare_douyin_audio, transcribe_prepared_batch
from app.services.douyin_async_downloader import download_video


ACTIONS = {"download", "download_and_transcribe", "transcribe"}
_jobs: dict[str, dict] = {}
_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _update(task_id: str, **changes) -> None:
    with _lock:
        _jobs[task_id].update(changes)


def _item_snapshot(video_ids: list[str]) -> list[dict]:
    db = SessionLocal()
    try:
        videos = {video.video_id: video for video in db.query(DouyinVideo).filter(DouyinVideo.video_id.in_(video_ids)).all()}
        return [
            {
                "video_id": video_id,
                "download_status": videos[video_id].download_status if video_id in videos else "pending",
                "download_progress": videos[video_id].download_progress if video_id in videos else 0,
                "download_speed": 0.0,
                "file_size": videos[video_id].file_size if video_id in videos else None,
                "download_error": videos[video_id].download_error if video_id in videos else None,
                "retry_count": videos[video_id].download_retry_count if video_id in videos else 0,
                "download_skipped": False,
                "asr_status": videos[video_id].asr_status if video_id in videos else "pending",
                "error_message": None,
            }
            for video_id in video_ids
        ]
    finally:
        db.close()


def _recalculate(job: dict) -> None:
    items = job["items"]
    action = job["action"]
    job["waiting_download_count"] = sum(item["download_status"] == "pending" for item in items)
    job["downloading_count"] = sum(item["download_status"] == "downloading" for item in items)
    job["downloaded_count"] = sum(item["download_status"] == "success" for item in items)
    job["download_failed_count"] = sum(item["download_status"] == "failed" for item in items)
    job["download_skipped_count"] = sum(bool(item.get("download_skipped")) for item in items)
    job["asr_waiting_count"] = sum(item["asr_status"] in {"pending", "extracting", "queued"} for item in items)
    job["asr_processing_count"] = sum(item["asr_status"] in {"transcribing", "processing"} for item in items)
    job["asr_completed_count"] = sum(item["asr_status"] == "success" for item in items)
    job["asr_failed_count"] = sum(item["asr_status"] == "failed" for item in items)
    job["total_download_speed"] = round(
        sum(float(item.get("download_speed") or 0) for item in items if item["download_status"] == "downloading"),
        2,
    )
    if action == "download":
        final = [item["download_status"] in {"success", "failed"} for item in items]
        failed = [item["download_status"] == "failed" for item in items]
    else:
        final = [
            item["asr_status"] in {"success", "failed"} or item["download_status"] == "failed"
            for item in items
        ]
        failed = [item["asr_status"] == "failed" or item["download_status"] == "failed" for item in items]
    job["completed_count"] = sum(is_final and not is_failed for is_final, is_failed in zip(final, failed))
    job["failed_count"] = sum(failed)


def _update_item(task_id: str, video_id: str, **changes) -> None:
    with _lock:
        job = _jobs[task_id]
        item = next((row for row in job["items"] if row["video_id"] == video_id), None)
        if item is None:
            return
        item.update(changes)
        _recalculate(job)


def get_material_job(task_id: str) -> dict | None:
    with _lock:
        job = _jobs.get(task_id)
        if not job:
            return None
        return {**job, "items": [dict(item) for item in job["items"]]}


def material_command(video_id: str, action: str) -> list[str]:
    """Compatibility command retained for the one-video CLI and existing tests."""
    if action not in ACTIONS:
        raise ValueError("不支持的素材处理方式")
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    return [sys.executable, str(root / "scripts" / "process_douyin_material.py"), "--video-id", video_id, "--action", action]


def create_material_job(
    account_id: str,
    video_ids: list[str],
    action: str,
    download_concurrency: int | None = None,
) -> tuple[dict, bool]:
    if action not in ACTIONS:
        raise ValueError("不支持的素材处理方式")
    concurrency = download_concurrency or DOWNLOAD_CONCURRENCY
    if concurrency not in DOWNLOAD_CONCURRENCY_OPTIONS:
        raise ValueError("下载并发数只能选择 5、8、10 或 15")
    ordered_ids = list(dict.fromkeys(video_ids))
    if not ordered_ids:
        raise ValueError("请至少选择一条作品")
    with _lock:
        active = next(
            (
                job for job in _jobs.values()
                if job["account_id"] == account_id and job["status"] in {"pending", "processing"}
            ),
            None,
        )
        if active:
            return {**active, "items": [dict(item) for item in active["items"]]}, False
        task_id = str(uuid.uuid4())
        job = {
            "task_id": task_id,
            "account_id": account_id,
            "video_ids": ordered_ids,
            "action": action,
            "status": "pending",
            "stage": "等待开始",
            "total_count": len(ordered_ids),
            "completed_count": 0,
            "failed_count": 0,
            "download_concurrency": concurrency,
            "audio_extract_concurrency": AUDIO_EXTRACT_CONCURRENCY,
            "asr_batch_size": ASR_BATCH_SIZE,
            "items": _item_snapshot(ordered_ids),
            "created_at": _now(),
            "started_at": None,
            "finished_at": None,
        }
        _recalculate(job)
        _jobs[task_id] = job
        return {**job, "items": [dict(item) for item in job["items"]]}, True


async def _run_pipeline(task_id: str) -> None:
    job = get_material_job(task_id)
    if not job:
        return
    action = job["action"]
    download_queue: asyncio.Queue[str | None] = asyncio.Queue()
    audio_queue: asyncio.Queue[str | None] = asyncio.Queue()
    asr_queue: asyncio.Queue[tuple[str, str] | None] = asyncio.Queue()

    def download_progress(video_id: str, state: dict) -> None:
        status = state.get("status")
        mapped = "downloading" if status == "retrying" else status
        changes = {
            "download_status": mapped,
            "download_progress": int(state.get("progress") or 0),
            "download_speed": round(float(state.get("speed") or 0), 2),
            "retry_count": int(state.get("retry_count") or 0),
        }
        if state.get("file_size") is not None:
            changes["file_size"] = state["file_size"]
        if state.get("error"):
            changes["download_error"] = state["error"]
        if "skipped" in state:
            changes["download_skipped"] = bool(state["skipped"])
        _update_item(task_id, video_id, **changes)

    limits = httpx.Limits(max_connections=job["download_concurrency"], max_keepalive_connections=job["download_concurrency"])
    timeout = httpx.Timeout(connect=30, read=120, write=30, pool=30)
    client = httpx.AsyncClient(follow_redirects=True, limits=limits, timeout=timeout)

    async def download_worker() -> None:
        while True:
            video_id = await download_queue.get()
            if video_id is None:
                download_queue.task_done()
                break
            try:
                result = await download_video(client, video_id, download_progress, DOWNLOAD_RETRY)
                if result["status"] == "success" and action == "download_and_transcribe":
                    _update_item(task_id, video_id, asr_status="pending", error_message=None)
                    await audio_queue.put(video_id)
                elif result["status"] == "failed":
                    _update_item(task_id, video_id, download_status="failed", error_message=result.get("error"))
            finally:
                download_queue.task_done()

    async def audio_worker() -> None:
        while True:
            video_id = await audio_queue.get()
            if video_id is None:
                audio_queue.task_done()
                break
            try:
                _update_item(task_id, video_id, asr_status="extracting", error_message=None)
                task_id_value = await asyncio.to_thread(prepare_douyin_audio, video_id)
                if task_id_value:
                    _update_item(task_id, video_id, asr_status="queued")
                    await asr_queue.put((video_id, task_id_value))
                else:
                    _update_item(task_id, video_id, asr_status="success")
            except Exception as exc:
                _update_item(task_id, video_id, asr_status="failed", error_message=str(exc))
            finally:
                audio_queue.task_done()

    async def asr_worker() -> None:
        stop_after_batch = False
        while True:
            first = await asr_queue.get()
            if first is None:
                asr_queue.task_done()
                break
            batch = [first]
            while len(batch) < job["asr_batch_size"]:
                try:
                    next_item = await asyncio.wait_for(asr_queue.get(), timeout=0.6)
                except asyncio.TimeoutError:
                    break
                if next_item is None:
                    asr_queue.task_done()
                    stop_after_batch = True
                    break
                batch.append(next_item)
            for video_id, _ in batch:
                _update_item(task_id, video_id, asr_status="transcribing")
            try:
                await asyncio.to_thread(transcribe_prepared_batch, batch)
            except Exception:
                pass
            db = SessionLocal()
            try:
                for video_id, _ in batch:
                    video = db.get(DouyinVideo, video_id)
                    status = video.asr_status if video else "failed"
                    error = video.error_message if video else "作品记录不存在"
                    _update_item(task_id, video_id, asr_status=status, error_message=error)
            finally:
                db.close()
            for _ in batch:
                asr_queue.task_done()
            if stop_after_batch:
                break

    download_workers = [asyncio.create_task(download_worker()) for _ in range(job["download_concurrency"])]
    audio_workers = [asyncio.create_task(audio_worker()) for _ in range(job["audio_extract_concurrency"])]
    gpu_worker = asyncio.create_task(asr_worker())
    try:
        if action in {"download", "download_and_transcribe"}:
            for video_id in job["video_ids"]:
                await download_queue.put(video_id)
        else:
            for video_id in job["video_ids"]:
                await audio_queue.put(video_id)

        if action in {"download", "download_and_transcribe"}:
            await download_queue.join()
        for _ in download_workers:
            await download_queue.put(None)
        await asyncio.gather(*download_workers)

        if action != "download":
            await audio_queue.join()
        for _ in audio_workers:
            await audio_queue.put(None)
        await asyncio.gather(*audio_workers)

        await asr_queue.put(None)
        await asr_queue.join()
        await gpu_worker
    finally:
        await client.aclose()


def run_material_job(task_id: str) -> None:
    job = get_material_job(task_id)
    if not job or job["status"] != "pending":
        return
    _update(task_id, status="processing", stage="并行流水线运行中", started_at=_now())
    try:
        asyncio.run(_run_pipeline(task_id))
        current = get_material_job(task_id) or job
        failed = current["failed_count"]
        completed = current["completed_count"]
        status = "success" if failed == 0 else "failed" if completed == 0 else "partial"
        stage = "流水线处理完成" if status == "success" else "部分作品处理失败" if status == "partial" else "处理失败"
        _update(task_id, status=status, stage=stage, finished_at=_now())
    except Exception as exc:
        _update(task_id, status="failed", stage="流水线异常停止", error_message=str(exc), finished_at=_now())
