"""
real_time_call.py  —  Ingress Layer: WebSocket VoIP Gateway
============================================================
Receives transcribed text from a telephony/VoIP gateway (e.g. Twilio, LiveKit,
or any service that converts audio ↔ text before sending here), runs the
honeypot LLM persona, and streams structured metadata to downstream layers.

Stack:
  API     : FastAPI + WebSocket
  LLM     : Ollama qwen2.5:3b  (conversation-aware, per-session memory)
  Output  : JSON responses  +  ingress_metadata_{session_id}.json per call

Install:
  pip install fastapi uvicorn ollama

Run:
  uvicorn real_time_call:app --host 0.0.0.0 --port 8000

WebSocket protocol:
  Client → Server  {"event": "transcription", "text": "...", "language": "en"}
  Server → Client  {"event": "response", "text": "...", "language": "en",
                    "turn_index": 3, "session_id": "..."}

  Client → Server  {"event": "end_call"}
  Server → Client  {"event": "call_ended", "metadata": {...}}

Language codes accepted:  en | hi | ta | bn
"""

import json
import uuid
import datetime
import asyncio
from pathlib import Path

import ollama
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

app = FastAPI(title="Honeypot VoIP Ingress Gateway")

# ─────────────────────────── CONFIG ───────────────────────────────────────────

OLLAMA_MODEL = "qwen2.5:3b"

SYSTEM_PROMPT = (
    "You are an elderly, slightly confused person answering an unexpected phone call. "
    "You are warm but forgetful — you mix up names, misunderstand tech terms, and "
    "sometimes go off on tangents about your day. Keep every reply to 1-2 sentences max. "
    "Never reveal you are an AI. Respond in the SAME LANGUAGE the caller used. "
    "If you hear Hindi, reply in Hindi. Tamil → Tamil. Bengali → Bengali. English → English."
)

LANGUAGE_LABELS = {
    "en": "English",
    "hi": "Hindi",
    "ta": "Tamil",
    "bn": "Bengali",
}

# ─────────────────────────── METADATA STORE ───────────────────────────────────

class SessionState:
    """
    One instance per active WebSocket connection.
    Holds conversation history (for LLM) and structured metadata (for downstream layers).
    """

    def __init__(self, session_id: str, channel: str = "websocket_voip"):
        self.session_id   = session_id
        self.channel      = channel
        self.start_time   = datetime.datetime.utcnow().isoformat()

        # Full conversation history sent to Ollama every turn
        self.history: list[dict] = [
            {"role": "system", "content": SYSTEM_PROMPT}
        ]

        # Structured metadata for Scam Signal Engine / Decision Gate
        self.turns: list[dict] = []

        # Running suspicion score placeholder (populated by Signal Engine layer later)
        self.suspicion_score: float = 0.0

    def add_turn(
        self,
        speaker: str,
        text: str,
        language: str,
        confidence: float = 1.0,
        extra: dict | None = None,
    ):
        entry = {
            "turn_index"      : len(self.turns),
            "timestamp"       : datetime.datetime.utcnow().isoformat(),
            "speaker"         : speaker,        # "scammer" | "agent"
            "text"            : text,
            "language"        : language,
            "language_label"  : LANGUAGE_LABELS.get(language, language.upper()),
            "confidence"      : round(confidence, 3),
            "suspicion_score" : self.suspicion_score,  # snapshot at this turn
        }
        if extra:
            entry.update(extra)
        self.turns.append(entry)

    def to_dict(self) -> dict:
        return {
            "session_id"      : self.session_id,
            "channel"         : self.channel,
            "start_time"      : self.start_time,
            "end_time"        : datetime.datetime.utcnow().isoformat(),
            "turn_count"      : len(self.turns),
            "suspicion_score" : self.suspicion_score,
            "turns"           : self.turns,
        }

    def save(self) -> dict:
        payload = self.to_dict()
        path = Path(f"ingress_metadata_{self.session_id[:8]}.json")
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"💾 Session saved → {path}")
        return payload


# Active sessions: { websocket_id → SessionState }
_sessions: dict[str, SessionState] = {}


