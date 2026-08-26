import json
from datetime import datetime

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.douyin import DouyinAccount, DouyinTranscript, DouyinVideo
from app.models.analysis import DouyinVideoAnalysis
from app.core.config import ASR_BATCH_SIZE, AUDIO_EXTRACT_CONCURRENCY, DOWNLOAD_CONCURRENCY, DOWNLOAD_CONCURRENCY_OPTIONS, DOWNLOAD_RETRY
from app.services.douyin_collection_jobs import create_collection_job, get_collection_job, run_collection_job
from app.services.crawlercli_collector import CrawlerCliError, collector_status, launch_collector_login
from app.services.douyin_material_jobs import create_material_job, get_material_job, run_material_job
from app.services.douyin_profile import resolve_profile_url
from app.services.douyin_storage import account_video_directory
from app.services.dialogue_organizer import organize_dialogue
from app.services.text_generation import load_deepseek_settings

router = APIRouter(prefix="/douyin", tags=["douyin"])


class CollectionRequest(BaseModel):
    profile_url: str


class MaterialRequest(BaseModel):
    account_id: str
    video_ids: list[str]
    action: str
    download_concurrency: int | None = None


def video_payload(video: DouyinVideo) -> dict:
    data = {column.name: getattr(video, column.name) for column in video.__table__.columns}
    return data


def transcript_payload(row: DouyinTranscript) -> dict:
    data = {column.name: getattr(row, column.name) for column in row.__table__.columns}
    try:
        data["dialogue"] = json.loads(row.dialogue_json) if row.dialogue_json else None
    except json.JSONDecodeError:
        data["dialogue"] = None
    data.pop("dialogue_json", None)
    from app.core.config import DOUYIN_TRANSCRIPT_DIR
    srt_path = DOUYIN_TRANSCRIPT_DIR / f"{row.video_id}.srt"
    data["srt_path"] = str(srt_path) if srt_path.exists() else None
    return data


@router.get("/accounts")
def accounts(db: Session = Depends(get_db)):
    rows = db.scalars(select(DouyinAccount).order_by(DouyinAccount.collected_at.desc())).all()
    return [
        {
            **{column.name: getattr(row, column.name) for column in row.__table__.columns},
            "video_folder": str(account_video_directory(row)),
        }
        for row in rows
    ]


@router.post("/collect", status_code=202)
def collect(request: CollectionRequest, background_tasks: BackgroundTasks):
    try:
        profile_url, account_id = resolve_profile_url(request.profile_url)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    job, created = create_collection_job(profile_url, account_id)
    if created:
        background_tasks.add_task(run_collection_job, job["task_id"])
    return job


@router.get("/collector/status")
def get_collector_status():
    return collector_status()


@router.post("/collector/login")
def collector_login():
    try:
        return launch_collector_login()
    except CrawlerCliError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/collect/{task_id}")
def collection_status(task_id: str):
    job = get_collection_job(task_id)
    if not job:
        raise HTTPException(404, "采集任务不存在或后端已重启")
    return job


@router.post("/materials", status_code=202)
def process_materials(request: MaterialRequest, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    if not db.get(DouyinAccount, request.account_id):
        raise HTTPException(404, "账号不存在，请先解析账号")
    existing_ids = set(
        db.scalars(
            select(DouyinVideo.video_id).where(
                DouyinVideo.account_id == request.account_id,
                DouyinVideo.profile_status == "current",
                DouyinVideo.video_id.in_(request.video_ids),
            )
        ).all()
    )
    missing = [video_id for video_id in request.video_ids if video_id not in existing_ids]
    if missing:
        raise HTTPException(422, f"所选作品不属于当前账号：{', '.join(missing[:3])}")
    try:
        job, created = create_material_job(
            request.account_id,
            request.video_ids,
            request.action,
            request.download_concurrency,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if created:
        background_tasks.add_task(run_material_job, job["task_id"])
    return job


@router.get("/materials/{task_id}")
def material_status(task_id: str):
    job = get_material_job(task_id)
    if not job:
        raise HTTPException(404, "素材任务不存在或后端已重启")
    return job


@router.get("/materials-config")
def material_config():
    return {
        "download_concurrency": DOWNLOAD_CONCURRENCY,
        "download_concurrency_options": DOWNLOAD_CONCURRENCY_OPTIONS,
        "download_retry": DOWNLOAD_RETRY,
        "audio_extract_concurrency": AUDIO_EXTRACT_CONCURRENCY,
        "asr_batch_size": ASR_BATCH_SIZE,
    }


@router.get("/videos")
def videos(account_id: str | None = None, db: Session = Depends(get_db)):
    query = select(DouyinVideo).where(DouyinVideo.profile_status == "current").order_by(DouyinVideo.collected_at, DouyinVideo.video_id)
    if account_id:
        query = query.where(DouyinVideo.account_id == account_id)
    output = []
    for row in db.scalars(query).all():
        data = video_payload(row)
        analysis = db.scalar(select(DouyinVideoAnalysis).where(DouyinVideoAnalysis.video_id == row.video_id))
        transcript = db.get(DouyinTranscript, row.video_id)
        data.update({"performance_score": analysis.performance_score if analysis else None, "performance_level": analysis.performance_level if analysis else None, "performance_rank": analysis.performance_rank if analysis else None, "analysis_status": analysis.analysis_status if analysis else "pending", "content_type": analysis.content_type if analysis else None, "dialogue_status": transcript.dialogue_status if transcript else "pending"})
        output.append(data)
    return output


@router.get("/videos/{video_id}/transcript")
def transcript(video_id: str, db: Session = Depends(get_db)):
    row = db.get(DouyinTranscript, video_id)
    if not row:
        raise HTTPException(404, "该作品尚无 ASR 结果")
    return transcript_payload(row)


@router.post("/videos/{video_id}/dialogue")
def generate_dialogue(video_id: str, force: bool = False, db: Session = Depends(get_db)):
    row = db.get(DouyinTranscript, video_id)
    if not row:
        raise HTTPException(404, "该作品尚无 ASR 结果")
    if row.dialogue_json and not force:
        payload = transcript_payload(row)
        if payload["dialogue"]:
            return payload

    settings = load_deepseek_settings()
    if not settings.configured:
        raise HTTPException(503, "DeepSeek 未配置，请先运行 configure-deepseek.bat 录入密钥。")
    row.dialogue_status = "processing"
    row.dialogue_error = None
    db.add(row)
    db.commit()
    try:
        draft = organize_dialogue(row.raw_text, row.timestamp_text, settings)
    except httpx.TimeoutException as exc:
        detail, status = "DeepSeek 整理对白超时，请稍后重试。", 504
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        if code in (401, 403):
            detail = "DeepSeek 密钥无效或无权限，请重新配置。"
        elif code == 429:
            detail = "DeepSeek 请求过多或额度不足，请稍后重试。"
        else:
            detail = f"DeepSeek 服务返回错误（HTTP {code}）。"
        status = 502
    except (ValueError, KeyError) as exc:
        detail, status = f"对白整理结果不完整：{exc}", 502
    else:
        row.dialogue_json = draft.model_dump_json()
        row.dialogue_status = "success"
        row.dialogue_model = settings.model
        row.dialogue_error = None
        row.dialogue_updated_at = datetime.utcnow()
        db.add(row)
        db.commit()
        db.refresh(row)
        return transcript_payload(row)

    row.dialogue_status = "failed"
    row.dialogue_error = detail
    row.dialogue_updated_at = datetime.utcnow()
    db.add(row)
    db.commit()
    raise HTTPException(status, detail)
