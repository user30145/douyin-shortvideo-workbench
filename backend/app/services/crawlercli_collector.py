import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from app.core.config import (
    CRAWLERCLI_DATA_DIR,
    DOUYIN_ACCOUNT_DIR,
    DOUYIN_METADATA_DIR,
)
from app.db.session import SessionLocal
from app.models.analysis import DouyinVideoAnalysis
from app.models.douyin import DouyinAccount, DouyinTranscript, DouyinVideo
from app.services.douyin_profile import safe_account_filename


ROOT = Path(__file__).resolve().parents[3]
CLI_ROOT = ROOT / "tools" / "crawlercli"
CLI_ENTRY = CLI_ROOT / "node_modules" / "@rlwb" / "crawlercli" / "dist" / "main.js"
ProgressCallback = Callable[[str, int | None, int | None], None]


class CrawlerCliError(RuntimeError):
    def __init__(self, message: str, code: str = "COLLECTOR_FAILED"):
        super().__init__(message)
        self.code = code


def crawlercli_environment() -> dict[str, str]:
    env = os.environ.copy()
    locations = {
        "CRAWLERCLI_PROFILES_DIR": CRAWLERCLI_DATA_DIR / "profiles",
        "CRAWLERCLI_LOG_DIR": CRAWLERCLI_DATA_DIR / "logs",
        "CRAWLERCLI_ARTIFACTS_DIR": CRAWLERCLI_DATA_DIR / "artifacts",
        "CRAWLERCLI_ACCOUNT_METADATA_DIR": CRAWLERCLI_DATA_DIR / "accounts",
        "CRAWLERCLI_PROFILE_LOCKS_DIR": CRAWLERCLI_DATA_DIR / "profile-locks",
        "CRAWLERCLI_START_LOCK_DIR": CRAWLERCLI_DATA_DIR / "daemon-start.lock",
        "CRAWLERCLI_CONFIG_FILE": CRAWLERCLI_DATA_DIR / "config.json",
    }
    for name, path in locations.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        env[name] = str(path)
    env.setdefault("CRAWLERCLI_TIMEOUT", "90")
    return env


def crawlercli_command(*args: str) -> list[str]:
    node = shutil.which("node")
    if not node:
        raise CrawlerCliError("快速采集器需要 Node.js，请重新运行 start.bat 检查环境", "NODE_MISSING")
    if not CLI_ENTRY.exists():
        raise CrawlerCliError(
            "快速采集器尚未安装，请在 tools/crawlercli 目录运行 npm install",
            "COLLECTOR_MISSING",
        )
    return [node, str(CLI_ENTRY), *args]


def _friendly_error(result: subprocess.CompletedProcess[str]) -> CrawlerCliError:
    detail = (result.stderr or result.stdout or "快速采集器异常退出").strip()
    lowered = detail.lower()
    if "auth" in lowered or "login" in lowered or "session" in lowered or "not logged" in lowered:
        return CrawlerCliError(
            "快速采集器尚未登录抖音，请点击“登录采集器”，完成登录后重新解析",
            "AUTH_REQUIRED",
        )
    if "captcha" in lowered or "验证码" in detail or "安全验证" in detail:
        return CrawlerCliError(
            "抖音要求安全验证，请点击“登录采集器”完成验证后重试",
            "SECURITY_CHECK_REQUIRED",
        )
    if "empty" in lowered or "no douyin" in lowered:
        return CrawlerCliError("没有读取到该账号的公开作品，请确认账号和作品均为公开状态", "EMPTY_RESULT")
    return CrawlerCliError(detail[-1800:])


