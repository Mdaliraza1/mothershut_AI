"""HTTP and WebSocket route handlers."""
import asyncio
import json
import tempfile
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Request, UploadFile, File, Form, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from app.config import (
    BASE_DIR,
    OPENAI_REQUEST_TIMEOUT,
    VOICE,
    VOICE_PROCESS_TIMEOUT,
    WS_CHUNK_TIMEOUT,
    WS_RECORDING_MAX_SECONDS,
)
from app.helpers import log
from app.limiter import limiter
from app import voice
import openai

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@router.get("/")
def health():
    return {"status": "ok", "service": "Maya AI Waiter"}


@router.get("/web")
def web(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})


def _delete_after_send(path: Path) -> None:
    """Remove temp file after response is sent (avoids accumulation of TTS files)."""
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


@router.get("/audio/{filename}")
async def serve_audio(filename: str, background_tasks: BackgroundTasks):
    """Serve audio files from temp directory; delete after send to avoid temp buildup."""
    temp_dir = Path(tempfile.gettempdir())
    file_path = temp_dir / filename
    try:
        file_path.resolve().relative_to(temp_dir.resolve())
    except ValueError:
        return JSONResponse({"error": "Invalid file path"}, status_code=403)
    if not file_path.exists():
        return JSONResponse({"error": "File not found"}, status_code=404)
    background_tasks.add_task(_delete_after_send, file_path)
    return FileResponse(file_path, media_type="audio/wav")


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket endpoint for real-time audio streaming."""
    await websocket.accept()
    log("🔌 WebSocket client connected")

    table_number = int(websocket.query_params.get("table_number", 1))
    current_session_id = None

    try:
        while True:
            try:
                metadata_raw = await websocket.receive_text()
            except WebSocketDisconnect:
                log("🔌 WebSocket client disconnected")
                return
            except Exception as e:
                log(f"❌ Error receiving message: {e}")
                return

            metadata = json.loads(metadata_raw)
            if metadata.get("type") != "audio":
                continue

            current_session_id = str(uuid.uuid4())
            session_start_time = time.time()
            table_number = metadata.get("table_number", table_number)
            selected_language = metadata.get("selected_language", "english")
            mime_type = metadata.get("mime_type")
            filename = metadata.get("filename")
            expected_size = metadata.get("size", 0)

            audio_chunks = []
            chunks_received = 0
            max_chunks = 10000

            while chunks_received < max_chunks:
                try:
                    message = await asyncio.wait_for(websocket.receive(), timeout=WS_CHUNK_TIMEOUT)
                except asyncio.TimeoutError:
                    log("⏱️ Timeout waiting for audio chunks, skipping this recording")
                    audio_chunks = []
                    break
                except WebSocketDisconnect:
                    log("🔌 WebSocket client disconnected during audio reception")
                    return
                except Exception as e:
                    error_str = str(e).lower()
                    if "disconnect" in error_str or "close" in error_str:
                        log("🔌 WebSocket disconnected (detected in exception)")
                        return
                    log(f"❌ Error receiving audio chunk: {e}")
                    audio_chunks = []
                    break

                chunks_received += 1

                if "text" in message:
                    try:
                        data = json.loads(message["text"])
                        if data.get("type") == "audio":
                            log("⚠️ New recording started while receiving previous one, discarding old chunks")
                            audio_chunks = []
                            metadata = data
                            current_session_id = str(uuid.uuid4())
                            session_start_time = time.time()
                            table_number = data.get("table_number", table_number)
                            selected_language = data.get("selected_language", selected_language)
                            expected_size = data.get("size", 0)
                            continue
                        elif data.get("type") == "audio_end":
                            break
                    except (json.JSONDecodeError, TypeError):
                        pass

                if "bytes" in message:
                    chunk = message["bytes"]
                    if 0 < len(chunk) <= 65536:
                        audio_chunks.append(chunk)
                    else:
                        log(f"⚠️ Invalid chunk size: {len(chunk)} bytes, skipping")

            if not audio_chunks:
                log("⚠️ No audio chunks received, skipping processing")
                continue

            if time.time() - session_start_time > WS_RECORDING_MAX_SECONDS:
                log(f"⚠️ Recording took too long ({time.time() - session_start_time:.1f}s), skipping")
                continue

            audio_data = b"".join(audio_chunks)
            if expected_size > 0:
                size_diff = abs(len(audio_data) - expected_size)
                size_tolerance = expected_size * 0.1
                if size_diff > size_tolerance:
                    log(f"⚠️ Audio size mismatch: expected {expected_size}, got {len(audio_data)}")

            try:
                response_data = await asyncio.wait_for(
                    asyncio.to_thread(
                        voice.process_voice_input,
                        audio_data,
                        table_number,
                        selected_language,
                        mime_type,
                        filename,
                    ),
                    timeout=VOICE_PROCESS_TIMEOUT,
                )
            except asyncio.TimeoutError:
                log("⏱️ Voice processing timed out (Whisper/GPT/TTS took too long)")
                response_data = {
                    "reply_text": "Sorry, that took too long. Please try again.",
                    "audio_path": "",
                    "session_end": False,
                    "transcript": "",
                    "error": "timeout",
                }
            current_session_id = None

            reply_text = response_data.get("reply_text", "").strip()
            if reply_text:
                log(f"💬 Response: {reply_text}")

            try:
                await websocket.send_json(response_data)
            except (WebSocketDisconnect, RuntimeError):
                log("🔌 WebSocket disconnected before sending response")
                return

    except WebSocketDisconnect:
        log("🔌 WebSocket client disconnected")
    except Exception as e:
        error_str = str(e).lower()
        if "disconnect" in error_str or "close" in error_str:
            log("🔌 WebSocket disconnected")
        else:
            log(f"❌ WebSocket error: {e}")


@router.post("/tts")
@limiter.limit("30/minute")
async def tts(request: Request, background_tasks: BackgroundTasks, text: str = Form(...)):
    speech = openai.audio.speech.create(
        model="gpt-4o-mini-tts",
        voice=VOICE,
        input=text,
        response_format="wav",
        timeout=OPENAI_REQUEST_TIMEOUT,
    )
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".wav")
    tmp.close()
    speech.stream_to_file(tmp.name)
    background_tasks.add_task(_delete_after_send, Path(tmp.name))
    return FileResponse(tmp.name, media_type="audio/wav")


@router.post("/voice")
@limiter.limit("30/minute")
async def voice_endpoint(
    request: Request,
    audio: UploadFile = File(...),
    table_number: int | None = Form(None),
    selected_language: str | None = Form("english"),
):
    try:
        raw = await audio.read()
        if not raw:
            return JSONResponse({"error": "Empty audio"}, status_code=400)
        safe_table = table_number or 1
        response_data = await asyncio.to_thread(
            voice.process_voice_input,
            raw,
            safe_table,
            selected_language or "english",
            mime_type=audio.content_type,
            filename=audio.filename,
        )
        return JSONResponse(response_data)
    except Exception as e:
        log(f"❌ /voice error: {e}")
        return JSONResponse({"error": "Processing failed"}, status_code=500)
