import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import ANALYSIS_DIR  # noqa: E402
from app.db.session import Base, SessionLocal, engine  # noqa: E402
from app.models.analysis import DouyinAccountAnalysis, DouyinVideoAnalysis  # noqa: E402
from app.models.douyin import DouyinAccount, DouyinTranscript, DouyinVideo  # noqa: E402
from app.services.douyin_profile import safe_account_filename  # noqa: E402
from app.services.performance_score import calculate  # noqa: E402

SNAPSHOT_DIR = ANALYSIS_DIR / "snapshots"


def resolve_account_id(requested: str | None) -> str:
    db = SessionLocal()
    account = db.get(DouyinAccount, requested) if requested else db.query(DouyinAccount).order_by(DouyinAccount.collected_at.desc()).first()
    db.close()
    if not account:
        raise RuntimeError("没有可分析账号，请先在第一页解析账号")
    return account.account_id


def freeze_input(account_id: str) -> list[dict]:
    db = SessionLocal()
    videos = db.query(DouyinVideo).filter_by(account_id=account_id).order_by(DouyinVideo.collected_at, DouyinVideo.video_id).all()
    if not videos:
        db.close()
        raise RuntimeError("当前账号没有作品数据")
    frozen = []
    for video in videos:
        transcript = db.get(DouyinTranscript, video.video_id)
        video_path = Path(video.video_local_path) if video.video_local_path else None
        transcript_path = Path(transcript.raw_text_path) if transcript else None
        timestamp_path = Path(transcript.timestamp_text_path) if transcript else None
        paths_ready = bool(
            video_path and video_path.exists() and video_path.stat().st_size > 0
            and transcript_path and transcript_path.exists() and transcript_path.stat().st_size > 0
            and timestamp_path and timestamp_path.exists() and timestamp_path.stat().st_size > 0
        )
        timestamp_ready = bool(
            paths_ready
            and re.search(
                r"\d{2}:\d{2}:\d{2}\.\d{3} --> \d{2}:\d{2}:\d{2}\.\d{3}",
                timestamp_path.read_text(encoding="utf-8"),
            )
        )
        frozen.append({
            "video_id": video.video_id,
            "account_id": account_id,
            "title": video.title,
            "publish_time": video.publish_time,
            "original_url": video.original_url,
            "video_path": str(video_path) if video_path else None,
            "transcript_path": str(transcript_path) if transcript_path else None,
            "timestamp_path": str(timestamp_path) if timestamp_path else None,
            "analysis_ready": timestamp_ready,
        })
    db.close()
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    snapshot = SNAPSHOT_DIR / f"{safe_account_filename(account_id)}_input.json"
    snapshot.write_text(json.dumps(frozen, ensure_ascii=False, indent=2), encoding="utf-8")
    return frozen


def save_scores(manifest: list[dict]):
    db = SessionLocal()
    videos = [db.get(DouyinVideo, row["video_id"]) for row in manifest]
    score_input = [{"video_id": video.video_id, "like_count": video.like_count, "comment_count": video.comment_count, "favorite_count": video.favorite_count, "share_count": video.share_count} for video in videos if video]
    scores = calculate(score_input)
    for score in scores:
        analysis = db.query(DouyinVideoAnalysis).filter_by(video_id=score["video_id"]).one_or_none() or DouyinVideoAnalysis(video_id=score["video_id"])
        analysis.performance_score = score["score"]
        analysis.performance_level = score["level"]
        analysis.performance_rank = score.get("rank")
        analysis.score_coverage = score["coverage"]
        analysis.score_detail_json = json.dumps(score["detail"], ensure_ascii=False)
        db.add(analysis)
    levels = {name: sum(item["level"] == name for item in scores) for name in ("高表现", "中表现", "低表现")}
    ranked = sorted((item for item in scores if item.get("rank") is not None), key=lambda item: item["rank"])
    high_ids = [item["video_id"] for item in ranked if item["level"] == "高表现"]
    account_id = videos[0].account_id if videos else ""
    aggregate = db.query(DouyinAccountAnalysis).filter_by(account_id=account_id, analysis_version="v0.3").one_or_none() or DouyinAccountAnalysis(account_id=account_id, analysis_version="v0.3")
    aggregate.statistics_json = json.dumps({"dataset_size": len(videos), "scored_count": len(ranked), "unscored_count": len(videos) - len(ranked), "performance_levels": levels, "average_duration_seconds": round(sum(video.duration or 0 for video in videos) / len(videos), 2), "basis": "账号内相对表现；不包含播放量、留存率或增长率"}, ensure_ascii=False)
    aggregate.high_performance_video_ids_json = json.dumps(high_ids, ensure_ascii=False)
    aggregate.learning_sample_video_ids_json = None
    aggregate.portrait_json = None
    db.add(aggregate)
    db.commit(); db.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--account-id", help="可选；默认分析最近采集的账号")
    parser.add_argument("--limit", type=int, default=3, help="语义分析测试数量，不限制账号作品总数")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit 必须大于 0")
    Base.metadata.create_all(engine)
    account_id = resolve_account_id(args.account_id)
    manifest = freeze_input(account_id)
    save_scores(manifest)
    ready_count = sum(bool(row["analysis_ready"]) for row in manifest)
    required = {"ANALYSIS_MODEL": os.getenv("ANALYSIS_MODEL"), "ANALYSIS_API_KEY": os.getenv("ANALYSIS_API_KEY"), "ANALYSIS_BASE_URL": os.getenv("ANALYSIS_BASE_URL")}
    missing = [name for name, value in required.items() if not value]
    if missing:
        print(json.dumps({"account_id": account_id, "prepared": len(manifest), "ready_for_semantic": ready_count, "scored": len(manifest), "semantic_analysis": 0, "status": "blocked", "reason": "缺少环境变量：" + ", ".join(missing)}, ensure_ascii=False, indent=2))
        return 2
    raise RuntimeError("模型配置已出现，但本轮尚未验证该 OpenAI Compatible 端点；请先执行3条受控测试")


if __name__ == "__main__":
    raise SystemExit(main() or 0)
