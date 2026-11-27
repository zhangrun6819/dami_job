import csv
import os
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from typing import Annotated

import httpx
import openai
from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import db, importer, live_jobs, scorer

APP_DIR = Path(__file__).resolve().parent
UPLOAD_LIMIT = 10 * 1024 * 1024
score_lock = Lock()
public_demo = os.getenv("DAMI_PUBLIC_DEMO") == "1"
allowed_hosts = ["localhost", "127.0.0.1", "testserver"]
if public_demo and (render_host := os.getenv("RENDER_EXTERNAL_HOSTNAME")):
    allowed_hosts.append(render_host)


@asynccontextmanager
async def lifespan(app):
    if not public_demo:
        db.init_db()
    yield


app = FastAPI(title="大米求职", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)


@app.middleware("http")
async def local_writes(request: Request, call_next):
    if public_demo and request.method not in {"GET", "HEAD"}:
        return JSONResponse({"detail": "公开工作台只提供岗位浏览。"}, status_code=403)
    origin = request.headers.get("origin")
    if request.method in {"POST", "PATCH"} and origin is not None:
        expected = f"{request.url.scheme}://{request.url.netloc}"
        if origin != expected:
            return JSONResponse({"detail": "请在本地工作台发起操作。"}, status_code=403)
    return await call_next(request)


@app.exception_handler(scorer.ConfigurationError)
async def missing_key(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=503)


@app.exception_handler(scorer.ModelOutputError)
async def bad_model_output(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=502)


@app.exception_handler(openai.APIError)
async def model_api_error(request, exc):
    if isinstance(exc, openai.APIStatusError):
        status = exc.status_code
        detail = f"百炼返回 HTTP {status}。"
        if status in {401, 403}:
            detail += "请检查 API Key、地域及模型权限。"
        elif status == 429:
            detail += "请检查额度或稍后重试。"
        elif status == 400:
            detail += "请检查模型名称及其 JSON 模式支持情况。"
    else:
        detail = "百炼连接失败或请求超时，请检查网络及 DASHSCOPE_BASE_URL。"
    return JSONResponse({"detail": detail}, status_code=502)


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(APP_DIR / "index.html")


@app.get("/api/jobs")
def jobs(city: str | None = None, category: str | None = None,
         min_score: Annotated[int | None, Query(ge=0, le=100)] = None,
         applied: bool | None = None):
    if public_demo:
        try:
            return live_jobs.list_live_jobs(city, category, min_score, applied)
        except ValueError as exc:
            raise HTTPException(502, str(exc)) from exc
    return db.list_jobs(city, category, min_score, applied)


@app.get("/api/mode", include_in_schema=False)
def mode():
    return {"live": public_demo}


@app.post("/api/import")
async def import_file(request: Request, filename: Annotated[str, Query(min_length=1)]):
    extension = Path(filename).suffix.lower()
    if extension not in {".json", ".csv"}:
        raise HTTPException(415, "仅支持 JSON 或 CSV 文件。")
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > UPLOAD_LIMIT:
            raise HTTPException(413, "文件超过 10 MB。")
        content.extend(chunk)
    try:
        imported = await run_in_threadpool(importer.parse_export, content, extension)
    except (ValueError, csv.Error) as exc:
        raise HTTPException(422, f"文件导入失败：{exc}") from exc
    return {"received": len(imported), **await run_in_threadpool(db.import_jobs, imported)}


@app.post("/api/import/public")
def import_public():
    try:
        imported = importer.fetch_public_jobs()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, f"Notion 公开源拉取失败：{exc}") from exc
    return {"received": len(imported), **db.import_jobs(imported)}


@app.post("/api/score")
def score(limit: Annotated[int, Query(ge=1, le=10)] = 5):
    if not score_lock.acquire(blocking=False):
        raise HTTPException(409, "正在评分，请等待当前批次完成。")
    try:
        pending = db.unscored_jobs(limit)
        if not pending:
            return {"scored": 0}
        scores = scorer.score_jobs(pending)
        return {"scored": db.save_scores(pending, scores)}
    finally:
        score_lock.release()


@app.post("/api/jobs/{job_id}/greetings")
def greetings(job_id: int):
    job = db.get_job(job_id)
    if job is None:
        raise HTTPException(404, "岗位不存在。")
    return {"greetings": scorer.generate_greetings(job)}


@app.patch("/api/jobs/{job_id}/applied")
def mark_applied(job_id: int, applied: Annotated[bool, Body(embed=True)]):
    if not db.set_applied(job_id, applied):
        raise HTTPException(404, "岗位不存在。")
    return {"applied": applied}
