"""Small, resumable collector for any full Douyin creator profile URL.

It talks only to the local web-access CDP proxy, reusing the user's normal
Chrome login. It does not solve captchas or bypass login/risk controls.
"""
import argparse
import json
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import DOUYIN_ACCOUNT_DIR, DOUYIN_MANIFEST_DIR, DOUYIN_METADATA_DIR  # noqa: E402
from app.db.session import Base, SessionLocal, engine  # noqa: E402
from app.models.douyin import DouyinAccount, DouyinVideo  # noqa: E402
from app.services.douyin_profile import parse_profile_url, safe_account_filename  # noqa: E402
from app.services.douyin_storage import account_video_path  # noqa: E402

PROXY = "http://localhost:3456"


def proxy(path: str, body: str | None = None):
    request = urllib.request.Request(PROXY + path, data=body.encode() if body is not None else None)
    return json.loads(urllib.request.urlopen(request, timeout=40).read())


def evaluate(target: str, expression: str):
    return proxy(f"/eval?target={target}", expression).get("value")


def new_tab(url: str) -> str:
    return proxy("/new", url)["targetId"]


def close_tab(target: str):
    try:
        proxy(f"/close?target={target}")
    except Exception:
        pass


def number(value: str | None):
    if not value:
        return None
    normalized = value.replace(",", "").strip()
    match = re.search(r"([\d.]+)\s*([万亿]?)", normalized)
    if not match:
        return None
    multiplier = {"": 1, "万": 10_000, "亿": 100_000_000}[match.group(2)]
    return int(float(match.group(1)) * multiplier)


def interaction_counts(data: dict) -> dict[str, int | None]:
    """Read the four counters from semantic DOM values, with a text fallback."""
    metric_text = data.get("metrics") or {}
    values = {
        "like_count": number(metric_text.get("like")),
        "comment_count": number(metric_text.get("comment")),
        "favorite_count": number(metric_text.get("favorite")),
        "share_count": number(metric_text.get("share")),
    }
    if all(value is not None for value in values.values()):
        return values

    count_text = r"[\d,.]+(?:万|亿)?"
    fallback = re.search(
        rf"\n(?P<like>{count_text})\n(?P<comment>{count_text})\n"
        rf"(?P<favorite>{count_text})\n(?P<share>{count_text})\n举报\n发布时间：",
        data.get("text", ""),
    )
    if fallback:
        for field, group in (
            ("like_count", "like"),
            ("comment_count", "comment"),
            ("favorite_count", "favorite"),
            ("share_count", "share"),
        ):
            if values[field] is None:
                values[field] = number(fallback.group(group))
    return values


def account_name(profile: dict) -> str | None:
    direct = (profile.get("name") or "").strip()
    if direct:
        return direct
    title = (profile.get("title") or "").strip()
    for marker in ("的抖音", " - 抖音", "_抖音"):
        if marker in title:
            candidate = title.split(marker, 1)[0].strip()
            if candidate:
                return candidate
    return None


