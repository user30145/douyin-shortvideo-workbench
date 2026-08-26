import shutil
import threading
import uuid
from pathlib import Path
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session
from app.core.config import UPLOAD_DIR
from app.db.session import get_db
from app.models.asr_task import AsrTask
from app.services.asr_service import process_task

router = APIRouter(prefix="/asr", tags=["asr"])
ALLOWED = {".mp4", ".mov", ".mkv", ".avi"}

def payload(task: AsrTask):
    return {key: getattr(task, key) for key in ("id", "filename", "status", "progress", "stage", "raw_text", "timestamp_text", "duration_seconds", "processing_seconds", "quality_status", "error_message")}

@router.post("/transcribe", status_code=202)
def transcribe(background: BackgroundTasks, video: UploadFile = File(...), hotwords: str | None = Form(default=None), db: Session = Depends(get_db)):
    suffix = Path(video.filename or "").suffix.lower()
    if suffix not in ALLOWED: raise HTTPException(400, "仅支持 mp4、mov、mkv、avi 视频")
    task_id = str(uuid.uuid4()); target = UPLOAD_DIR / f"{task_id}{suffix}"
    with target.open("wb") as handle: shutil.copyfileobj(video.file, handle)
    task = AsrTask(id=task_id, filename=video.filename or target.name, original_video_path=str(target))
    db.add(task); db.commit()
    parsed_hotwords = [word.strip() for word in (hotwords or "").replace(",", " ").split() if word.strip()]
    background.add_task(process_task, task_id, parsed_hotwords or None)
    return {"task_id": task_id, "status": "processing"}

@router.get("/status/{task_id}")
def task_status(task_id: str, db: Session = Depends(get_db)):
    task = db.get(AsrTask, task_id)
    if not task: raise HTTPException(404, "转写任务不存在")
    return payload(task)

@router.get("/result/{task_id}")
def result(task_id: str, db: Session = Depends(get_db)):
    task = db.get(AsrTask, task_id)
    if not task: raise HTTPException(404, "转写任务不存在")
    if task.status != "success": raise HTTPException(409, task.error_message or "转写尚未完成")
    return payload(task)
