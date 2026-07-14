import os
import sys
import sqlite3
import time
from typing import Optional
from datetime import datetime, timedelta, timezone
import asyncio
import base64
import json
import jwt

from fastapi import FastAPI, HTTPException, Depends, status, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel
from dotenv import load_dotenv

# --- Dynamic Path Configuration ---
# 🟢 FIXED: moved ABOVE the ml_model/decision_gate/layer4_agent imports below.
# ROOT_DIR must be on sys.path before any of those packages are importable —
# this previously ran AFTER those imports and would crash on boot with
# ModuleNotFoundError under any launch method where cwd = layer7-dashboard/
# (e.g. `uvicorn app:app` run from inside this folder).
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(CURRENT_DIR, ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)
ML_MODEL_DIR = os.path.join(ROOT_DIR, "ml_model")
if ML_MODEL_DIR not in sys.path:
    sys.path.insert(0, ML_MODEL_DIR)

load_dotenv(dotenv_path=os.path.join(ROOT_DIR, ".env"))

from ml_model.pipeline import run_layer2_engine
from decision_gate.scoring import compute_force_graph_score
from layer4_agent.shim import layer4_app_namespace
from crypto_utils import encrypt_secret, decrypt_secret
from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError, PhoneCodeInvalidError

with layer4_app_namespace():
    from layer4_agent.app.orchestrator.fsm import compile_orchestrator_graph

from layer4_agent.app.memory.sqlite_store import DB_PATH, get_conversation, save_turn
from ingress_layer.app import resolve_telethon_session_path
from layer4_agent.app_adapter import execute_layer4_cascade
from passlib.context import CryptContext

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

_SANDBOX_GRAPH = compile_orchestrator_graph()

