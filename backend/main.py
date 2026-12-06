import asyncio
import os
import re
from contextlib import asynccontextmanager
from typing import Annotated, Optional
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from langchain_core.messages import HumanMessage
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from pydantic import BaseModel

from utils.json_utils import sanitize_for_json
from utils.language_utils import detect_language, get_localized_text
from utils.logging_config import logger
from workflow.graph import close_checkpointer, create_graph, seed_default_memory

load_dotenv()

trace.set_tracer_provider(TracerProvider())
tracer = trace.get_tracer(__name__)

UPLOAD_DIR = os.getenv("UPLOAD_DIR", "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)
REQUEST_TIMEOUT_S = float(os.getenv("REQUEST_TIMEOUT_S", "42.0"))
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024 * 1024)))
_ALLOWED_EXTENSIONS = {".csv", ".parquet", ".txt", ".md", ".pdf"}

app_graph = None


def _allowed_data_roots() -> list[str]:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    return [
        os.path.realpath(UPLOAD_DIR),
        os.path.realpath(os.path.join(base_dir, "uploads")),
        os.path.realpath(os.path.join(base_dir, "tests", "datasets")),
        os.path.realpath(os.path.join(base_dir, "..", "tests", "datasets")),
    ]


def _validate_dataset_path(file_path: Optional[str]) -> str:
    if not file_path:
        return ""
    real_target = os.path.realpath(file_path)
    for root in _allowed_data_roots():
        try:
            if os.path.commonpath([real_target, root]) == root:
                return real_target
        except ValueError:
            continue
    raise HTTPException(status_code=400, detail="file_path must reside inside allowed upload/dataset directories.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    global app_graph
    logger.info("Initializing The Council Agent Graph...")
    await asyncio.to_thread(seed_default_memory)
    app_graph = await create_graph()

    if os.getenv("SKIP_WARMUP", "0") != "1":
        try:
            from engines.data_engine import DataEngine

            csv_path = os.path.join(UPLOAD_DIR, "Liquor_Sales.csv")
            if os.path.exists(csv_path):
                logger.info("Warming up DataEngine singleton cache...")
                de = DataEngine()
                await asyncio.to_thread(de.load_data, csv_path)
                logger.info("DataEngine cache warmed up successfully.")
        except Exception as e:
            logger.warning(f"DataEngine Warmup Failed: {e}")

        try:
            from engines.decision_engine import decision_engine

            if decision_engine.enabled:
                logger.info("Warming up THX-01 DecisionEngine on CPU...")
                await asyncio.to_thread(decision_engine._ensure_agent)
        except Exception as e:
            logger.warning(f"DecisionEngine Warmup Failed: {e}")

    yield
    logger.info("Shutting down...")
    await close_checkpointer()


app = FastAPI(
    title="The Council 2.0 API",
    description="Autonomous AI Analysis System",
    version="2.0.0",
    lifespan=lifespan,
)

FastAPIInstrumentor.instrument_app(app)

allowed_origins = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "http://localhost:3000").split(",") if o.strip()]
allow_creds = "*" not in allowed_origins

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=allow_creds,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def root():
    return {"status": "active", "system": "The Council 2.0", "version": "2.0.0"}


@app.get("/health")
async def health_check():
    return {"status": "healthy"}


class ChatRequest(BaseModel):
    message: str
    session_id: str = "default"
    file_path: Optional[str] = None


@app.post("/chat")
async def chat(request: ChatRequest):
    if app_graph is None:
        return {"response": "System is still initializing...", "agent": "system", "status": "error"}

    safe_file = _validate_dataset_path(request.file_path)
    detected_lang = detect_language(request.message)

    # Reset per-turn transient payload fields so stale charts/data never bleed across turns
    # (keep last_turn_summary in SQLite checkpointer so follow-ups within a session can reference it)
    input_state = {
        "messages": [HumanMessage(content=request.message)],
        "language": detected_lang,
        "active_file": safe_file,
        "raw_data_context": None,
        "visual_schema": None,
        "wants_chart": False,
        "query_plan": None,
        "reflection_retries": 0,
        "error": None,
    }

    config = {"configurable": {"thread_id": request.session_id}}
    logger.info(f"Processing request: {request.message[:50]}...")

    try:
        with logger.contextualize(session_id=request.session_id):
            logger.info("Starting graph execution")
            output = await asyncio.wait_for(
                app_graph.ainvoke(input_state, config=config),
                timeout=REQUEST_TIMEOUT_S,
            )

            messages = output.get("messages", [])
            last_message = messages[-1] if messages else HumanMessage(content="No response generated")
            raw_data = sanitize_for_json(output.get("raw_data_context", None))
            visual_cfg = sanitize_for_json(output.get("visual_schema", None))

            return {
                "response": str(last_message.content),
                "visual_data": raw_data,
                "visual_config": visual_cfg,
                "agent": last_message.name if hasattr(last_message, "name") else "unknown",
                "status": "success",
            }

    except asyncio.TimeoutError:
        with logger.contextualize(session_id=request.session_id):
            logger.warning(f"Timeout ({REQUEST_TIMEOUT_S}s) reached for message: {request.message[:50]}")
            return {
                "response": get_localized_text(detected_lang, "timeout_error", seconds=int(REQUEST_TIMEOUT_S)),
                "agent": "system",
                "status": "timeout",
            }
    except Exception as e:
        with logger.contextualize(session_id=request.session_id):
            logger.error(f"Error processing chat. State: {input_state} | Error: {e}")
            return {
                "response": get_localized_text(detected_lang, "generic_error"),
                "agent": "system",
                "status": "error",
            }


@app.post("/upload")
async def upload_file(file: Annotated[UploadFile, File(...)]):
    raw_name = os.path.basename(file.filename or "")
    if not raw_name or raw_name in (".", ".."):
        raise HTTPException(status_code=400, detail="Invalid filename.")

    ext = os.path.splitext(raw_name)[1].lower()
    if ext not in _ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Unsupported file extension '{ext}'.")

    safe_filename = re.sub(r"[^a-zA-Z0-9._ -]", "_", raw_name).strip(". ")
    if not safe_filename or safe_filename in (".", ".."):
        raise HTTPException(status_code=400, detail="Invalid sanitized filename.")

    file_path = os.path.realpath(os.path.join(UPLOAD_DIR, safe_filename))
    upload_root = os.path.realpath(UPLOAD_DIR)
    if os.path.commonpath([file_path, upload_root]) != upload_root:
        raise HTTPException(status_code=400, detail="Path traversal detected.")

    logger.info(f"Uploading file: {safe_filename}")
    total_bytes = 0
    with open(file_path, "wb") as buffer:
        while chunk := await file.read(1024 * 1024):
            total_bytes += len(chunk)
            if total_bytes > MAX_UPLOAD_BYTES:
                buffer.close()
                os.remove(file_path)
                raise HTTPException(status_code=413, detail="Uploaded file exceeds size limit.")
            buffer.write(chunk)

    return {"filename": safe_filename, "path": file_path, "status": "uploaded"}


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
