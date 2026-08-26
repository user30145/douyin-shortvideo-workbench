import shutil
from fastapi import APIRouter
from sqlalchemy import text
from app.db.session import engine
from app.services.model_manager import ModelManager

router = APIRouter(prefix="/system", tags=["system"])

@router.get("/status")
def status():
    model = ModelManager.status(); database = True
    try:
        with engine.connect() as conn: conn.execute(text("SELECT 1"))
    except Exception: database = False
    return {"backend": True, "ffmpeg": shutil.which("ffmpeg") is not None, "funasr_import": model["funasr_import"], "paraformer_loaded": model["paraformer_loaded"], "vad_loaded": model["vad_loaded"], "punc_loaded": model["punc_loaded"], "model_device": model["device"], "database": database, "reason": model["model_error"]}
