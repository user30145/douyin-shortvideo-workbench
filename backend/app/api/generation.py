import json
from datetime import datetime
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.writing import WritingProject, WritingReview
from app.services.text_generation import (
    TimelineGenerationRequest,
    TimelineGenerationResponse,
    generate_timeline,
    load_deepseek_settings,
)


router = APIRouter(prefix="/generation", tags=["generation"])


class ProjectSaveRequest(BaseModel):
    account_id: str = Field(min_length=1, max_length=160)
    project: dict[str, Any]

    @model_validator(mode="after")
    def validate_project(self):
        project_id = str(self.project.get("projectId", "")).strip()
        if not project_id or len(project_id) > 160:
            raise ValueError("projectId 无效")
        payload_size = len(json.dumps(self.project, ensure_ascii=False))
        if payload_size > 2_000_000:
            raise ValueError("项目内容超过本地保存上限")
        return self


class ReviewSaveRequest(BaseModel):
    account_id: str = Field(min_length=1, max_length=160)
    project_id: str = Field(min_length=1, max_length=160)
    logic_confirmed: bool = False
    risk_confirmed: bool = False
    wording_confirmed: bool = False
    note: str = Field(default="", max_length=10_000)
    decision: Literal["draft", "changes", "approved"] = "draft"


def _project_payload(row: WritingProject) -> dict[str, Any]:
    try:
        payload = json.loads(row.payload_json)
    except json.JSONDecodeError:
        payload = {}
    payload["projectId"] = row.project_id
    payload["title"] = payload.get("title") or row.title
    payload["updatedAt"] = row.updated_at.isoformat()
    payload["revision"] = row.revision
    return payload


def _review_payload(row: WritingReview | None, project_id: str) -> dict[str, Any]:
    if not row:
        return {
            "projectId": project_id,
            "logicConfirmed": False,
            "riskConfirmed": False,
            "wordingConfirmed": False,
            "note": "",
            "decision": "draft",
            "updatedAt": "",
            "hasApprovedSnapshot": False,
        }
    return {
        "projectId": row.project_id,
        "logicConfirmed": row.logic_confirmed,
        "riskConfirmed": row.risk_confirmed,
        "wordingConfirmed": row.wording_confirmed,
        "note": row.note,
        "decision": row.decision,
        "updatedAt": row.updated_at.isoformat(),
        "hasApprovedSnapshot": bool(row.approved_payload_json),
    }


def _approval_blockers(project: dict[str, Any], request: ReviewSaveRequest) -> list[str]:
    blockers: list[str] = []
    if not (request.logic_confirmed and request.risk_confirmed and request.wording_confirmed):
        blockers.append("三项人工确认尚未全部完成")

    shots = project.get("shots")
    if not isinstance(shots, list) or not shots:
        return [*blockers, "还没有可审核的逐镜文字"]

    def number(value: Any) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    target_duration = number(project.get("targetDuration"))
    total_duration = sum(number(shot.get("duration")) for shot in shots if isinstance(shot, dict))
    if target_duration <= 0 or abs(total_duration - target_duration) > 0.001:
        blockers.append(f"当前总时长 {total_duration:g} 秒，与目标 {target_duration:g} 秒不一致")

    first = shots[0] if isinstance(shots[0], dict) else {}
    if number(first.get("duration")) > 3 or first.get("storyFunction") != "开场钩子":
        blockers.append("首镜需要在 1—3 秒内完成开场钩子")

    incomplete: list[int] = []
    dialogue_overruns: list[int] = []
    for index, shot in enumerate(shots, 1):
        if not isinstance(shot, dict):
            incomplete.append(index)
            continue
        if not all(str(shot.get(field, "")).strip() for field in ("scene", "visual", "action", "expression")) or not (
            str(shot.get("dialogue", "")).strip() or str(shot.get("sound", "")).strip()
        ):
            incomplete.append(index)
        spoken_length = sum("\u4e00" <= char <= "\u9fff" for char in str(shot.get("dialogue", "")))
        if spoken_length > max(1, int(number(shot.get("duration")) * 3)):
            dialogue_overruns.append(index)
    if incomplete:
        blockers.append(f"{len(incomplete)} 个镜头字段不完整")
    if dialogue_overruns:
        blockers.append(f"{len(dialogue_overruns)} 个镜头台词超过口播容量")

    character_names = {
        str(item.get("name", "")).strip()
        for item in project.get("characters", [])
        if isinstance(item, dict) and str(item.get("name", "")).strip()
    }
    unknown_speakers = sorted({
        str(shot.get("speaker", "")).strip()
        for shot in shots
        if isinstance(shot, dict)
        and str(shot.get("speaker", "")).strip()
        and str(shot.get("speaker", "")).strip() not in {"旁白", "画外音"}
        and str(shot.get("speaker", "")).strip() not in character_names
    })
    if unknown_speakers:
        blockers.append(f"人物表缺少说话人：{'、'.join(unknown_speakers)}")

    stages = {
        str(shot.get("storyFunction", "")).strip()
        for shot in shots
        if isinstance(shot, dict) and str(shot.get("storyFunction", "")).strip()
    }
    if len(stages) < 6:
        blockers.append(f"故事只覆盖 {len(stages)} 个叙事阶段")
    if len(str(project.get("synopsis", "")).strip()) < 60:
        blockers.append("故事梗概少于 60 字")
    return blockers


