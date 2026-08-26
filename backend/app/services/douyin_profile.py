import re
from collections.abc import Callable
from urllib.parse import unquote, urlsplit, urlunsplit

import httpx

DOUYIN_HOSTS = {"douyin.com", "www.douyin.com", "m.douyin.com"}
DOUYIN_SHORT_HOSTS = {"v.douyin.com", "iesdouyin.com", "www.iesdouyin.com"}
ACCOUNT_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
URL_PATTERN = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)


def extract_profile_link(value: str) -> str:
    """Extract the first URL from either a bare URL or copied Douyin share text."""
    raw = (value or "").strip()
    if not raw:
        raise ValueError("请输入抖音创作者主页链接")
    match = URL_PATTERN.search(raw)
    if not match:
        raise ValueError("没有找到有效链接，请粘贴创作者主页链接或抖音分享文字")
    return match.group(0).rstrip("，。！？；：,.!?;:)]}>")


def parse_profile_url(
    value: str,
    redirect_resolver: Callable[[str], str] | None = None,
) -> tuple[str, str]:
    """Normalize a Douyin profile URL/share text and return canonical URL + sec_uid."""
    raw = extract_profile_link(value)
    parsed = urlsplit(raw)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("只支持 http 或 https 格式的抖音链接")
    if host in DOUYIN_SHORT_HOSTS:
        if redirect_resolver is None:
            raise ValueError("这是抖音短链接，需要先解析跳转地址")
        resolved = redirect_resolver(raw)
        if resolved == raw:
            raise ValueError("抖音短链接没有跳转到创作者主页")
        return parse_profile_url(resolved)
    if host not in DOUYIN_HOSTS:
        raise ValueError("只支持抖音创作者主页链接")
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    if len(parts) != 2 or parts[0] != "user" or not ACCOUNT_ID_PATTERN.fullmatch(parts[1]):
        raise ValueError("链接不是创作者主页，请打开作者主页后复制链接")
    account_id = parts[1]
    canonical = urlunsplit(("https", "www.douyin.com", f"/user/{account_id}", "", ""))
    return canonical, account_id


def resolve_profile_url(value: str) -> tuple[str, str]:
    """Resolve supported Douyin short links without accepting arbitrary redirect hosts."""
    def resolve_redirect(url: str) -> str:
        try:
            with httpx.Client(
                follow_redirects=True,
                timeout=12,
                headers={"User-Agent": "Mozilla/5.0"},
            ) as client:
                response = client.get(url)
                response.raise_for_status()
                final_url = str(response.url)
        except httpx.HTTPError as exc:
            raise ValueError("抖音短链接解析失败，请重试或粘贴浏览器地址栏中的完整主页链接") from exc
        final_host = (urlsplit(final_url).hostname or "").lower()
        if final_host not in DOUYIN_HOSTS:
            raise ValueError("短链接没有跳转到抖音创作者主页")
        return final_url

    return parse_profile_url(value, redirect_resolver=resolve_redirect)


def safe_account_filename(account_id: str) -> str:
    if not ACCOUNT_ID_PATTERN.fullmatch(account_id):
        raise ValueError("无效的抖音账号 ID")
    return account_id