def collect_profile(profile_url: str, account_id: str, limit: int | None = None):
    target = new_tab(profile_url)
    try:
        time.sleep(2)
        profile = evaluate(
            target,
            """(()=>{const read=(selectors)=>{for(const selector of selectors){const node=document.querySelector(selector);const text=node?.innerText?.trim();if(text)return text}return null};const avatar=document.querySelector('[data-e2e="user-avatar"] img,header img');return {text:document.body.innerText,title:document.title,name:read(['[data-e2e="user-title"]','h1']),avatar:avatar?.currentSrc||avatar?.src||null}})()""",
        ) or {}
        page = profile.get("text", "")
        if "验证码" in page or "安全验证" in page:
            raise RuntimeError("NEED HUMAN ACTION — 抖音要求验证码/安全验证")
        works_count = number((re.search(r"作品\n([^\n]+)", page) or [None, None])[1])
        target_count = limit or works_count
        previous_count = -1
        stable_rounds = 0
        max_rounds = max(300, (target_count or 100) * 3)
        for _ in range(max_rounds):
            evaluate(target, "(()=>{const e=document.querySelector('.route-scroll-container');if(!e)return false;e.scrollTop=Math.min(e.scrollTop+700,e.scrollHeight);e.dispatchEvent(new Event('scroll',{bubbles:true}));return true})()")
            time.sleep(1)
            count = evaluate(target, "new Set([...document.querySelectorAll('a[href*=\\\"/video/\\\"]')].filter(a=>a.innerText.trim()&&!a.href.includes('source=')).map(a=>a.href.split('?')[0])).size") or 0
            if target_count and count >= target_count:
                break
            stable_rounds = stable_rounds + 1 if count == previous_count else 0
            previous_count = count
            if stable_rounds >= 6:
                break
        items = evaluate(target, "[...new Map([...document.querySelectorAll('a[href*=\\\"/video/\\\"]')].filter(a=>a.innerText.trim()&&!a.href.includes('source=')).map(a=>[a.href.split('?')[0],{url:a.href.split('?')[0],text:a.innerText.trim()}])).values()]") or []
        if not items:
            raise RuntimeError("账号主页没有读取到作品，请确认页面已登录且作品列表可见")
        account = {
            "platform": "douyin",
            "account_id": account_id,
            "account_name": account_name(profile),
            "douyin_id": (re.search(r"抖音号：([^\n]+)", page) or [None, None])[1],
            "profile_url": profile_url,
            "avatar_url": profile.get("avatar"),
            "bio": (re.search(r"IP属地：[^\n]+.*?\n\n([^\n]+)", page, re.S) or [None, None])[1],
            "following_count": number((re.search(r"关注\n([^\n]+)\n粉丝", page) or [None, None])[1]),
            "follower_count": number((re.search(r"粉丝\n([^\n]+)\n获赞", page) or [None, None])[1]),
            "total_likes": number((re.search(r"获赞\n([^\n]+)", page) or [None, None])[1]),
            "works_count": works_count,
            "collected_at": datetime.now(timezone.utc).isoformat(),
        }
        return account, items[:limit] if limit else items
    finally:
        close_tab(target)


def detail(item: dict, require_media: bool = True):
    target = new_tab(item["url"])
    try:
        data = {}
        for _ in range(8):
            time.sleep(1)
            data = evaluate(
                target,
                """(()=>{const read=(selectors)=>{for(const selector of selectors){const node=document.querySelector(selector);const text=node?.innerText?.trim();if(text)return text}return null};return {text:document.body.innerText,metrics:{like:read(['[data-e2e=\"video-player-digg\"]','[data-e2e=\"feed-digg-icon\"]']),comment:read(['[data-e2e=\"feed-comment-icon\"]','[data-e2e=\"video-player-comment\"]']),favorite:read(['[data-e2e=\"video-player-collect\"]','[data-e2e=\"feed-collect-icon\"]']),share:read(['[data-e2e=\"video-player-share\"]','[data-e2e=\"video-share-icon-container\"]'])},videos:[...document.querySelectorAll('video')].map(v=>({src:v.currentSrc||v.src,poster:v.poster,duration:Number.isFinite(v.duration)?v.duration:null}))}})()""",
            ) or {}
            has_media = any(str(video.get("src", "")).startswith("http") for video in data.get("videos", []))
            has_metrics = all(value is not None for value in interaction_counts(data).values())
            if has_metrics and (has_media or not require_media):
                break
        text = data.get("text", "")
        if "验证码" in text or "安全验证" in text:
            raise RuntimeError("NEED HUMAN ACTION — 抖音要求验证码/安全验证")
        media = next((v for v in data.get("videos", []) if str(v.get("src", "")).startswith("http")), {})
        lines = [line.strip() for line in item["text"].splitlines() if line.strip()]
        description = lines[-1] if lines else ""
        counts = interaction_counts(data)
        published = (re.search(r"发布时间：([^\n]+)", text) or [None, None])[1]
        return {
            "video_id": item["url"].rstrip("/").split("/")[-1],
            "title": description.split("#")[0].strip() or description,
            "description": description,
            "publish_time": published,
            "original_url": item["url"],
            "cover_url": media.get("poster") or None,
            "duration": media.get("duration"),
            "like_count": counts["like_count"],
            "comment_count": counts["comment_count"],
            "favorite_count": counts["favorite_count"],
            "share_count": counts["share_count"],
            "media_url": media.get("src"),
        }
    finally:
        close_tab(target)