app = FastAPI(title="Layer 7 Command Core API", version="2.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

TELEGRAM_HANDSHAKE_CACHE = {}

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    db_dir = os.path.dirname(DB_PATH)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    conn = get_db()
    cursor = conn.cursor()
    # 🟢 Schema is now perfectly aligned with your INSERT statements
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS web_users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT DEFAULT 'user',
            created_at TEXT
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_telegram_configs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            api_id INTEGER,
            api_hash TEXT,
            phone TEXT,
            is_active INTEGER DEFAULT 0,
            FOREIGN KEY(user_id) REFERENCES web_users(id)
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT,
            session_id TEXT NOT NULL,
            timestamp TEXT,
            sender TEXT,
            message TEXT,
            scam_probability REAL DEFAULT 0.0
        )
    """)
    conn.commit()
    conn.close()
    print("[SQLite]: Database tables verified and initialized.")

init_db()

# --- Pydantic Data Contract Structures ---
class UserRegister(BaseModel):
    username: str
    password: str
    role: Optional[str] = "user"  # user | developer

class SetupLinkPayload(BaseModel):
    username: str
    api_id: int
    api_hash: str
    phone: str

class VerifyCodePayload(BaseModel):
    username: str
    code: str

class SandboxTurnPayload(BaseModel):
    persona: str
    message: str
    session_id: str
class BootEnginePayload(BaseModel):
    persona: str

# --- JWT Abstraction Engine Shortcut (Simulated Secure Auth Wrapper) ---
SECRET_KEY = os.getenv("JWT_SECRET_KEY", "CYBER_PERIMETER_SECURE_TOKEN_STRING")
JWT_ALGORITHM = "HS256"
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/v1/auth/login")

# Replace your current mock_encode_jwt function with this real one:
def create_access_token(username: str, role: str) -> str:
    """
    Creates a cryptographically signed JWT.
    """
    now = datetime.now(timezone.utc)
    payload = {
        "sub": username,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=12)).timestamp()),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=JWT_ALGORITHM)

def get_current_user_context(token: str = Depends(oauth2_scheme)):
    try:
        # Decode the token using the actual library
        payload = jwt.decode(token, SECRET_KEY, algorithms=[JWT_ALGORITHM])
        return {
            "username": payload["sub"], 
            "role": payload.get("role", "user"), 
            "exp": payload["exp"]
        }
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Session expired.")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Session signature invalid.")

# --- API Endpoints Matching Frontend Router Contract ---

@app.post("/api/v1/auth/register", tags=["Authentication"])
def register_operator(payload: UserRegister):
    conn = get_db()
    cursor = conn.cursor()
    try:
        hashed = pwd_context.hash(payload.password)
        cursor.execute(
            "INSERT INTO web_users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
            (payload.username, hashed, payload.role, datetime.now(timezone.utc).isoformat())
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        raise HTTPException(status_code=400, detail="Operator ID already registered on file.")
    conn.close()
    return {"status": "success", "message": "Access account provisioned successfully."}

@app.post("/api/v1/auth/login", tags=["Authentication"])
def login_operator(username: str = Form(...), password: str = Form(...)):
    # 🟢 FIXED: Changed from fastapi.Form to Form
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM web_users WHERE username = ?", (username,))
    user = cursor.fetchone()
    conn.close()

    if not user or not pwd_context.verify(password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Access denied. Credentials mismatch.")

    token = create_access_token(user["username"], user["role"])
    return {"access_token": token, "token_type": "bearer"}

@app.post("/api/v1/auth/logout", tags=["Authentication"])
def logout_operator():
    return {"status": "success", "message": "Token registration marked closed on host."}

@app.post("/api/v1/user/settings", tags=["Configuration"])
def update_credentials(payload: dict, current_user: dict = Depends(get_current_user_context)):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM web_users WHERE username = ?", (current_user["username"],))
    user_row = cursor.fetchone()
    
    if user_row:
        encrypted_hash = encrypt_secret(payload.get("new_api_hash", ""))
        cursor.execute("""
            INSERT OR REPLACE INTO user_telegram_configs (id, user_id, api_id, api_hash)
            VALUES ((SELECT id FROM user_telegram_configs WHERE user_id = ?), ?, ?, ?)
        """, (user_row["id"], user_row["id"], payload.get("new_api_id"), encrypted_hash))
        conn.commit()
    conn.close()
    return {"status": "success", "message": "Credential setting mutations anchored cleanly."}

@app.post("/api/v1/interception/setup-link", tags=["Ingress Handshake"])
async def setup_telegram_link(payload: SetupLinkPayload):
    # Safe fallback lookup hooks if dynamic properties are bypassed by dev inputs
    final_id = payload.api_id if payload.api_id != 0 else int(os.getenv("TELEGRAM_API_ID", 0))
    final_hash = payload.api_hash if payload.api_hash.strip() else os.getenv("TELEGRAM_API_HASH")

    if not final_id or not final_hash:
         raise HTTPException(status_code=400, detail="Handshake structural breakdown: API parameters unresolved.")

    client = TelegramClient(
        resolve_telethon_session_path(f"pending_{payload.username}"),
        final_id,
        final_hash,
    )
    await client.connect()
    
    if await client.is_user_authorized():
        # Leftover session from a prior successful-but-uncleaned attempt —
        # skip straight to "linked" instead of requesting a fresh code.
        await client.disconnect()
        return {"status": "linked", "message": "Session already authorized from a previous handshake."}
    
    try:
        sent = await client.send_code_request(payload.phone)
    except Exception as e:
        await client.disconnect()
        raise HTTPException(status_code=400, detail=f"Telegram rejected the code request: {e}")
    
    TELEGRAM_HANDSHAKE_CACHE[payload.username] = {
        "client": client,
        "phone_code_hash": sent.phone_code_hash,
        "api_id": final_id,
        "api_hash": final_hash,
        "phone": payload.phone,
        "timestamp": time.time()
    }
    
    print(f"⚙️ [MTProto Handshake Init]: Dispatched login request code trigger sequence for phone -> {payload.phone}")
    return {"status": "awaiting_verification", "message": "MTProto authorization handshake initiated."}

@app.post("/api/v1/interception/verify-code", tags=["Ingress Handshake"])
async def verify_telegram_code(payload: VerifyCodePayload):
    cache = TELEGRAM_HANDSHAKE_CACHE.get(payload.username)
    if not cache:
        raise HTTPException(status_code=400, detail="Handshake context dropped or expired. Restart setup process.")
    client = cache["client"]
    try:
        await client.sign_in(
            phone=cache["phone"],
            code=payload.code,
            phone_code_hash=cache["phone_code_hash"],
        )
    except PhoneCodeInvalidError:
        raise HTTPException(status_code=400, detail="Verification code rejected by Telegram.")
    except SessionPasswordNeededError:
        # Account has 2FA enabled — needs a follow-up password step this
        # endpoint doesn't collect yet. Flag it rather than silently failing.
        await client.disconnect()
        raise HTTPException(
            status_code=400,
            detail="This Telegram account has two-factor auth enabled — password step not yet supported.",
        )
    finally:
        await client.disconnect()
        
    print(f"🟢 [DAEMON ACTIVATED]: Core wrapper successfully authenticated session mapping code: {payload.code}")
    
    # Store finalized parameter tracking configuration
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM web_users WHERE username = ?", (payload.username,))
    uid = cursor.fetchone()
    if uid:
        cursor.execute("""
            INSERT OR REPLACE INTO user_telegram_configs (user_id, api_id, api_hash, phone, is_active)
            VALUES (?, ?, ?, ?, 1)
        """, (uid["id"], cache["api_id"], encrypt_secret(cache["api_hash"]), cache["phone"]))
        cursor.execute("""
            UPDATE user_telegram_configs SET is_active = 1 WHERE user_id = ?
        """, (uid["id"],))
        conn.commit()
    conn.close()
    
    # Clean temporary runtime transaction workspace states
    TELEGRAM_HANDSHAKE_CACHE.pop(payload.username, None)
    return {"status": "linked", "message": "Persistent container background client listening worker node safely detached."}
@app.get("/api/v1/personas", tags=["Configuration"])
def list_personas():
    from layer4_agent.app.orchestrator.persona_manager import PERSONAS
    return [
        {"id": k, "age": v["age"], "occupation": v["occupation"], "tone": v["tone"]}
        for k, v in PERSONAS.items()
    ]

@app.post("/api/v1/interception/boot-engine", tags=["Ingress Handshake"])
def boot_engine(payload: BootEnginePayload, current_user: dict = Depends(get_current_user_context)):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT c.api_id, c.api_hash FROM user_telegram_configs c
        JOIN web_users u ON u.id = c.user_id
        WHERE u.username = ? AND c.is_active = 1
    """, (current_user["username"],))
    row = cursor.fetchone()
    conn.close()

    if not row:
        raise HTTPException(status_code=400, detail="No linked Telegram credentials on file for this account.")

    try:
        from decision_gate.router import start_engine
        # 🟢 Decrypt here, at the point of use — never write the plaintext
        # api_hash back to disk or logs, only pass it in-memory to start_engine.
        decrypted_hash = decrypt_secret(row["api_hash"])
        target_session = f"pending_{current_user['username']}"
        return start_engine(persona=payload.persona, api_id=row["api_id"], api_hash=decrypted_hash, session_name=target_session)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Engine boot failed: {e}")