@router.get("/status")
def generation_status():
    settings = load_deepseek_settings()
    return {
        "configured": settings.configured,
        "model": settings.model,
        "project_persistence": "sqlite-v1",
        "review_snapshot": True,
    }


@router.get("/projects")
def list_projects(account_id: str = Query(min_length=1, max_length=160), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(WritingProject)
        .where(WritingProject.account_id == account_id, WritingProject.deleted_at.is_(None))
        .order_by(WritingProject.updated_at.desc())
    ).all()
    return [_project_payload(row) for row in rows]


@router.put("/projects/{project_id}")
def save_project(project_id: str, request: ProjectSaveRequest, db: Session = Depends(get_db)):
    payload_project_id = str(request.project.get("projectId", "")).strip()
    if project_id != payload_project_id:
        raise HTTPException(400, "路径中的项目 ID 与内容不一致")
    row = db.get(WritingProject, project_id)
    if row and row.account_id != request.account_id:
        raise HTTPException(409, "项目属于另一个账号")
    if row and row.deleted_at is not None:
        raise HTTPException(410, "项目已经删除，不能被旧的自动保存恢复")
    now = datetime.utcnow()
    payload = dict(request.project)
    payload["projectId"] = project_id
    payload["updatedAt"] = now.isoformat()
    if row:
        row.title = str(payload.get("title") or "未命名文字项目")[:200]
        row.payload_json = json.dumps(payload, ensure_ascii=False)
        row.revision += 1
        row.updated_at = now
    else:
        row = WritingProject(
            project_id=project_id,
            account_id=request.account_id,
            title=str(payload.get("title") or "未命名文字项目")[:200],
            payload_json=json.dumps(payload, ensure_ascii=False),
            revision=1,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
    db.commit()
    db.refresh(row)
    return _project_payload(row)


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(
    project_id: str,
    account_id: str = Query(min_length=1, max_length=160),
    db: Session = Depends(get_db),
):
    row = db.get(WritingProject, project_id)
    if not row or row.account_id != account_id:
        raise HTTPException(404, "项目不存在")
    review = db.get(WritingReview, project_id)
    if review:
        db.delete(review)
    row.title = "已删除项目"
    row.payload_json = "{}"
    row.deleted_at = datetime.utcnow()
    row.updated_at = row.deleted_at
    db.commit()
    return Response(status_code=204)


@router.get("/projects/{project_id}/review")
def get_review(
    project_id: str,
    account_id: str = Query(min_length=1, max_length=160),
    db: Session = Depends(get_db),
):
    project = db.get(WritingProject, project_id)
    if not project or project.account_id != account_id:
        raise HTTPException(404, "项目不存在")
    return _review_payload(db.get(WritingReview, project_id), project_id)


@router.get("/projects/{project_id}/approved")
def get_approved_project(
    project_id: str,
    account_id: str = Query(min_length=1, max_length=160),
    db: Session = Depends(get_db),
):
    review = db.get(WritingReview, project_id)
    if not review or review.account_id != account_id or not review.approved_payload_json:
        raise HTTPException(404, "这个项目还没有通过审核的定稿版本")
    try:
        return json.loads(review.approved_payload_json)
    except json.JSONDecodeError as exc:
        raise HTTPException(500, "定稿快照无法读取") from exc


@router.put("/projects/{project_id}/review")
def save_review(project_id: str, request: ReviewSaveRequest, db: Session = Depends(get_db)):
    if request.project_id != project_id:
        raise HTTPException(400, "路径中的项目 ID 与审核内容不一致")
    project = db.get(WritingProject, project_id)
    if not project or project.account_id != request.account_id:
        raise HTTPException(404, "项目不存在")
    if request.decision == "approved":
        try:
            project_payload = json.loads(project.payload_json)
        except json.JSONDecodeError as exc:
            raise HTTPException(500, "项目内容无法读取") from exc
        blockers = _approval_blockers(project_payload, request)
        if blockers:
            raise HTTPException(409, f"暂时不能通过定稿：{'；'.join(blockers)}")
    row = db.get(WritingReview, project_id)
    now = datetime.utcnow()
    if not row:
        row = WritingReview(project_id=project_id, account_id=request.account_id, created_at=now)
        db.add(row)
    row.logic_confirmed = request.logic_confirmed
    row.risk_confirmed = request.risk_confirmed
    row.wording_confirmed = request.wording_confirmed
    row.note = request.note
    row.decision = request.decision
    row.updated_at = now
    if request.decision == "approved":
        row.approved_payload_json = project.payload_json
    db.commit()
    db.refresh(row)
    return _review_payload(row, project_id)


@router.post("/timeline", response_model=TimelineGenerationResponse)
def timeline(request: TimelineGenerationRequest):
    settings = load_deepseek_settings()
    if not settings.configured:
        raise HTTPException(503, "DeepSeek 未配置。请双击项目根目录的 configure-deepseek.bat，录入已更换的新密钥。")
    try:
        return generate_timeline(request, settings)
    except httpx.TimeoutException as exc:
        raise HTTPException(504, "DeepSeek 生成超时，请稍后重试。") from exc
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if status in (401, 403):
            detail = "DeepSeek 密钥无效或无权限，请重新配置。"
        elif status == 429:
            detail = "DeepSeek 请求过多或额度不足，请稍后重试。"
        else:
            detail = f"DeepSeek 服务返回错误（HTTP {status}）。"
        raise HTTPException(502, detail) from exc
    except (ValueError, KeyError) as exc:
        raise HTTPException(502, f"生成结果结构不完整：{exc}") from exc
