"""FastAPI daemon server + WebSocket live hub for dictate_agent."""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from config_loader import BASE_DIR, AppConfig, load_config
from daemon.audio_stream import AudioStreamRecorder
from daemon.stt_engine import OfflineSTTEngine
from engine.knowledge_loader import KnowledgeBase
from engine.orchestrator import Orchestrator
from memory.store import MemoryStore
from tools.clipboard import copy_to_clipboard, notify_desktop


class ProcessDictationRequest(BaseModel):
    text: str
    session_id: int | None = None
    mode: str | None = None
    project_path: str | None = None


class CreateSessionRequest(BaseModel):
    title: str = "Yeni Dikte Oturumu"
    active_project_path: str | None = None
    mode: str = "deep"


class ChatTurnRequest(BaseModel):
    text: str


class ClipboardCopyRequest(BaseModel):
    text: str | None = None
    session_id: int | None = None


class MemoryCreateRequest(BaseModel):
    title: str
    content: str
    category: str = "preference"
    domain: str = "general"
    keywords: str = ""


class VisionCreateRequest(BaseModel):
    title: str
    statement: str
    scope: str = "global"
    principles: list[str] = []
    goals: list[str] = []
    anti_goals: list[str] = []
    active: bool = True


class VisionUpdateRequest(BaseModel):
    title: str | None = None
    statement: str | None = None
    scope: str | None = None
    principles: list[str] | None = None
    goals: list[str] | None = None
    anti_goals: list[str] | None = None
    active: bool | None = None


class ConfigModelUpdateRequest(BaseModel):
    fast_model: str | None = None
    synthesis_model: str | None = None
    evaluator_model: str | None = None
    target_score: float | None = None
    max_refinement_rounds: int | None = None


class PopupCommandRequest(BaseModel):
    command: str  # show, hide, toggle, focus_dictate


class TranscribeFileRequest(BaseModel):
    wav_path: str


