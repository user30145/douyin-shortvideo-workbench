import gc

import torch
from funasr import AutoModel


MODELS = (
    ("Paraformer", "paraformer-zh"),
    ("FSMN-VAD", "fsmn-vad"),
    ("CT-Punc", "ct-punc"),
)


def main() -> int:
    device = "cuda:0" if torch.cuda.is_available() else "cpu"
    print(f"Device: {device}")
    failed = False
    for label, model_name in MODELS:
        try:
            model = AutoModel(model=model_name, device=device, disable_update=True)
            print(f"{label}: PASS")
            del model
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception as exc:
            failed = True
            print(f"{label}: FAIL - {type(exc).__name__}: {exc}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
