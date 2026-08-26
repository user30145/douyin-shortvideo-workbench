import importlib.metadata
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL_ROOT = Path.home() / ".cache" / "modelscope" / "models"
MODELS = {
    "Paraformer": "iic--speech_seaco_paraformer_large_asr_nat-zh-cn-16k-common-vocab8404-pytorch",
    "FSMN-VAD": "iic--speech_fsmn_vad_zh-cn-16k-common-pytorch",
    "CT-Punc": "iic--punc_ct-transformer_cn-en-common-vocab471067-large",
}


def version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "not installed"


print(f"Python version: {sys.version.split()[0]}")
print(f"Python executable: {sys.executable}")
inside_venv = Path(sys.prefix).resolve() == (ROOT / ".venv").resolve()
print(f"Project .venv: {inside_venv}")
if not inside_venv:
    print("WARNING: 当前未使用项目独立ASR环境，请使用 .venv。")
for package in ("torch", "torchaudio", "funasr", "numpy", "scipy", "librosa"):
    print(f"{package}: {version(package)}")
try:
    import torch
    print(f"CUDA available: {torch.cuda.is_available()}")
    print(f"GPU: {torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'}")
except Exception as exc:
    print(f"Torch runtime: FAIL - {exc}")
ffmpeg = shutil.which("ffmpeg")
print(f"FFmpeg path: {ffmpeg or 'NOT FOUND'}")
if ffmpeg:
    first_line = subprocess.run([ffmpeg, "-version"], capture_output=True, text=True, errors="replace").stdout.splitlines()[0]
    print(f"FFmpeg version: {first_line}")
for label, folder in MODELS.items():
    path = MODEL_ROOT / folder
    loaded = (path / "snapshots" / "master" / "model.pt").exists()
    size = sum(item.stat().st_size for item in path.rglob("*") if item.is_file()) if path.exists() else 0
    print(f"{label}: {'cached' if loaded else 'missing'} | {size / 1024 / 1024:.2f} MB | {path}")
db_path = ROOT / "backend" / "data" / "app.db"
try:
    with sqlite3.connect(db_path) as connection:
        connection.execute("SELECT 1")
    print(f"Database: PASS | {db_path}")
except Exception as exc:
    print(f"Database: FAIL - {exc}")