class WebSocketHub:
    """Manages connected pop-up and web UI WebSocket clients."""

    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self.clients.discard(ws)

    async def broadcast(self, event_type: str, payload: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        msg = {"event": event_type, "data": payload}
        for ws in list(self.clients):
            try:
                await ws.send_json(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


def create_app(cfg: AppConfig | None = None, orchestrator: Orchestrator | None = None) -> FastAPI:
    app_cfg = cfg or load_config()
    hub = WebSocketHub()

    store = orchestrator.store if orchestrator else MemoryStore(app_cfg.db_path)
    kb = orchestrator.kb if orchestrator else KnowledgeBase(app_cfg.knowledge_dir)
    orch = orchestrator or Orchestrator(cfg=app_cfg, store=store, kb=kb)
    stt = OfflineSTTEngine(app_cfg.stt)
    recorder = AudioStreamRecorder(
        sample_rate=app_cfg.stt.sample_rate,
        vad_silence_ms=app_cfg.stt.vad_silence_ms,
        max_chunk_seconds=app_cfg.stt.max_chunk_seconds,
    )

    state: dict[str, Any] = {
        "active_session_id": None,
        "live_transcript_parts": [],
        "stt_queue": None,
        "stt_worker": None,
        "idle_task": None,
    }

    async def _forward_event(event_type: str, payload: dict[str, Any]) -> None:
        await hub.broadcast(event_type, payload)

    orch.add_listener(_forward_event)

    async def _stt_worker_loop() -> None:
        q: asyncio.Queue[bytes] = state["stt_queue"]
        while True:
            pcm = await q.get()
            try:
                res = await stt.transcribe_pcm(pcm)
                text = (res.get("text") or "").strip()
                if text:
                    state["live_transcript_parts"].append(text)
                    joined = " ".join(state["live_transcript_parts"]).strip()
                    await hub.broadcast("stt_chunk", {"delta": text, "full_text": joined})
            except Exception as exc:
                await hub.broadcast("error", {"source": "stt", "message": str(exc)})
            finally:
                q.task_done()

    async def _idle_unloader_loop() -> None:
        while True:
            await asyncio.sleep(30)
            if not recorder.is_recording and stt.unload_if_idle():
                await hub.broadcast("stt_status", {"status": "unloaded", "model_loaded": False})

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        state["stt_queue"] = asyncio.Queue()
        state["stt_worker"] = asyncio.create_task(_stt_worker_loop())
        state["idle_task"] = asyncio.create_task(_idle_unloader_loop())
        try:
            yield
        finally:
            if recorder.is_recording:
                await recorder.stop()
            for task_key in ("stt_worker", "idle_task"):
                t = state.get(task_key)
                if t:
                    t.cancel()
            store.close()

    app = FastAPI(title="Dictate Agent Daemon", version="1.0.0", lifespan=lifespan)

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "ok": True,
            "recording": recorder.is_recording,
            "stt_loaded": stt.is_loaded,
            "stt_model": app_cfg.stt.model_size,
            "active_session_id": state["active_session_id"],
            "ws_clients": len(hub.clients),
            "llm_base_url": app_cfg.llm.base_url,
            "models": {
                "fast": app_cfg.llm.fast_model,
                "synthesis": app_cfg.llm.synthesis_model,
                "evaluator": app_cfg.llm.evaluator_model,
            },
        }

    # -------------------- Dictation Control --------------------
    async def _start_dictation(session_id: int | None = None, project_path: str | None = None) -> dict[str, Any]:
        if recorder.is_recording:
            return {"ok": True, "recording": True, "session_id": state["active_session_id"]}
        if session_id is None:
            if state["active_session_id"] is None:
                sess = await asyncio.to_thread(store.create_session, "Canlı Dikte", project_path, "deep")
                state["active_session_id"] = sess["id"]
        else:
            state["active_session_id"] = session_id

        state["live_transcript_parts"] = []

        async def _on_chunk(pcm: bytes) -> None:
            q: asyncio.Queue[bytes] | None = state.get("stt_queue")
            if q is not None:
                await q.put(pcm)

        await recorder.start(_on_chunk)
        await hub.broadcast("stt_status", {"status": "recording", "session_id": state["active_session_id"]})
        await asyncio.to_thread(notify_desktop, "Dictate Agent", "Dinliyorum...")
        return {"ok": True, "recording": True, "session_id": state["active_session_id"]}

    async def _stop_dictation(auto_process: bool = True, mode: str | None = None) -> dict[str, Any]:
        if not recorder.is_recording:
            return {"ok": True, "recording": False, "transcript": ""}
        await recorder.stop()
        q: asyncio.Queue[bytes] | None = state.get("stt_queue")
        if q is not None:
            await asyncio.wait_for(q.join(), timeout=15.0)
        transcript = " ".join(state["live_transcript_parts"]).strip()
        await hub.broadcast("stt_status", {"status": "stopped", "transcript": transcript})

        result = None
        if auto_process and transcript:
            result = await orch.process_dictation(
                raw_text=transcript,
                session_id=state["active_session_id"],
                mode=mode,
            )
            state["active_session_id"] = result["session_id"]
        return {"ok": True, "recording": False, "transcript": transcript, "result": result}

    @app.post("/api/dictate/start")
    async def dictate_start(session_id: int | None = None, project_path: str | None = None) -> dict[str, Any]:
        return await _start_dictation(session_id=session_id, project_path=project_path)

    @app.post("/api/dictate/stop")
    async def dictate_stop(auto_process: bool = True, mode: str | None = None) -> dict[str, Any]:
        return await _stop_dictation(auto_process=auto_process, mode=mode)

    @app.post("/api/dictate/toggle")
    async def dictate_toggle(session_id: int | None = None, auto_process: bool = True) -> dict[str, Any]:
        if recorder.is_recording:
            return await _stop_dictation(auto_process=auto_process)
        return await _start_dictation(session_id=session_id)

    @app.post("/api/dictate/process")
    async def dictate_process(req: ProcessDictationRequest) -> dict[str, Any]:
        if not req.text.strip():
            raise HTTPException(status_code=400, detail="Metin boş olamaz.")
        res = await orch.process_dictation(
            raw_text=req.text.strip(),
            session_id=req.session_id,
            mode=req.mode,
            project_path=req.project_path,
        )
        state["active_session_id"] = res["session_id"]
        return res

    @app.post("/api/dictate/transcribe-file")
    async def transcribe_file(req: TranscribeFileRequest) -> dict[str, Any]:
        p = Path(req.wav_path)
        if not p.exists():
            raise HTTPException(status_code=404, detail="Ses dosyası bulunamadı.")
        return await stt.transcribe_wav(str(p))

    # -------------------- Sessions & Chat --------------------
    @app.get("/api/sessions")
    async def list_sessions(limit: int = 50) -> list[dict[str, Any]]:
        return await asyncio.to_thread(store.list_sessions, limit)

    @app.post("/api/sessions")
    async def create_session(req: CreateSessionRequest) -> dict[str, Any]:
        sess = await asyncio.to_thread(store.create_session, req.title, req.active_project_path, req.mode)
        state["active_session_id"] = sess["id"]
        return sess

    @app.get("/api/sessions/{session_id}")
    async def get_session(session_id: int) -> dict[str, Any]:
        detail = await asyncio.to_thread(store.get_session_detail, session_id)
        if not detail:
            raise HTTPException(status_code=404, detail="Oturum bulunamadı.")
        state["active_session_id"] = session_id
        return detail

    @app.delete("/api/sessions/{session_id}")
    async def delete_session(session_id: int) -> dict[str, Any]:
        ok = await asyncio.to_thread(store.delete_session, session_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Oturum bulunamadı.")
        if state["active_session_id"] == session_id:
            state["active_session_id"] = None
        return {"ok": True}

    @app.post("/api/sessions/{session_id}/chat")
    async def session_chat(session_id: int, req: ChatTurnRequest) -> dict[str, Any]:
        if not req.text.strip():
            raise HTTPException(status_code=400, detail="Mesaj boş olamaz.")
        try:
            return await orch.process_chat_turn(session_id=session_id, user_text=req.text.strip())
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # -------------------- Clipboard & Popup --------------------
    @app.post("/api/clipboard/copy")
    async def clipboard_copy(req: ClipboardCopyRequest) -> dict[str, Any]:
        text = req.text
        if not text:
            latest = await asyncio.to_thread(store.get_latest_output, req.session_id or state["active_session_id"])
            if not latest:
                latest = await asyncio.to_thread(store.get_latest_output, None)
            text = latest["content"] if latest else ""
        if not text:
            raise HTTPException(status_code=404, detail="Kopyalanacak çıktı bulunamadı.")
        ok = await asyncio.to_thread(copy_to_clipboard, text)
        if ok:
            await hub.broadcast("clipboard_copied", {"length": len(text)})
            await asyncio.to_thread(notify_desktop, "Dictate Agent", "Nihai çıktı panoya kopyalandı.")
        return {"ok": ok, "length": len(text)}

    @app.post("/api/popup/command")
    async def popup_command(req: PopupCommandRequest) -> dict[str, Any]:
        await hub.broadcast("popup_command", {"command": req.command})
        return {"ok": True, "command": req.command, "clients": len(hub.clients)}

    # -------------------- Memories & Visions & Knowledge --------------------
    @app.get("/api/memories")
    async def list_memories(domain: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        return await asyncio.to_thread(store.list_memories, domain, limit)

    @app.get("/api/memories/search")
    async def search_memories(q: str, limit: int = 10) -> list[dict[str, Any]]:
        return await asyncio.to_thread(store.search_memories, q, limit)

    @app.post("/api/memories")
    async def create_memory(req: MemoryCreateRequest) -> dict[str, Any]:
        return await asyncio.to_thread(
            store.add_memory,
            req.title,
            req.content,
            req.category,
            req.domain,
            req.keywords,
        )

    @app.delete("/api/memories/{memory_id}")
    async def delete_memory(memory_id: int) -> dict[str, Any]:
        ok = await asyncio.to_thread(store.delete_memory, memory_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Hafıza kaydı bulunamadı.")
        return {"ok": True}

    @app.get("/api/visions")
    async def list_visions(active_only: bool = False) -> list[dict[str, Any]]:
        return await asyncio.to_thread(store.list_visions, active_only)

    @app.post("/api/visions")
    async def create_vision(req: VisionCreateRequest) -> dict[str, Any]:
        return await asyncio.to_thread(
            store.add_vision,
            req.title,
            req.statement,
            req.scope,
            req.principles,
            req.goals,
            req.anti_goals,
            req.active,
        )

    @app.put("/api/visions/{vision_id}")
    async def update_vision(vision_id: int, req: VisionUpdateRequest) -> dict[str, Any]:
        updated = await asyncio.to_thread(store.update_vision, vision_id, **req.model_dump())
        if not updated:
            raise HTTPException(status_code=404, detail="Vizyon bulunamadı.")
        return updated

    @app.get("/api/knowledge")
    async def get_knowledge() -> dict[str, Any]:
        return kb.summary()

    @app.get("/api/config")
    async def get_config() -> dict[str, Any]:
        return {
            "llm": {
                "fast_model": app_cfg.llm.fast_model,
                "synthesis_model": app_cfg.llm.synthesis_model,
                "evaluator_model": app_cfg.llm.evaluator_model,
                "target_score": app_cfg.llm.target_score,
                "max_refinement_rounds": app_cfg.llm.max_refinement_rounds,
                "base_url": app_cfg.llm.base_url,
            },
            "stt": app_cfg.stt.model_dump(),
            "clipboard": app_cfg.clipboard.model_dump(),
        }

    @app.put("/api/config/models")
    async def update_models(req: ConfigModelUpdateRequest) -> dict[str, Any]:
        if req.fast_model:
            app_cfg.llm.fast_model = req.fast_model
        if req.synthesis_model:
            app_cfg.llm.synthesis_model = req.synthesis_model
        if req.evaluator_model:
            app_cfg.llm.evaluator_model = req.evaluator_model
        if req.target_score is not None:
            app_cfg.llm.target_score = req.target_score
        if req.max_refinement_rounds is not None:
            app_cfg.llm.max_refinement_rounds = req.max_refinement_rounds
        return {"ok": True, "llm": await get_config()}

    # -------------------- WebSocket Live --------------------
    @app.websocket("/ws/live")
    async def ws_live(websocket: WebSocket) -> None:
        await hub.connect(websocket)
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            hub.disconnect(websocket)
        except Exception:
            hub.disconnect(websocket)

    # -------------------- Vanilla Web Companion --------------------
    web_dir = BASE_DIR / "web"
    if web_dir.exists():
        app.mount("/static", StaticFiles(directory=str(web_dir)), name="static")

        @app.get("/")
        async def index_page() -> FileResponse:
            return FileResponse(str(web_dir / "index.html"))

    return app


app = create_app()
