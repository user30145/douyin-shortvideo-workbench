import sys


def main() -> int:
    try:
        import librosa
        import numpy as np
        import scipy
        import torch
        import torchaudio

        device = "cuda" if torch.cuda.is_available() else "cpu"
        tensor = torch.tensor([1.0, 2.0, 3.0], device=device)
        assert tensor.sum().item() == 6.0
        print(f"Python: {sys.version.split()[0]}")
        print(f"Python executable: {sys.executable}")
        print(f"torch: {torch.__version__}")
        print(f"torchaudio: {torchaudio.__version__}")
        print(f"NumPy: {np.__version__}")
        print(f"SciPy: {scipy.__version__}")
        print(f"librosa: {librosa.__version__}")
        print(f"CUDA available: {torch.cuda.is_available()}")
        print(f"CUDA runtime: {torch.version.cuda}")
        print(f"Device: {torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'}")
        print("Tensor operation: PASS")
        print("Torch environment: PASS")
        return 0
    except Exception as exc:
        print(f"Torch environment: FAIL - {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