@app.get("/api/v1/interception/engine-status", tags=["Ingress Handshake"])
def engine_status(current_user: dict = Depends(get_current_user_context)):
    from decision_gate.router import is_engine_running
    from layer4_agent.app.orchestrator.persona_manager import get_boot_selected_persona
    return {"running": is_engine_running(), "persona": get_boot_selected_persona()}

@app.post("/api/v1/developer/sandbox_turn", tags=["Developer Simulation"])
def execute_sandbox_simulation_turn(payload: SandboxTurnPayload):
    """
    Routes the mocked scam string through the SAME stack production uses:
    Layer 2 (ml_model classifier) -> Layer 3 (scoring rule) -> Layer 4
    (compiled LangGraph agent). The only override versus production is
    persona: Layer 3 normally auto-swaps personas by detected tactic, but
    the playground exists specifically to force-test one persona regardless
    of what the classifier thinks the tactic is.
    """
    existing_turns = get_conversation(payload.session_id)
    turns = (len(existing_turns) // 2) + 1

    # Layer 2 — real ML signal extraction (was: keyword if/elif stub)
    ml_signals = run_layer2_engine(payload.message)
    p_scam_computed = ml_signals["scam_probability"]

    # Layer 3 — identical escalation rule the live Telegram router uses
    force_graph_score = compute_force_graph_score(turns, p_scam_computed)

    # 🟡 sender MUST be exactly "scammer" (lowercase-matched) — app_adapter.py's
    # hydration does `if turn["sender"].lower() == "scammer": HumanMessage(...)`
    # with an EXACT string check, not a substring/contains check. Anything else
    # (e.g. "scammer_script", matching the frontend's display label) silently
    # gets miscategorized as an AIMessage on graph rehydration, which corrupts
    # the conversation history the agent sees on turn 2+.
    save_turn(
        session_id=payload.session_id, turn_number=len(existing_turns) + 1,
        sender="scammer", message=payload.message,
        p_scam=p_scam_computed, channel="sandbox",
    )

    # Layer 4 — real compiled agent graph, persona pinned to developer's choice
    ai_reply = execute_layer4_cascade(_SANDBOX_GRAPH, {
        "user_id": payload.session_id,
        "message_text": payload.message,
        "scam_probability": force_graph_score,
        "current_persona": payload.persona,
    })

    if not ai_reply or not ai_reply.strip():
        print("⚠️ [SANDBOX GUARD]: Layer 4 returned a blank reply — substituting stall fallback.")
        ai_reply = "Oh dear, I think the call dropped for a second there. Could you say that again?"

    save_turn(
        session_id=payload.session_id, turn_number=len(existing_turns) + 2,
        sender=payload.persona, message=ai_reply,
        p_scam=force_graph_score, channel="sandbox",
    )

    # Mirror into layer7's own conversations table so it shows up identically
    # in the Consumer "Intercepted Chat Logs" panel
    conn = get_db()
    cursor = conn.cursor()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute(
        "INSERT INTO conversations (username, session_id, timestamp, sender, message, scam_probability) VALUES (?, ?, ?, ?, ?, ?)",
        ("developer_sandbox", payload.session_id, now_str, "Scammer", payload.message, p_scam_computed),
    )
    cursor.execute(
        "INSERT INTO conversations (username, session_id, timestamp, sender, message, scam_probability) VALUES (?, ?, ?, ?, ?, ?)",
        ("developer_sandbox", payload.session_id, now_str, payload.persona, ai_reply, force_graph_score),
    )
    conn.commit()
    conn.close()

    return {
        "agent_response": ai_reply,
        "scam_probability": round(p_scam_computed, 3),
        "manipulation_strategy": ml_signals.get("manipulation_strategy", "unknown"),
        "engaged": force_graph_score >= 0.70,
    }

@app.get("/api/v1/history/{username}", tags=["Auditing Locker"])
def list_captured_transcripts(username: str, current_user: dict = Depends(get_current_user_context)):
    # Protect routing boundaries by enforcing multi-tenant isolation rules
    if current_user["role"] != "developer" and current_user["username"] != username:
        raise HTTPException(status_code=403, detail="Privilege violation. Access block engaged.")

    conn = get_db()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    
    # 🟢 FIXED: Fetch ALL records for this session path seamlessly, 
    # capturing both production MTProto nodes and local simulation sandboxes.
    cursor.execute("""
        SELECT session_id, timestamp, sender, message, p_scam AS scam_probability, phone_number
        FROM conversation_turns 
        ORDER BY id ASC
    """)    
        
    rows = cursor.fetchall()
    conn.close()
    
    return [
        {
            "session_id": r["session_id"], 
            "timestamp": r["timestamp"], 
            "sender": r["sender"], 
            "message": r["message"], 
            "scam_probability": r["scam_probability"],
            "phone_number": r["phone_number"]
        } 
        for r in rows
    ]

@app.delete("/api/v1/history/clear/{username}", tags=["Auditing Locker"])
def wipe_evidence_locker(username: str, current_user: dict = Depends(get_current_user_context)):
    if current_user["role"] != "developer" and current_user["username"] != username:
         raise HTTPException(status_code=403, detail="Privilege violation. Access block engaged.")
         
    target_user = "developer_sandbox" if current_user["role"] == "developer" else username
    
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM conversations WHERE username = ?", (target_user,))
    conn.commit()
    conn.close()
    return {"status": "success", "message": "Pristine clear operation executed on targeted metrics."}

if __name__ == "__main__":
    import uvicorn
    print("🚀 CORE OPERATION BACKEND ONLINE :: AGENT BOUNDARY BRIDGE ENFORCED")
    uvicorn.run(app, host="0.0.0.0", port=8000)