import asyncio
import json
from datetime import date, datetime, timezone

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from backend.config import (
    COUNTERPOINT_MODEL,
    DAILY_LIMIT_GLOBAL,
    DAILY_LIMIT_PER_IP,
    JUDGE_MODE,
    JUDGE_MODEL,
    PROMPT_VERSION,
    RELEVANCE_MODE,
    RELEVANCE_THRESHOLD,
)
from backend.database import get_cached_analysis, init_db
from backend.pipeline import analysis_generator
from backend.youtube_utils import get_transcript_text

init_db()

_rate_limit_state = {
    "utc_date": datetime.now(timezone.utc).date().isoformat(),
    "global_count": 0,
    "ip_counts": {},
}


app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Endpoints

@app.get("/health")
@app.get("/")
async def health_check():
    return {"status": "ok", "prompt_version": PROMPT_VERSION}

def _get_client_ip(req: Request) -> str:
    xff = req.headers.get("x-forwarded-for", "")
    if xff:
        first_ip = xff.split(",")[0].strip()
        if first_ip:
            return first_ip
    return req.client.host if req.client else "unknown"


def _reset_rate_limits_if_new_utc_day():
    today_utc = datetime.now(timezone.utc).date().isoformat()
    if _rate_limit_state["utc_date"] != today_utc:
        _rate_limit_state["utc_date"] = today_utc
        _rate_limit_state["global_count"] = 0
        _rate_limit_state["ip_counts"] = {}


@app.post("/analyze")
async def analyze(req: Request):
    data = await req.json()
    raw_text = data.get("text", "")
    published_date = data.get("published_date", None)
    page_url = data.get("page_url", "")
    today_date = date.today().isoformat()
    
    # Handle YouTube
    yt_url = ""
    if "youtube.com" in raw_text or "youtu.be" in raw_text:
        yt_url = raw_text.strip()
    elif raw_text.startswith("[TRANSCRIPT MISSING]") and ("youtube.com" in page_url or "youtu.be" in page_url):
        yt_url = page_url.strip()

    if yt_url:
        transcript = await asyncio.to_thread(get_transcript_text, yt_url)
        if transcript:
            print(f"[YouTube] Fetched transcript via backend ({len(transcript)} chars) for {yt_url}", flush=True)
            raw_text = transcript
        else:
            return StreamingResponse(
                iter([json.dumps({"status": "error", "message": "No transcript found."}) + "\n"]),
                media_type="application/x-ndjson"
            )

    # Check cache first; cache hits are never counted or blocked
    cache_version_key = f"{PROMPT_VERSION}:{COUNTERPOINT_MODEL}:{RELEVANCE_MODE}:{RELEVANCE_THRESHOLD}:{JUDGE_MODE}:{JUDGE_MODEL}"
    cached = await asyncio.to_thread(get_cached_analysis, raw_text, cache_version_key)
    stream_headers = {
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
        "Connection": "keep-alive",
    }
    if cached:
        return StreamingResponse(
            iter([json.dumps({"status": "complete", "data": cached}) + "\n"]),
            media_type="application/x-ndjson",
            headers=stream_headers,
        )

    # Enforce per-IP and global daily limits only when running the pipeline
    _reset_rate_limits_if_new_utc_day()
    client_ip = _get_client_ip(req)
    ip_count = _rate_limit_state["ip_counts"].get(client_ip, 0)
    if ip_count >= DAILY_LIMIT_PER_IP or _rate_limit_state["global_count"] >= DAILY_LIMIT_GLOBAL:
        return JSONResponse(
            status_code=429,
            content={"error": "limit_reached", "message": "Daily limit reached. Try again tomorrow."},
        )

    _rate_limit_state["ip_counts"][client_ip] = ip_count + 1
    _rate_limit_state["global_count"] += 1

    return StreamingResponse(
        analysis_generator(raw_text, published_date=published_date, today_date=today_date, page_url=page_url, skip_cache=True),
        media_type="application/x-ndjson",
        headers=stream_headers,
    )