def run_crawlercli_json(args: list[str], timeout: int = 120) -> list[dict]:
    try:
        result = subprocess.run(
            crawlercli_command(*args, "-f", "json"),
            cwd=CLI_ROOT,
            env=crawlercli_environment(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise CrawlerCliError("快速采集超时，已停止本次任务，请稍后重试", "TIMEOUT") from exc
    if result.returncode:
        raise _friendly_error(result)
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise CrawlerCliError("快速采集器返回了无法解析的数据", "INVALID_OUTPUT") from exc
    if not isinstance(payload, list):
        raise CrawlerCliError("快速采集器返回格式不正确", "INVALID_OUTPUT")
    return [row for row in payload if isinstance(row, dict)]


def _publish_time(value) -> str | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return text


def _integer(value, *, missing: bool = False) -> int | None:
    if missing or value in (None, ""):
        return None
    try:
        return max(0, int(float(value)))
    except (TypeError, ValueError):
        return None


def _dom_only_video(row: dict) -> bool:
    return not row.get("created_at") and not row.get("duration") and all(
        _integer(row.get(field)) in (None, 0)
        for field in ("comments", "shares", "collects", "plays")
    )


def _verified_account_rows(rows: list[dict], account_id: str) -> tuple[list[dict], list[str]]:
    """Keep one verified row per work and reject recommendation cards.

    CrawlerCLI's DOM fallback assigns the requested sec_uid to every visible
    /video/ link. Once the page reaches the end of a creator's works, Douyin
    may append recommendation cards from other accounts. Detail enrichment
    restores their real author_sec_uid; rows that still only have DOM data are
    deliberately not persisted because ownership cannot be proven.
    """
    unique: dict[str, dict] = {}
    rejected: list[str] = []
    for row in rows:
        video_id = str(row.get("aweme_id") or "").strip()
        if not video_id.isdigit():
            continue
        author_sec_uid = str(row.get("author_sec_uid") or "").strip()
        if (author_sec_uid and author_sec_uid != account_id) or _dom_only_video(row):
            rejected.append(video_id)
            continue
        current = unique.get(video_id)
        if current is None or _dom_only_video(current):
            unique[video_id] = row
    return list(unique.values()), list(dict.fromkeys(rejected))


def _save_account_json(account: DouyinAccount) -> None:
    data = {column.name: getattr(account, column.name) for column in account.__table__.columns}
    for key, value in list(data.items()):
        if isinstance(value, datetime):
            data[key] = value.isoformat()
    content = json.dumps(data, ensure_ascii=False, indent=2)
    filename = safe_account_filename(account.account_id)
    (DOUYIN_ACCOUNT_DIR / f"{filename}.json").write_text(content, encoding="utf-8")
    (DOUYIN_ACCOUNT_DIR / "account.json").write_text(content, encoding="utf-8")


def collect_with_crawlercli(
    profile_url: str,
    account_id: str,
    progress: ProgressCallback | None = None,
) -> dict:
    notify = progress or (lambda _stage, _count, _total: None)
    notify("正在识别创作者资料", 0, None)
    profile_rows = run_crawlercli_json(["douyin", "profile", profile_url], timeout=90)
    if not profile_rows:
        raise CrawlerCliError("没有读取到创作者资料", "EMPTY_PROFILE")
    profile = profile_rows[0]
    total = _integer(profile.get("aweme_count")) or 0
    # The profile page sometimes exposes the account but omits aweme_count.
    # In that case request the command's full safe window instead of silently
    # treating its default 20 rows as the complete account.
    limit = min(total, 50) if total else 50

    db = SessionLocal()
    try:
        account = db.get(DouyinAccount, account_id) or DouyinAccount(
            account_id=account_id,
            profile_url=profile_url,
        )
        account.platform = "douyin"
        account.account_name = str(profile.get("nickname") or account.account_name or "").strip() or None
        account.douyin_id = str(profile.get("uid") or account.douyin_id or "").strip() or None
        account.profile_url = profile_url
        account.avatar_url = str(profile.get("avatar") or account.avatar_url or "").strip() or None
        account.bio = str(profile.get("signature") or account.bio or "").strip() or None
        incoming_following = _integer(profile.get("following"))
        incoming_followers = _integer(profile.get("followers"))
        if incoming_following not in (None, 0) or account.following_count is None:
            account.following_count = incoming_following
        if incoming_followers not in (None, 0) or account.follower_count is None:
            account.follower_count = incoming_followers
        account.works_count = total or account.works_count
        account.collected_at = datetime.utcnow()
        db.add(account)
        db.commit()
        db.refresh(account)
        _save_account_json(account)
    finally:
        db.close()

    notify("正在快速读取账号作品", 0, total or None)
    rows = run_crawlercli_json(
        ["douyin", "user-posts", profile_url, "--limit", str(limit)],
        timeout=150,
    )
    if not rows:
        raise CrawlerCliError("账号主页没有读取到公开作品", "EMPTY_RESULT")

    # The network payload already contains authoritative author_sec_uid for
    # real profile works. DOM-only links near the end of the page are usually
    # recommendations. Reuse metadata only for IDs previously verified as
    # current works; do not open every suspicious card in a separate browser
    # request on each refresh.
    db = SessionLocal()
    try:
        known_current = {
            video.video_id: video
            for video in db.query(DouyinVideo).filter_by(
                account_id=account_id,
                profile_status="current",
            ).all()
        }
        for index, row in enumerate(rows):
            if not _dom_only_video(row):
                continue
            video_id = str(row.get("aweme_id") or "").strip()
            existing = known_current.get(video_id)
            if not existing:
                continue
            rows[index] = {
                **row,
                "author_sec_uid": account_id,
                "created_at": existing.publish_time or "verified-existing",
                "duration": existing.duration or 0,
                "likes": existing.like_count or 0,
                "comments": existing.comment_count or 0,
                "collects": existing.favorite_count or 0,
                "shares": existing.share_count or 0,
                "url": existing.original_url,
                "cover": existing.cover_url or row.get("cover") or "",
            }
    finally:
        db.close()
    suspicious_count = sum(_dom_only_video(row) for row in rows)
    if suspicious_count:
        notify(f"正在快速过滤 {suspicious_count} 条无归属卡片", 0, total or len(rows))

    rows, rejected_video_ids = _verified_account_rows(rows, account_id)
    saved = 0
    created = 0
    incomplete = 0
    for row in rows:
        video_id = str(row.get("aweme_id") or "").strip()
        if not video_id.isdigit():
            continue
        description = str(row.get("desc") or "").strip()
        dom_only = _dom_only_video(row)
        db = SessionLocal()
        try:
            video = db.get(DouyinVideo, video_id)
            if video is None:
                created += 1
                video = DouyinVideo(
                    video_id=video_id,
                    account_id=account_id,
                    original_url=f"https://www.douyin.com/video/{video_id}",
                )
            video.account_id = account_id
            video.profile_status = "current"
            video.title = description.split("#", 1)[0].strip() or description or video.title
            video.description = description or video.description
            video.publish_time = _publish_time(row.get("created_at")) or video.publish_time
            video.original_url = str(row.get("url") or video.original_url)
            video.cover_url = str(row.get("cover") or video.cover_url or "").strip() or None
            duration = _integer(row.get("duration"), missing=dom_only)
            video.duration = float(duration) if duration is not None else video.duration
            incoming_metrics = {
                "like_count": _integer(row.get("likes"), missing=False),
                "comment_count": _integer(row.get("comments"), missing=dom_only),
                "favorite_count": _integer(row.get("collects"), missing=dom_only),
                "share_count": _integer(row.get("shares"), missing=dom_only),
            }
            for field, value in incoming_metrics.items():
                if value is not None:
                    setattr(video, field, value)
            video.collected_at = datetime.utcnow()
            db.add(video)
            db.commit()
            metadata = {
                "video_id": video.video_id,
                "title": video.title,
                "description": video.description,
                "publish_time": video.publish_time,
                "original_url": video.original_url,
                "cover_url": video.cover_url,
                "duration": video.duration,
                "like_count": video.like_count,
                "comment_count": video.comment_count,
                "favorite_count": video.favorite_count,
                "share_count": video.share_count,
                "collector": "crawlercli",
                "metadata_complete": not dom_only,
            }
            (DOUYIN_METADATA_DIR / f"{video_id}.json").write_text(
                json.dumps(metadata, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        finally:
            db.close()
        saved += 1
        incomplete += int(dom_only)
        notify(f"已读取 {saved} 条作品", saved, total or len(rows))

    current_video_ids = {
        str(row.get("aweme_id") or "").strip()
        for row in rows
        if str(row.get("aweme_id") or "").strip().isdigit()
    }
    removed_stale = 0
    db = SessionLocal()
    try:
        account = db.get(DouyinAccount, account_id)
        if account:
            account.works_count = saved
        stale_rows = db.query(DouyinVideo).filter(
            DouyinVideo.account_id == account_id,
            DouyinVideo.video_id.not_in(current_video_ids),
        ).all()
        for video in stale_rows:
            has_material = bool(
                video.video_local_path
                or video.asr_task_id
                or video.download_status != "pending"
                or video.asr_status != "pending"
                or db.get(DouyinTranscript, video.video_id)
                or db.get(DouyinVideoAnalysis, video.video_id)
            )
            if not has_material:
                db.delete(video)
                removed_stale += 1
                metadata_path = DOUYIN_METADATA_DIR / f"{video.video_id}.json"
                if metadata_path.exists():
                    metadata_path.unlink()
            else:
                video.profile_status = "foreign" if video.video_id in rejected_video_ids else "stale"
                db.add(video)
        db.commit()
        if account:
            _save_account_json(account)
    finally:
        db.close()

    unknown_total_at_limit = not total and saved >= 50
    unexplained_shortfall = max(0, total - saved - len(rejected_video_ids)) if total else 0
    needs_fallback = unexplained_shortfall > 0 or incomplete > 0 or unknown_total_at_limit
    return {
        "collected_count": saved,
        "total_count": saved,
        "created_count": created,
        "updated_count": saved - created,
        "discarded_count": len(rejected_video_ids),
        "discarded_video_ids": rejected_video_ids,
        "incomplete_count": incomplete,
        "needs_fallback": needs_fallback,
        "limit_reached": bool(total and total > 50) or unknown_total_at_limit,
        "removed_stale_count": removed_stale,
    }


def collector_status() -> dict:
    installed = CLI_ENTRY.exists() and shutil.which("node") is not None
    profile_dir = CRAWLERCLI_DATA_DIR / "profiles" / "douyin" / "default"
    return {
        "installed": installed,
        "login_profile_exists": profile_dir.exists(),
        "version": "0.2.3" if installed else None,
        "max_fast_items": 50,
    }


def launch_collector_login() -> dict:
    command = crawlercli_command("auth", "login", "douyin", "--account", "default")
    kwargs: dict = {
        "cwd": CLI_ROOT,
        "env": crawlercli_environment(),
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_CONSOLE
    else:
        raise CrawlerCliError(
            "请在终端运行 tools/crawlercli/node_modules/.bin/crawlercli auth login douyin",
            "MANUAL_LOGIN_REQUIRED",
        )
    subprocess.Popen(command, **kwargs)
    return {"started": True, "message": "登录窗口已打开，登录抖音后回到窗口按 Enter 完成保存"}
