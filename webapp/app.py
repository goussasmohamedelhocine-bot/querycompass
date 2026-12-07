"""
Text-to-SQL web application (FastAPI).

Run:   uvicorn app:app --host 127.0.0.1 --port 8000
Open:  http://127.0.0.1:8000

The heavy work is done by text2sql_engine.py (the pipeline from the notebooks). This file only exposes it over HTTP:
    GET  /               the web page
    GET  /api/health     status of every component
    POST /api/ask        {"question": "...", "variant": "V3" (optional)}  ->  SQL + result + diagnostics
"""
import os
import traceback
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

try:                                           # optional: load variables from a .env file
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

API_KEY = os.getenv("API_KEY", "")             # if set, every /api/ask call must send the header X-API-Key
STATE = {"engine": None, "error": None}


@asynccontextmanager
async def lifespan(app):
    """Load the engine once at startup (connects to PostgreSQL, loads the embedding model and the schema metadata)."""
    try:
        import text2sql_engine
        STATE["engine"] = text2sql_engine
    except Exception as e:                     # keep the server alive and explain what is wrong
        STATE["error"] = f"{type(e).__name__}: {e}"
        traceback.print_exc()
    yield


app = FastAPI(title="Text-to-SQL for enterprise databases", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static")), name="static")


class AskRequest(BaseModel):
    question: str
    variant: Optional[str] = None


@app.get("/")
def home():
    return FileResponse(os.path.join(os.path.dirname(__file__), "static", "index.html"))


@app.get("/api/health")
def health():
    if STATE["engine"] is None:
        return {"ready": False, "error": STATE["error"],
                "hint": "Run notebook A (offline) first, check DB_URL / RO_URL, and install the requirements."}
    return {"ready": True, **STATE["engine"].health()}


@app.post("/api/ask")
def ask(req: AskRequest, x_api_key: Optional[str] = Header(default=None)):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing API key.")
    if STATE["engine"] is None:
        raise HTTPException(status_code=503, detail=f"Engine not ready: {STATE['error']}")
    try:
        return STATE["engine"].ask(req.question, req.variant)
    except ValueError as e:                    # bad input (empty / too long / unknown variant)
        raise HTTPException(status_code=400, detail=str(e))
    except NotImplementedError as e:           # no LLM configured
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {str(e)[:300]}")
