import threading

class ModelManager:
    _model = None
    _lock = threading.Lock()
    _error: str | None = None
    _device: str | None = None

    @classmethod
    def get_model(cls):
        if cls._model is None:
            with cls._lock:
                if cls._model is None:
                    try:
                        import torch
                        from funasr import AutoModel
                        cls._device = "cuda:0" if torch.cuda.is_available() else "cpu"
                        cls._model = AutoModel(model="paraformer-zh", vad_model="fsmn-vad", punc_model="ct-punc", device=cls._device, disable_update=True)
                    except Exception as exc:
                        cls._error = str(exc)
                        raise RuntimeError(f"FunASR 模型加载失败：{exc}") from exc
        return cls._model

    @classmethod
    def status(cls) -> dict:
        try:
            import funasr  # noqa: F401
            installed = True
        except ImportError:
            installed = False
        loaded = cls._model is not None
        return {"funasr_import": installed, "paraformer_loaded": loaded, "vad_loaded": loaded, "punc_loaded": loaded, "device": cls._device, "model_error": cls._error}
