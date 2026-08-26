import subprocess
import sys
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.douyin import DouyinVideo
from app.services.crawlercli_collector import CrawlerCliError, collect_with_crawlercli


ROOT = Path(__file__).resolve().parents[3]
_jobs: dict[str, dict] = {}
_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _update(task_id: str, **changes) -> None:
    with _lock:
        _jobs[task_id].update(changes)


def get_collection_job(task_id: str) -> dict | None:
    with _lock:
        job = _jobs.get(task_id)
        return dict(job) if job else None


def create_collection_job(profile_url: str, account_id: str) -> tuple[dict, bool]:
    with _lock:
        active = next(
            (
                job
                for job in _jobs.values()
                if job["account_id"] == account_id and job["status"] in {"pending", "processing"}
            ),
            None,
        )
        if active:
            return dict(active), False
        task_id = str(uuid.uuid4())
        job = {
            "task_id": task_id,
            "account_id": account_id,
            "profile_url": profile_url,
            "status": "pending",
            "stage": "等待开始",
            "created_at": _now(),
            "started_at": None,
            "finished_at": None,
            "collected_count": 0,
            "total_count": None,
            "created_count": 0,
            "updated_count": 0,
            "discarded_count": 0,
            "collector": "crawlercli",
            "error_code": None,
            "error_message": None,
        }
        _jobs[task_id] = job
        return dict(job), True


def _account_video_count(account_id: str) -> int:
    db = SessionLocal()
    try:
        return len(list(db.scalars(select(DouyinVideo.video_id).where(
            DouyinVideo.account_id == account_id,
            DouyinVideo.profile_status == "current",
        )).all()))
    finally:
        db.close()


def collection_command(profile_url: str) -> list[str]:
    return [
        sys.executable,
        str(ROOT / "scripts" / "collect_douyin.py"),
        "--profile-url",
        profile_url,
        "--metadata-only",
    ]


def run_collection_job(task_id: str) -> None:
    job = get_collection_job(task_id)
    if not job or job["status"] != "pending":
        return
    _update(task_id, status="processing", stage="正在启动快速采集器", started_at=_now())

    def progress(stage: str, count: int | None, total: int | None) -> None:
        changes = {"stage": stage}
        if count is not None:
            changes["collected_count"] = count
        if total is not None:
            changes["total_count"] = total
        _update(task_id, **changes)

    fast_error: CrawlerCliError | None = None
    try:
        fast_result = collect_with_crawlercli(job["profile_url"], job["account_id"], progress)
        if not fast_result["needs_fallback"]:
            stage = (
                f"采集完成：新增 {fast_result['created_count']} 条，"
                f"更新 {fast_result['updated_count']} 条"
            )
            if fast_result["discarded_count"]:
                stage += f"，过滤 {fast_result['discarded_count']} 条非本账号作品"
            _update(
                task_id,
                status="success",
                stage=stage,
                collector="crawlercli",
                collected_count=fast_result["collected_count"],
                total_count=fast_result["total_count"],
                created_count=fast_result["created_count"],
                updated_count=fast_result["updated_count"],
                discarded_count=fast_result["discarded_count"],
                finished_at=_now(),
            )
            return
        reason = "作品超过快速采集上限" if fast_result["limit_reached"] else "部分字段需要继续补全"
        _update(task_id, stage=f"{reason}，正在使用备用采集器", collector="crawlercli+fallback")
    except CrawlerCliError as exc:
        fast_error = exc
        _update(
            task_id,
            stage="快速采集器暂不可用，正在尝试备用采集器",
            collector="fallback",
            error_code=exc.code,
        )

    command = collection_command(job["profile_url"])
    try:
        result = subprocess.run(
            command,
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode:
            detail = (result.stderr or result.stdout or "采集进程异常退出").strip()
            if fast_error:
                raise RuntimeError(f"{fast_error}；备用采集器失败：{detail[-1600:]}")
            raise RuntimeError(detail[-3000:])
        count = _account_video_count(job["account_id"])
        _update(
            task_id,
            status="success",
            stage="采集完成",
            collected_count=count,
            total_count=count,
            finished_at=_now(),
            error_code=None,
        )
    except Exception as exc:
        _update(
            task_id,
            status="failed",
            stage="采集失败",
            error_code=fast_error.code if fast_error else "COLLECTION_FAILED",
            error_message=str(exc),
            finished_at=_now(),
        )
