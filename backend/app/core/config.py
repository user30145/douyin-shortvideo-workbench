import os
from pathlib import Path


def _integer_setting(name: str, default: int, *, minimum: int = 1, maximum: int = 100) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        return default
    return value if minimum <= value <= maximum else default

BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
AUDIO_DIR = DATA_DIR / "audio"
TRANSCRIPT_DIR = DATA_DIR / "transcripts"
LOG_DIR = BASE_DIR / "logs"
DB_PATH = DATA_DIR / "app.db"
DOUYIN_DIR = DATA_DIR / "douyin"
DOUYIN_ACCOUNT_DIR = DOUYIN_DIR / "account"
DOUYIN_VIDEO_DIR = DOUYIN_DIR / "videos"
DOUYIN_METADATA_DIR = DOUYIN_DIR / "metadata"
DOUYIN_TRANSCRIPT_DIR = DOUYIN_DIR / "transcripts"
DOUYIN_MANIFEST_DIR = DOUYIN_DIR / "manifests"
CRAWLERCLI_DATA_DIR = DATA_DIR / "crawlercli"
ANALYSIS_DIR = DATA_DIR / "analysis"
ANALYSIS_RAW_DIR = ANALYSIS_DIR / "raw"
ANALYSIS_KEYFRAME_DIR = ANALYSIS_DIR / "keyframes"

DOWNLOAD_CONCURRENCY_OPTIONS = (5, 8, 10, 15)
DOWNLOAD_CONCURRENCY = _integer_setting("DOWNLOAD_CONCURRENCY", 8, minimum=1, maximum=15)
if DOWNLOAD_CONCURRENCY not in DOWNLOAD_CONCURRENCY_OPTIONS:
    DOWNLOAD_CONCURRENCY = 8
DOWNLOAD_RETRY = _integer_setting("DOWNLOAD_RETRY", 3, minimum=0, maximum=10)
AUDIO_EXTRACT_CONCURRENCY = _integer_setting("AUDIO_EXTRACT_CONCURRENCY", 3, minimum=1, maximum=4)
ASR_BATCH_SIZE = _integer_setting("ASR_BATCH_SIZE", 2, minimum=1, maximum=8)
ASR_BATCH_SIZE_SECONDS = _integer_setting("ASR_BATCH_SIZE_SECONDS", 300, minimum=30, maximum=1200)

for directory in (UPLOAD_DIR, AUDIO_DIR, TRANSCRIPT_DIR, LOG_DIR, DOUYIN_ACCOUNT_DIR, DOUYIN_VIDEO_DIR, DOUYIN_METADATA_DIR, DOUYIN_TRANSCRIPT_DIR, DOUYIN_MANIFEST_DIR, CRAWLERCLI_DATA_DIR, ANALYSIS_RAW_DIR, ANALYSIS_KEYFRAME_DIR):
    directory.mkdir(parents=True, exist_ok=True)
