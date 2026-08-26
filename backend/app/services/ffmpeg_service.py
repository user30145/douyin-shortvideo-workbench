import json
import shutil
import subprocess
from pathlib import Path

class FFmpegError(RuntimeError):
    pass

def available() -> bool:
    return shutil.which("ffmpeg") is not None

def probe_duration(media: Path) -> float | None:
    probe = shutil.which("ffprobe")
    if not probe or not media.exists():
        return None
    checked = subprocess.run(
        [probe, "-v", "quiet", "-print_format", "json", "-show_format", str(media)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        return float(json.loads(checked.stdout)["format"]["duration"])
    except (KeyError, ValueError, json.JSONDecodeError):
        return None

def extract_audio(video: Path, output: Path) -> float | None:
    if not available():
        raise FFmpegError("FFmpeg 未安装或未加入 PATH")
    command = ["ffmpeg", "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(output)]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        message = "视频没有可用音轨" if "does not contain any stream" in result.stderr or "matches no streams" in result.stderr else "音频提取失败"
        raise FFmpegError(f"{message}：{result.stderr[-500:]}")
    return probe_duration(video)
