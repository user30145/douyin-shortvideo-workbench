import shutil
import uuid
from pathlib import Path

from app.core.config import DOUYIN_TRANSCRIPT_DIR
from app.db.session import SessionLocal
from app.models.asr_task import AsrTask
from app.models.douyin import DouyinTranscript, DouyinVideo
from app.services.asr_service import extract_task_audio, recognize_tasks


def _srt(timestamp_text: str) -> str:
    blocks = [block.strip() for block in timestamp_text.split("\n\n") if block.strip()]
    output = []
    for index, block in enumerate(blocks, 1):
        lines = block.splitlines()
        if not lines:
            continue
        output.extend([str(index), lines[0].replace(".", ","), *lines[1:], ""])
    return "\n".join(output).strip() + ("\n" if output else "")


def prepare_douyin_audio(video_id: str) -> str | None:
    db = SessionLocal()
    video = db.get(DouyinVideo, video_id)
    if not video or not video.video_local_path:
        db.close()
        raise RuntimeError("本地没有可用视频，请先下载")
    existing = db.get(DouyinTranscript, video_id)
    if video.asr_status == "success" and existing:
        db.close()
        return None
    task_id = str(uuid.uuid4())
    task = AsrTask(id=task_id, filename=f"{video_id}.mp4", original_video_path=video.video_local_path)
    video.asr_status = "extracting"
    video.asr_task_id = task_id
    video.error_message = None
    db.add(task)
    db.commit()
    db.close()

    try:
        extract_task_audio(task_id)
    except Exception as exc:
        db = SessionLocal()
        video = db.get(DouyinVideo, video_id)
        if video:
            video.asr_status = "failed"
            video.error_message = str(exc)
            db.commit()
        db.close()
        raise

    db = SessionLocal()
    video = db.get(DouyinVideo, video_id)
    if video:
        video.asr_status = "queued"
        db.commit()
    db.close()
    return task_id


def _save_douyin_result(video_id: str, task_id: str) -> None:
    db = SessionLocal()
    video = db.get(DouyinVideo, video_id)
    task = db.get(AsrTask, task_id)
    if not video or not task:
        db.close()
        return
    if task.status != "success":
        video.asr_status = "failed"
        video.error_message = task.error_message
        db.commit()
        db.close()
        return

    raw_path = DOUYIN_TRANSCRIPT_DIR / f"{video_id}.txt"
    timestamp_path = DOUYIN_TRANSCRIPT_DIR / f"{video_id}_timestamp.txt"
    srt_path = DOUYIN_TRANSCRIPT_DIR / f"{video_id}.srt"
    raw_path.write_text(task.raw_text or "", encoding="utf-8")
    timestamp_path.write_text(task.timestamp_text or "", encoding="utf-8")
    srt_path.write_text(_srt(task.timestamp_text or ""), encoding="utf-8")
    transcript = db.get(DouyinTranscript, video_id) or DouyinTranscript(
        video_id=video_id, raw_text_path=str(raw_path), timestamp_text_path=str(timestamp_path)
    )
    transcript.raw_text = task.raw_text or ""
    transcript.timestamp_text = task.timestamp_text or ""
    transcript.raw_text_path = str(raw_path)
    transcript.timestamp_text_path = str(timestamp_path)
    # A fresh ASR result invalidates any dialogue draft derived from the previous text.
    transcript.dialogue_json = None
    transcript.dialogue_status = "pending"
    transcript.dialogue_model = None
    transcript.dialogue_error = None
    transcript.dialogue_updated_at = None
    db.add(transcript)
    video.asr_status = "success"
    video.error_message = None
    db.commit()
    db.close()


def transcribe_prepared_batch(items: list[tuple[str, str]]) -> None:
    if not items:
        return
    db = SessionLocal()
    for video_id, _task_id in items:
        video = db.get(DouyinVideo, video_id)
        if video:
            video.asr_status = "transcribing"
    db.commit()
    db.close()
    recognize_tasks([task_id for _video_id, task_id in items])
    for video_id, task_id in items:
        _save_douyin_result(video_id, task_id)


def transcribe_douyin_video(video_id: str) -> None:
    task_id = prepare_douyin_audio(video_id)
    if task_id:
        transcribe_prepared_batch([(video_id, task_id)])
