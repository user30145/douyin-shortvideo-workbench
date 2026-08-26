from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from app.api import analysis, asr, douyin, generation, reserved, system
from app.core.logging import configure_logging
from app.db.session import Base, engine
from app.db.migrations import ensure_local_schema
import app.models  # noqa: F401

configure_logging(); Base.metadata.create_all(engine); ensure_local_schema()
app = FastAPI(title="短片工作流 API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.include_router(system.router, prefix="/api")
app.include_router(asr.router, prefix="/api")
app.include_router(douyin.router, prefix="/api")
app.include_router(analysis.router, prefix="/api")
app.include_router(generation.router, prefix="/api")
app.include_router(reserved.router, prefix="/api")

@app.get("/api/info")
def root(): return {"name": "短片工作流", "version": "0.1.0"}

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="frontend-assets")

    @app.get("/{frontend_path:path}", include_in_schema=False)
    def frontend(frontend_path: str):
        return FileResponse(FRONTEND_DIST / "index.html")