def valid_video(path: Path):
    result = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)], capture_output=True, text=True)
    if result.returncode:
        return None
    try:
        return float(json.loads(result.stdout)["format"]["duration"])
    except (KeyError, ValueError, json.JSONDecodeError):
        return None


def download(url: str, destination: Path, referer: str):
    partial = destination.with_suffix(".mp4.part")
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": referer})
    with urllib.request.urlopen(request, timeout=120) as response, partial.open("wb") as output:
        while chunk := response.read(1024 * 1024):
            output.write(chunk)
    partial.replace(destination)


def save_manifest(account_id: str):
    db = SessionLocal()
    account = db.get(DouyinAccount, account_id)
    rows = db.query(DouyinVideo).filter_by(account_id=account_id, profile_status="current").order_by(DouyinVideo.collected_at, DouyinVideo.video_id).all()
    payload = [{"index": i, "video_id": row.video_id, "title": row.title, "publish_time": row.publish_time, "original_url": row.original_url, "local_path": row.video_local_path or "", "download_status": row.download_status, "asr_status": row.asr_status} for i, row in enumerate(rows, 1)]
    manifest_json = json.dumps(payload, ensure_ascii=False, indent=2)
    filename = safe_account_filename(account_id)
    (DOUYIN_MANIFEST_DIR / f"{filename}.json").write_text(manifest_json, encoding="utf-8")
    # Keep a last-active manifest for older V0.3 tooling while storing every account separately.
    (ROOT / "backend/data/douyin/video_manifest.json").write_text(manifest_json, encoding="utf-8")
    display_name = account.account_name if account and account.account_name else account_id
    lines = [f"# {display_name} · 抖音作品清单", "", "| 序号 | 标题 | 发布时间 | 原作品 | 下载 | ASR |", "| -- | -- | -- | -- | -- | -- |"]
    for row in payload:
        title = (row["title"] or "").replace("|", "\\|")
        lines.append(f'| {row["index"]} | {title} | {row["publish_time"] or "—"} | [打开]({row["original_url"]}) | {row["download_status"]} | {row["asr_status"]} |')
    (DOUYIN_MANIFEST_DIR / f"{filename}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    db.close()


def refresh_missing_metrics() -> list[dict]:
    db = SessionLocal()
    videos = [
        video
        for video in db.query(DouyinVideo).order_by(DouyinVideo.video_id).all()
        if any(
            getattr(video, field) is None
            for field in ("like_count", "comment_count", "favorite_count", "share_count")
        )
    ]
    targets = [
        {
            "video_id": video.video_id,
            "url": video.original_url,
            "text": video.description or video.title or "",
        }
        for video in videos
    ]
    db.close()

    refreshed = []
    for target in targets:
        info = detail(target, require_media=False)
        counts = {field: info[field] for field in ("like_count", "comment_count", "favorite_count", "share_count")}
        missing = [field for field, value in counts.items() if value is None]
        if missing:
            raise RuntimeError(f'{target["video_id"]} 互动数据仍缺失：{", ".join(missing)}')

        db = SessionLocal()
        video = db.get(DouyinVideo, target["video_id"])
        for field, value in counts.items():
            setattr(video, field, value)
        db.commit()
        db.close()

        metadata_path = DOUYIN_METADATA_DIR / f'{target["video_id"]}.json'
        metadata = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.exists() else {}
        metadata.update(counts)
        metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
        refreshed.append({"video_id": target["video_id"], **counts})
    return refreshed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile-url", help="完整抖音创作者主页 URL")
    parser.add_argument("--limit", type=int, default=None, help="可选；默认解析主页中的全部作品")
    parser.add_argument("--metadata-only", action="store_true", help="只采集结构化字段，不下载视频、不执行 ASR")
    parser.add_argument("--skip-asr", action="store_true")
    parser.add_argument("--refresh-missing-metrics", action="store_true")
    args = parser.parse_args()
    Base.metadata.create_all(engine)
    if args.refresh_missing_metrics:
        refreshed = refresh_missing_metrics()
        print(json.dumps({"refreshed": len(refreshed), "videos": refreshed}, ensure_ascii=False, indent=2))
        return
    if args.limit is not None and (args.limit < 1 or args.limit > 200):
        parser.error("--limit 必须在 1 到 200 之间")
    try:
        profile_url, account_id = parse_profile_url(args.profile_url or "")
    except ValueError as exc:
        parser.error(str(exc))
    account_data, items = collect_profile(profile_url, account_id, args.limit)
    account_json = json.dumps(account_data, ensure_ascii=False, indent=2)
    (DOUYIN_ACCOUNT_DIR / f"{safe_account_filename(account_id)}.json").write_text(account_json, encoding="utf-8")
    (DOUYIN_ACCOUNT_DIR / "account.json").write_text(account_json, encoding="utf-8")
    db = SessionLocal()
    account = db.get(DouyinAccount, account_id) or DouyinAccount(account_id=account_id, profile_url=profile_url)
    for key, value in account_data.items():
        if key != "account_id":
            setattr(account, key, datetime.fromisoformat(value) if key == "collected_at" else value)
    db.add(account); db.commit(); db.close()

    for item in items:
        item_video_id = item["url"].rstrip("/").split("/")[-1]
        db = SessionLocal()
        existing = db.get(DouyinVideo, item_video_id)
        already_complete = False
        if not args.metadata_only:
            metrics_complete = bool(
                existing
                and all(
                    getattr(existing, field) is not None
                    for field in ("like_count", "comment_count", "favorite_count", "share_count")
                )
            )
            already_complete = bool(existing and metrics_complete and existing.download_status == "success" and existing.asr_status == "success" and existing.video_local_path and valid_video(Path(existing.video_local_path)))
        db.close()
        if already_complete and not args.metadata_only:
            continue
        info = detail(item, require_media=not args.metadata_only)
        video_id = info["video_id"]
        db = SessionLocal()
        video = db.get(DouyinVideo, video_id) or DouyinVideo(video_id=video_id, account_id=account_id, original_url=info["original_url"])
        video.account_id = account_id
        video.profile_status = "current"
        destination = account_video_path(account, video_id)
        for key in ("title", "description", "publish_time", "original_url", "cover_url", "duration", "like_count", "comment_count", "favorite_count", "share_count"):
            setattr(video, key, info[key])
        if not args.metadata_only:
            video.video_local_path = str(destination)
        db.add(video); db.commit()
        if args.metadata_only:
            (DOUYIN_METADATA_DIR / f"{video_id}.json").write_text(json.dumps({k: v for k, v in info.items() if k != "media_url"}, ensure_ascii=False, indent=2), encoding="utf-8")
            db.close()
            print(json.dumps({"event": "metadata", "video_id": video_id}, ensure_ascii=False), flush=True)
            continue
        try:
            duration = valid_video(destination) if destination.exists() else None
            if not duration:
                if not info["media_url"]:
                    raise RuntimeError("页面未提供可访问的视频媒体地址")
                video.download_status = "downloading"; db.commit()
                download(info["media_url"], destination, info["original_url"])
                duration = valid_video(destination)
                if not duration:
                    raise RuntimeError("FFmpeg 无法读取下载文件")
            video.duration = duration
            video.download_status = "success"
            video.error_message = None
            db.commit()
        except Exception as exc:
            video.download_status = "failed"
            video.error_message = str(exc)
            db.commit(); db.close(); continue
        (DOUYIN_METADATA_DIR / f"{video_id}.json").write_text(json.dumps({k: v for k, v in info.items() if k != "media_url"}, ensure_ascii=False, indent=2), encoding="utf-8")
        needs_asr = not args.skip_asr and video.asr_status != "success"
        db.close()
        if needs_asr:
            from app.services.douyin_asr_service import transcribe_douyin_video

            transcribe_douyin_video(video_id)
        save_manifest(account_id)
    save_manifest(account_id)


if __name__ == "__main__":
    main()