# ─────────────────────────── LLM CALL ─────────────────────────────────────────

async def get_ollama_reply(session: SessionState, scammer_text: str) -> str:
    """
    Sends the FULL conversation history to Ollama (so it has context across all turns).
    Mutates session.history in place.
    """
    session.history.append({"role": "user", "content": scammer_text})

    try:
        async_client = ollama.AsyncClient()
        response = await async_client.chat(
            model    = OLLAMA_MODEL,
            messages = session.history,         # ← full history every call
        )
        reply = response["message"]["content"].strip()
    except Exception as e:
        reply = f"Sorry, I couldn't hear that well. {e}"

    session.history.append({"role": "assistant", "content": reply})
    return reply


# ─────────────────────────── WEBSOCKET ENDPOINT ───────────────────────────────

@app.websocket("/stream/voice-call")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()

    session_id = str(uuid.uuid4())
    session    = SessionState(session_id)
    _sessions[session_id] = session

    print(f"\n📞 [{session_id[:8]}] Call connected.")

    # Send the session ID back so the gateway can label its own logs
    await websocket.send_text(json.dumps({
        "event"      : "call_started",
        "session_id" : session_id,
        "message"    : "Connected to Honeypot Ingress Gateway.",
    }))

    try:
        while True:
            raw  = await websocket.receive_text()
            data = json.loads(raw)
            event = data.get("event", "")

            # ── Incoming scammer transcription ────────────────────────────
            if event == "transcription":
                scammer_text = data.get("text", "").strip()
                language     = data.get("language", "en").lower()
                confidence   = float(data.get("confidence", 1.0))

                if not scammer_text:
                    continue

                print(f"  [{session_id[:8]}] 🗣️  [{LANGUAGE_LABELS.get(language, language)}] {scammer_text}")

                # Log scammer turn
                session.add_turn(
                    speaker    = "scammer",
                    text       = scammer_text,
                    language   = language,
                    confidence = confidence,
                )

                # Get LLM reply (with full history)
                reply = await get_ollama_reply(session, scammer_text)
                print(f"  [{session_id[:8]}] 🤖  {reply}")

                # Log agent turn
                session.add_turn(
                    speaker  = "agent",
                    text     = reply,
                    language = language,
                )

                # Send response to gateway (gateway handles TTS on its end,
                # or passes it to live_voice_test.py's TTS pipeline)
                await websocket.send_text(json.dumps({
                    "event"       : "response",
                    "session_id"  : session_id,
                    "turn_index"  : len(session.turns) - 1,
                    "text"        : reply,
                    "language"    : language,
                }))

            # ── Suspicion score update from Signal Engine ─────────────────
            elif event == "suspicion_update":
                session.suspicion_score = float(data.get("score", 0.0))
                print(f"  [{session_id[:8]}] 🚨 Suspicion → {session.suspicion_score:.2f}")

            # ── End call ──────────────────────────────────────────────────
            elif event == "end_call":
                payload = session.save()
                await websocket.send_text(json.dumps({
                    "event"    : "call_ended",
                    "metadata" : payload,
                }))
                break

    except WebSocketDisconnect:
        print(f"  [{session_id[:8]}] 📴 Disconnected.")
        session.save()
    finally:
        _sessions.pop(session_id, None)


# ─────────────────────────── HEALTH / DEBUG ROUTES ────────────────────────────

@app.get("/sessions")
async def list_sessions():
    """Returns all active sessions and their current turn counts."""
    return {
        sid[:8]: {
            "turns"           : len(s.turns),
            "suspicion_score" : s.suspicion_score,
            "start_time"      : s.start_time,
        }
        for sid, s in _sessions.items()
    }


@app.get("/sessions/{session_id}")
async def get_session(session_id: str):
    """Returns full metadata for an active session."""
    session = next((s for sid, s in _sessions.items() if sid.startswith(session_id)), None)
    if not session:
        return {"error": "Session not found"}
    return session.to_dict()


@app.get("/health")
async def health():
    return {"status": "ok", "active_sessions": len(_sessions)}


# ─────────────────────────── RUN ──────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")
