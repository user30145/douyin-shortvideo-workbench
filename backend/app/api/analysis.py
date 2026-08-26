import json
from typing import Literal
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.analysis import DouyinAccountAnalysis, DouyinKeyframe, DouyinMechanismDecision, DouyinVideoAnalysis
from app.models.douyin import DouyinAccount, DouyinTranscript, DouyinVideo
from app.services.content_analysis_jobs import create_content_job, get_content_job, run_content_job
from app.services.mechanism_candidates import build_candidates, candidate_json
from app.services.performance_score import calculate
from app.services.workbench_evidence import evidence_quality, interaction_evidence, narrative_evidence, reuse_assessment, speech_evidence

router = APIRouter(prefix="/douyin", tags=["analysis"])


class ScoreAccountRequest(BaseModel):
    account_id: str


class MechanismDecisionRequest(BaseModel):
    account_id: str
    user_decision: Literal["undecided", "adopt", "test_pool", "mechanism_only", "rejected"]
    user_note: str | None = None


def decode(value):
    return json.loads(value) if value else None


def mechanism_candidates(db: Session, account_id: str) -> tuple[list[dict], DouyinAccountAnalysis]:
    aggregate = db.scalar(
        select(DouyinAccountAnalysis)
        .where(DouyinAccountAnalysis.account_id == account_id)
        .order_by(DouyinAccountAnalysis.generated_at.desc())
    )
    portrait = decode(aggregate.portrait_json) if aggregate else None
    if not aggregate or not portrait or not portrait.get("patterns"):
        raise HTTPException(404, "尚未生成候选机制，请先执行内容分析")
    videos = db.scalars(select(DouyinVideo).where(
        DouyinVideo.account_id == account_id,
        DouyinVideo.profile_status == "current",
    )).all()
    context = {}
    for video in videos:
        analysis = db.scalar(select(DouyinVideoAnalysis).where(DouyinVideoAnalysis.video_id == video.video_id))
        detail = decode(analysis.score_detail_json) if analysis else {}
        context[video.video_id] = {
            "title": video.title,
            "original_url": video.original_url,
            "performance_score": analysis.performance_score if analysis else None,
            "performance_level": analysis.performance_level if analysis else None,
            "metric_percentiles": {
                metric: values.get("percentile") if values else None
                for metric, values in (detail or {}).items()
            },
        }
    candidates = build_candidates(portrait, context)
    decisions = {
        row.mechanism_id: row
        for row in db.scalars(
            select(DouyinMechanismDecision).where(DouyinMechanismDecision.account_id == account_id)
        ).all()
    }
    for candidate in candidates:
        decision = decisions.get(candidate["mechanism_id"])
        if decision:
            candidate["user_decision"] = decision.user_decision
            candidate["user_note"] = decision.user_note
    return candidates, aggregate


@router.post("/account-analysis/score")
def score_account(request: ScoreAccountRequest, db: Session = Depends(get_db)):
    account = db.get(DouyinAccount, request.account_id)
    if not account:
        raise HTTPException(404, "账号不存在，请先在第一页解析账号")
    videos = db.scalars(
        select(DouyinVideo)
        .where(
            DouyinVideo.account_id == request.account_id,
            DouyinVideo.profile_status == "current",
        )
        .order_by(DouyinVideo.collected_at, DouyinVideo.video_id)
    ).all()
    if not videos:
        raise HTTPException(422, "当前账号没有可评分作品")
    scores = calculate([
        {
            "video_id": video.video_id,
            "like_count": video.like_count,
            "comment_count": video.comment_count,
            "favorite_count": video.favorite_count,
            "share_count": video.share_count,
            "publish_time": video.publish_time,
            "duration": video.duration,
        }
        for video in videos
    ])
    for score in scores:
        analysis = db.scalar(select(DouyinVideoAnalysis).where(DouyinVideoAnalysis.video_id == score["video_id"])) or DouyinVideoAnalysis(video_id=score["video_id"])
        analysis.performance_score = score["score"]
        analysis.performance_level = score["level"]
        analysis.performance_rank = score.get("rank")
        analysis.score_coverage = score["coverage"]
        analysis.score_detail_json = json.dumps(score["detail"], ensure_ascii=False)
        db.add(analysis)
    ranked = sorted((score for score in scores if score.get("rank") is not None), key=lambda score: score["rank"])
    levels = {name: sum(score["level"] == name for score in scores) for name in ("高表现", "中表现", "低表现")}
    aggregate = db.scalar(
        select(DouyinAccountAnalysis).where(
            DouyinAccountAnalysis.account_id == request.account_id,
            DouyinAccountAnalysis.analysis_version == "v0.3",
        )
    ) or DouyinAccountAnalysis(account_id=request.account_id, analysis_version="v0.3")
    durations = [video.duration for video in videos if video.duration is not None]
    aggregate.statistics_json = json.dumps({
        "dataset_size": len(videos),
        "scored_count": len(ranked),
        "unscored_count": len(videos) - len(ranked),
        "performance_levels": levels,
        "average_duration_seconds": round(sum(durations) / len(durations), 2) if durations else None,
        "basis": "账号内相对表现；不包含播放量、留存率或增长率",
    }, ensure_ascii=False)
    aggregate.high_performance_video_ids_json = json.dumps(
        [score["video_id"] for score in ranked if score["level"] == "高表现"], ensure_ascii=False
    )
    db.add(aggregate)
    db.commit()
    return {"account_id": request.account_id, "scored_count": len(ranked), "performance_levels": levels}


