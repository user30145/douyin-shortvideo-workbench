import threading
import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.analysis import DouyinAccountAnalysis, DouyinVideoAnalysis
from app.models.douyin import DouyinAccount, DouyinTranscript, DouyinVideo
from app.services.local_content_analyzer import aggregate_patterns, analyze_video, dumps
from app.services.performance_score import calculate


_jobs: dict[str, dict] = {}
_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _update(task_id: str, **changes) -> None:
    with _lock:
        _jobs[task_id].update(changes)


def get_content_job(task_id: str) -> dict | None:
    with _lock:
        job = _jobs.get(task_id)
        return dict(job) if job else None


def create_content_job(account_id: str) -> tuple[dict, bool]:
    with _lock:
        active = next((job for job in _jobs.values() if job["account_id"] == account_id and job["status"] in {"pending", "processing"}), None)
        if active:
            return dict(active), False
        task_id = str(uuid.uuid4())
        job = {
            "task_id": task_id,
            "account_id": account_id,
            "status": "pending",
            "stage": "等待开始",
            "total_count": 0,
            "completed_count": 0,
            "failed_count": 0,
            "current_video_id": None,
            "items": [],
            "analysis_method": "local-rules-v1",
            "created_at": _now(),
            "started_at": None,
            "finished_at": None,
        }
        _jobs[task_id] = job
        return dict(job), True


def _score_videos(db, videos: list[DouyinVideo]) -> dict[str, dict]:
    scores = calculate([{
        "video_id": video.video_id,
        "like_count": video.like_count,
        "comment_count": video.comment_count,
        "favorite_count": video.favorite_count,
        "share_count": video.share_count,
        "publish_time": video.publish_time,
        "duration": video.duration,
    } for video in videos])
    output = {score["video_id"]: score for score in scores}
    for score in scores:
        analysis = db.scalar(select(DouyinVideoAnalysis).where(DouyinVideoAnalysis.video_id == score["video_id"])) or DouyinVideoAnalysis(video_id=score["video_id"])
        analysis.performance_score = score["score"]
        analysis.performance_level = score["level"]
        analysis.performance_rank = score.get("rank")
        analysis.score_coverage = score["coverage"]
        analysis.score_detail_json = dumps(score["detail"])
        db.add(analysis)
    db.commit()
    return output


def run_content_job(task_id: str) -> None:
    job = get_content_job(task_id)
    if not job or job["status"] != "pending":
        return
    db = SessionLocal()
    try:
        account = db.get(DouyinAccount, job["account_id"])
        if not account:
            raise RuntimeError("账号不存在，请先在第一页解析账号")
        videos = db.scalars(select(DouyinVideo).where(
            DouyinVideo.account_id == job["account_id"],
            DouyinVideo.profile_status == "current",
        ).order_by(DouyinVideo.collected_at, DouyinVideo.video_id)).all()
        ready = [(video, db.get(DouyinTranscript, video.video_id)) for video in videos]
        ready = [(video, transcript) for video, transcript in ready if transcript and transcript.raw_text.strip()]
        if not ready:
            raise RuntimeError("当前账号没有可分析文本，请先在第一页完成视频转文本")
        scores = _score_videos(db, videos)
        _update(task_id, status="processing", stage="正在分析单条作品结构", total_count=len(ready), started_at=_now())
        rows = []
        items = []
        failed = 0
        for index, (video, transcript) in enumerate(ready, 1):
            _update(task_id, current_video_id=video.video_id, stage=f"正在分析 {index}/{len(ready)}")
            analysis_row = db.scalar(select(DouyinVideoAnalysis).where(DouyinVideoAnalysis.video_id == video.video_id)) or DouyinVideoAnalysis(video_id=video.video_id)
            try:
                analysis_row.analysis_status = "processing"
                db.add(analysis_row)
                db.commit()
                result = analyze_video(transcript.raw_text, transcript.timestamp_text, video.duration)
                analysis_row.content_summary = result["content_summary"]
                analysis_row.content_type = result["content_type"]
                analysis_row.themes_json = dumps(result["themes"])
                analysis_row.characters_json = dumps(result["characters"])
                analysis_row.structure_json = dumps(result["structure"])
                analysis_row.rhythm_json = dumps({"emotion_progression": result["emotion_progression"], **result["rhythm"]})
                analysis_row.content_structure_score_json = dumps(result["content_structure_scores"])
                analysis_row.reusable_patterns_json = dumps(result["reusable_patterns"])
                analysis_row.analysis_model = "local-rules-v1"
                analysis_row.analysis_status = "success"
                analysis_row.error_message = None
                analysis_row.selection_reason = "当前账号已完成 ASR 的真实作品"
                db.add(analysis_row)
                db.commit()
                rows.append({"video_id": video.video_id, "title": video.title, "analysis": result})
                items.append({"video_id": video.video_id, "status": "success", "error_message": None})
            except Exception as exc:
                failed += 1
                analysis_row.analysis_status = "failed"
                analysis_row.error_message = str(exc)
                db.add(analysis_row)
                db.commit()
                items.append({"video_id": video.video_id, "status": "failed", "error_message": str(exc)})
            _update(task_id, completed_count=index - failed, failed_count=failed, items=list(items))

        _update(task_id, stage="正在汇总账号规律", current_video_id=None)
        high_ids = {video_id for video_id, score in scores.items() if score["level"] == "高表现"}
        portrait = aggregate_patterns(rows, high_ids)
        aggregate = db.scalar(select(DouyinAccountAnalysis).where(DouyinAccountAnalysis.account_id == job["account_id"], DouyinAccountAnalysis.analysis_version == "v0.3")) or DouyinAccountAnalysis(account_id=job["account_id"], analysis_version="v0.3")
        levels = {name: sum(score["level"] == name for score in scores.values()) for name in ("高表现", "中表现", "低表现")}
        durations = [video.duration for video in videos if video.duration is not None]
        aggregate.portrait_json = dumps(portrait)
        aggregate.statistics_json = dumps({
            "dataset_size": len(videos),
            "transcribed_count": len(ready),
            "semantic_analyzed_count": len(rows),
            "semantic_failed_count": failed,
            "performance_levels": levels,
            "average_duration_seconds": round(sum(durations) / len(durations), 2) if durations else None,
            "basis": "账号内相对互动表现 + 本地规则内容分析",
        })
        aggregate.high_performance_video_ids_json = dumps(sorted(high_ids))
        aggregate.learning_sample_video_ids_json = dumps([row["video_id"] for row in rows])
        aggregate.generated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.add(aggregate)
        db.commit()
        status = "success" if failed == 0 else "partial" if rows else "failed"
        _update(task_id, status=status, stage="内容规律已生成" if rows else "内容分析失败", completed_count=len(rows), failed_count=failed, finished_at=_now())
    except Exception as exc:
        _update(task_id, status="failed", stage="内容分析失败", error_message=str(exc), finished_at=_now())
    finally:
        db.close()
