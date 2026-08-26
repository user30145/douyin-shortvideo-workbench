import re
import time
from pathlib import Path
from sqlalchemy.orm import Session
from app.core.config import ASR_BATCH_SIZE_SECONDS, AUDIO_DIR, TRANSCRIPT_DIR
from app.db.session import SessionLocal
from app.models.asr_task import AsrTask
from .ffmpeg_service import extract_audio
from .model_manager import ModelManager

def _clock(ms: int) -> str:
    seconds, millis = divmod(ms, 1000); minutes, seconds = divmod(seconds, 60); hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}.{millis:03}"

def _timestamp_text(result: dict) -> str:
    stamps = result.get("sentence_info") or []
    blocks = []
    for item in stamps:
        start, end = item.get("start"), item.get("end")
        if start is not None and end is not None:
            blocks.append(f"{_clock(int(start))} --> {_clock(int(end))}\n{item.get('text', '').strip()}")
    return "\n\n".join(blocks)

def _quality(text: str, duration: float | None) -> str:
    if not text.strip() or (duration and duration > 60 and len(text.strip()) < 10): return "suspicious"
    if re.search(r"(.)\1{12,}", text): return "suspicious"
    return "normal"

def extract_task_audio(task_id: str) -> None:
    started = time.perf_counter()
    db: Session = SessionLocal()
    task = db.get(AsrTask, task_id)
    if not task:
        db.close()
        raise RuntimeError("ASR 任务不存在")
    try:
        task.status, task.progress, task.stage = "processing", 10, "正在提取音频"
        db.commit()
        audio = AUDIO_DIR / f"{task_id}.wav"
        task.duration_seconds = extract_audio(Path(task.original_video_path), audio)
        task.audio_path, task.progress, task.stage = str(audio), 40, "等待 GPU 识别"
        task.error_message = None
        db.commit()
    except Exception as exc:
        task.status, task.stage, task.error_message, task.quality_status = "failed", "音频提取失败", str(exc), "failed"
        db.commit()
        raise
    finally:
        task.processing_seconds = round((task.processing_seconds or 0) + time.perf_counter() - started, 2)
        db.commit()
        db.close()


def _save_recognition(task: AsrTask, result: dict) -> None:
    text = (result.get("text") or "").strip()
    timestamp = _timestamp_text(result)
    (TRANSCRIPT_DIR / f"{task.id}.txt").write_text(text, encoding="utf-8")
    (TRANSCRIPT_DIR / f"{task.id}_timestamp.txt").write_text(timestamp, encoding="utf-8")
    task.raw_text, task.timestamp_text = text, timestamp
    task.quality_status = _quality(text, task.duration_seconds)
    task.status, task.progress, task.stage = "success", 100, "转写完成"
    task.error_message = None


def _recognize_batch(task_ids: list[str], hotwords: list[str] | None = None) -> None:
    db: Session = SessionLocal()
    tasks = [db.get(AsrTask, task_id) for task_id in task_ids]
    tasks = [task for task in tasks if task and task.audio_path]
    if not tasks:
        db.close()
        raise RuntimeError("没有可识别的音频任务")
    started = time.perf_counter()
    try:
        for task in tasks:
            task.status, task.progress, task.stage = "processing", 55, "正在 GPU 批量识别"
        db.commit()
        model = ModelManager.get_model()
        inputs = [str(task.audio_path) for task in tasks]
        output = model.generate(
            input=inputs if len(inputs) > 1 else inputs[0],
            batch_size_s=ASR_BATCH_SIZE_SECONDS,
            hotword=" ".join(hotwords or []),
            sentence_timestamp=True,
        )
        results = output if isinstance(output, list) else [output]
        if len(results) != len(tasks):
            raise RuntimeError(f"ASR 批量结果数量不匹配：{len(results)}/{len(tasks)}")
        for task, result in zip(tasks, results):
            task.stage, task.progress = "正在保存识别结果", 85
            _save_recognition(task, result or {})
    except Exception as exc:
        for task in tasks:
            task.status, task.stage, task.error_message, task.quality_status = "failed", "识别失败", str(exc), "failed"
        db.commit()
        raise
    finally:
        elapsed = time.perf_counter() - started
        for task in tasks:
            task.processing_seconds = round((task.processing_seconds or 0) + elapsed, 2)
        db.commit()
        db.close()


def recognize_tasks(task_ids: list[str], hotwords: list[str] | None = None) -> None:
    try:
        _recognize_batch(task_ids, hotwords)
    except Exception:
        if len(task_ids) == 1:
            raise
        # One malformed file must not fail the whole GPU batch.
        for task_id in task_ids:
            try:
                _recognize_batch([task_id], hotwords)
            except Exception:
                continue


def process_task(task_id: str, hotwords: list[str] | None = None) -> None:
    try:
        extract_task_audio(task_id)
        recognize_tasks([task_id], hotwords)
    except Exception:
        return