@router.post("/account-analysis/run", status_code=202)
def run_account_analysis(request: ScoreAccountRequest, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    if not db.get(DouyinAccount, request.account_id):
        raise HTTPException(404, "账号不存在，请先在第一页解析账号")
    transcript_count = db.scalar(
        select(func.count(DouyinTranscript.video_id))
        .join(DouyinVideo, DouyinVideo.video_id == DouyinTranscript.video_id)
        .where(
            DouyinVideo.account_id == request.account_id,
            DouyinVideo.profile_status == "current",
        )
    ) or 0
    if not transcript_count:
        raise HTTPException(422, "当前账号没有可分析文本，请先在第一页完成视频转文本")
    job, created = create_content_job(request.account_id)
    if created:
        background_tasks.add_task(run_content_job, job["task_id"])
    return job


@router.get("/account-analysis/jobs/{task_id}")
def account_analysis_status(task_id: str):
    job = get_content_job(task_id)
    if not job:
        raise HTTPException(404, "内容分析任务不存在或后端已重启")
    return job


@router.get("/account-analysis/mechanisms")
def list_mechanisms(account_id: str, db: Session = Depends(get_db)):
    if not db.get(DouyinAccount, account_id):
        raise HTTPException(404, "账号不存在")
    candidates, aggregate = mechanism_candidates(db, account_id)
    system_counts = {name: sum(item["system_recommendation"] == name for item in candidates) for name in ("recommended", "test", "mechanism_only", "insufficient", "not_recommended")}
    user_counts = {name: sum(item["user_decision"] == name for item in candidates) for name in ("undecided", "adopt", "test_pool", "mechanism_only", "rejected")}
    return {
        "account_id": account_id,
        "analysis_method": "抖音账号内互动关联 + 本地内容结构分析",
        "generated_at": aggregate.generated_at,
        "limitations": ["缺少播放量", "缺少完播率", "缺少平均观看时长", "系统建议不是因果结论"],
        "system_counts": system_counts,
        "user_counts": user_counts,
        "candidates": candidates,
    }


@router.get("/account-analysis/workbench")
def analysis_workbench(account_id: str, db: Session = Depends(get_db)):
    """Return the compact field + transcript dataset used by the second page."""
    if not db.get(DouyinAccount, account_id):
        raise HTTPException(404, "账号不存在")
    videos = db.scalars(
        select(DouyinVideo)
        .where(
            DouyinVideo.account_id == account_id,
            DouyinVideo.profile_status == "current",
        )
        .order_by(DouyinVideo.collected_at, DouyinVideo.video_id)
    ).all()
    scores = calculate([
        {
            "video_id": video.video_id,
            "like_count": video.like_count,
            "comment_count": video.comment_count,
            "favorite_count": video.favorite_count,
            "share_count": video.share_count,
            "publish_time": video.publish_time,
            "duration": video.duration,
        }
        for video in videos
    ])
    score_by_id = {item["video_id"]: item for item in scores}
    works = []
    for video in videos:
        analysis = db.scalar(select(DouyinVideoAnalysis).where(DouyinVideoAnalysis.video_id == video.video_id))
        transcript = db.get(DouyinTranscript, video.video_id)
        score = score_by_id.get(video.video_id, {})
        patterns = decode(analysis.reusable_patterns_json) if analysis else []
        pattern_map = {
            item.get("category"): {
                "name": item.get("pattern"),
                "description": item.get("description"),
                "evidence": item.get("evidence"),
            }
            for item in (patterns or [])
            if item.get("category")
        }
        rhythm = decode(analysis.rhythm_json) if analysis else {}
        quality = evidence_quality(video, transcript, analysis, score)
        interaction = interaction_evidence(score)
        speech = speech_evidence(
            transcript.timestamp_text if transcript else None,
            video.duration,
            rhythm,
            transcript.dialogue_json if transcript else None,
            transcript.raw_text if transcript else None,
        )
        narrative = narrative_evidence(pattern_map, rhythm)
        reuse = reuse_assessment(narrative, speech, quality, video.duration)
        works.append({
            "video_id": video.video_id,
            "title": video.title,
            "publish_time": video.publish_time,
            "original_url": video.original_url,
            "duration": video.duration,
            "metrics": {
                "like_count": video.like_count,
                "comment_count": video.comment_count,
                "favorite_count": video.favorite_count,
                "share_count": video.share_count,
            },
            "performance_score": score.get("score"),
            "performance_level": score.get("level"),
            "performance_rank": score.get("rank"),
            "score_coverage": score.get("coverage"),
            "interaction_evidence": interaction,
            "speech_evidence": speech,
            "narrative_evidence": narrative,
            "evidence_quality": quality,
            "reuse_assessment": reuse,
            "analysis_status": analysis.analysis_status if analysis else "pending",
            "content_type": analysis.content_type if analysis else None,
            "summary": analysis.content_summary if analysis else None,
            "patterns": pattern_map,
            "text_stats": {
                "text_characters": (rhythm or {}).get("text_characters"),
                "characters_per_minute": (rhythm or {}).get("characters_per_minute"),
                "sentence_count": (rhythm or {}).get("sentence_count"),
                "conflict_keyword_hits": (rhythm or {}).get("conflict_keyword_hits"),
                "reversal_keyword_hits": (rhythm or {}).get("reversal_keyword_hits"),
            },
            "raw_text": transcript.raw_text if transcript else None,
        })

    group_counts = {
        level: sum(item.get("performance_level") == level for item in works)
        for level in ("高表现", "中表现", "低表现")
    }
    evidence_grade_counts = {
        grade: sum(item.get("evidence_quality", {}).get("grade") == grade for item in works)
        for grade in ("A", "B", "C", "D")
    }
    reuse_counts = {
        label: sum(item.get("reuse_assessment", {}).get("label") == label for item in works)
        for label in ("适合拆解", "进入测试", "暂不优先")
    }
    grouped: dict[tuple[str, str], dict] = {}
    for work in works:
        for category, pattern in work["patterns"].items():
            name = pattern.get("name")
            if not name:
                continue
            item = grouped.setdefault((category, name), {
                "category": category,
                "name": name,
                "description": pattern.get("description"),
                "counts": {"高表现": 0, "中表现": 0, "低表现": 0},
                "evidence": [],
                "counterexamples": [],
            })
            level = work.get("performance_level")
            if level in item["counts"]:
                item["counts"][level] += 1
            source = {
                "video_id": work["video_id"],
                "title": work.get("title"),
                "performance_level": level,
                "performance_score": work.get("performance_score"),
                "original_url": work.get("original_url"),
                "evidence": pattern.get("evidence"),
            }
            if level == "高表现" and len(item["evidence"]) < 3:
                item["evidence"].append(source)
            elif level == "低表现" and len(item["counterexamples"]) < 3:
                item["counterexamples"].append(source)

    comparisons = []
    high_total = group_counts["高表现"]
    low_total = group_counts["低表现"]
    for item in grouped.values():
        high_count = item["counts"]["高表现"]
        low_count = item["counts"]["低表现"]
        high_rate = high_count / high_total if high_total else 0
        low_rate = low_count / low_total if low_total else 0
        difference = high_rate - low_rate
        if high_count >= 2 and difference >= .25:
            verdict, verdict_label = "recommended", "推荐复用"
        elif high_count >= 1 and difference >= .10:
            verdict, verdict_label = "test", "建议测试"
        elif low_count >= 2 and difference <= -.15:
            verdict, verdict_label = "not_recommended", "不建议使用"
        else:
            verdict, verdict_label = "inconclusive", "暂不能判断"
        confidence = "高" if high_count >= 3 and low_total >= 3 and abs(difference) >= .30 else "中" if high_count >= 2 and low_total >= 2 and abs(difference) >= .15 else "低"
        comparisons.append({
            **item,
            "high_rate": round(high_rate, 3),
            "low_rate": round(low_rate, 3),
            "difference": round(difference, 3),
            "verdict": verdict,
            "verdict_label": verdict_label,
            "confidence": confidence,
        })
    verdict_order = {"recommended": 0, "test": 1, "inconclusive": 2, "not_recommended": 3}
    comparisons.sort(key=lambda item: (verdict_order[item["verdict"]], -item["difference"], item["category"], item["name"]))
    works.sort(key=lambda item: (item["performance_rank"] is None, item["performance_rank"] or 10**9, item["video_id"]))
    return {
        "account_id": account_id,
        "basis": "公开互动的账号内相对表现与发布时间校正 + ASR叙事结构 + 本地对白节奏",
        "limitations": ["不包含播放量、完播率与观看时长", "未使用视频画面", "规律属于账号内关联判断，不代表因果关系"],
        "summary": {
            "work_count": len(videos),
            "transcript_count": sum(bool(item.get("raw_text")) for item in works),
            "analyzed_count": sum(item.get("analysis_status") == "success" for item in works),
            "group_counts": group_counts,
            "evidence_grade_counts": evidence_grade_counts,
            "reuse_counts": reuse_counts,
        },
        "works": works,
        "comparisons": comparisons,
    }


@router.get("/account-analysis/workbench-status")
def analysis_workbench_status():
    return {"ready": True, "version": "evidence-ledger-v7-non-multimodal"}


@router.patch("/account-analysis/mechanisms/{mechanism_id}")
def decide_mechanism(mechanism_id: str, request: MechanismDecisionRequest, db: Session = Depends(get_db)):
    candidates, _ = mechanism_candidates(db, request.account_id)
    candidate = next((item for item in candidates if item["mechanism_id"] == mechanism_id), None)
    if not candidate:
        raise HTTPException(404, "候选机制不存在，可能需要重新执行内容分析")
    row = db.scalar(
        select(DouyinMechanismDecision).where(
            DouyinMechanismDecision.account_id == request.account_id,
            DouyinMechanismDecision.mechanism_id == mechanism_id,
        )
    ) or DouyinMechanismDecision(
        account_id=request.account_id,
        mechanism_id=mechanism_id,
        candidate_json=candidate_json(candidate),
    )
    row.user_decision = request.user_decision
    row.user_note = request.user_note.strip() if request.user_note else None
    row.candidate_json = candidate_json(candidate)
    db.add(row)
    db.commit()
    return {"mechanism_id": mechanism_id, "user_decision": row.user_decision, "user_note": row.user_note}


@router.get("/account-analysis/strategy-library")
def strategy_library(account_id: str, db: Session = Depends(get_db)):
    candidates, _ = mechanism_candidates(db, account_id)
    selected = [item for item in candidates if item["user_decision"] in {"adopt", "test_pool", "mechanism_only"}]
    return {
        "account_id": account_id,
        "strategy_count": len(selected),
        "strategies": [
            {
                "strategy_id": item["mechanism_id"],
                "strategy_name": item["name"],
                "category": item["category"],
                "decision": item["user_decision"],
                "confidence": item["confidence"],
                "score": item["total_score"],
                "formula": item["formula"],
                "reusable_core": item["reusable_core"],
                "must_change": item["must_change"],
                "forbidden_copy": item["forbidden_copy"],
                "test_hypothesis": item["test_hypothesis"],
                "evidence_video_ids": [source["video_id"] for source in item["evidence"]],
                "counterexample_video_ids": [source["video_id"] for source in item["counterexamples"]],
            }
            for item in selected
        ],
    }


@router.get("/videos/{video_id}/analysis")
def video_analysis(video_id: str, db: Session = Depends(get_db)):
    video = db.get(DouyinVideo, video_id)
    if not video: raise HTTPException(404, "作品不存在")
    analysis = db.scalar(select(DouyinVideoAnalysis).where(DouyinVideoAnalysis.video_id == video_id))
    transcript = db.get(DouyinTranscript, video_id)
    frames = db.scalars(select(DouyinKeyframe).where(DouyinKeyframe.video_id == video_id).order_by(DouyinKeyframe.sort_order)).all()
    if not analysis: raise HTTPException(404, "作品尚未进入分析队列")
    return {
        "video": {column.name: getattr(video, column.name) for column in video.__table__.columns},
        "asr": {"raw_text": transcript.raw_text, "timestamp_text": transcript.timestamp_text} if transcript else None,
        "analysis": {**{column.name: getattr(analysis, column.name) for column in analysis.__table__.columns}, "themes": decode(analysis.themes_json), "characters": decode(analysis.characters_json), "structure": decode(analysis.structure_json), "rhythm": decode(analysis.rhythm_json), "score_detail": decode(analysis.score_detail_json), "content_structure_scores": decode(analysis.content_structure_score_json), "reusable_patterns": decode(analysis.reusable_patterns_json)},
        "keyframes": [{column.name: getattr(frame, column.name) for column in frame.__table__.columns} for frame in frames],
    }


@router.get("/account-analysis")
def account_analysis(account_id: str | None = None, db: Session = Depends(get_db)):
    query = select(DouyinAccountAnalysis).order_by(DouyinAccountAnalysis.generated_at.desc())
    if account_id:
        query = query.where(DouyinAccountAnalysis.account_id == account_id)
    row = db.scalar(query)
    if not row: raise HTTPException(404, "账号画像尚未生成")
    return {"portrait": decode(row.portrait_json), "statistics": decode(row.statistics_json), "high_performance_video_ids": decode(row.high_performance_video_ids_json), "learning_sample_video_ids": decode(row.learning_sample_video_ids_json), "analysis_version": row.analysis_version, "generated_at": row.generated_at}
