"""Run from the project root after installing FunASR."""
from pathlib import Path

MODELS = [("Paraformer", "paraformer-zh"), ("FSMN-VAD", "fsmn-vad"), ("CT-Punc", "ct-punc")]

def main():
    try:
        from funasr import AutoModel
    except ImportError as exc:
        raise SystemExit("FunASR 未安装。请先执行：pip install funasr modelscope torch torchaudio") from exc
    for label, model in MODELS:
        print(f"{label}: 检查本地缓存，缺失时将下载 {model}")
        AutoModel(model=model, disable_update=True)
        print(f"{label}: 已存在 / 下载完成")

if __name__ == "__main__": main()
