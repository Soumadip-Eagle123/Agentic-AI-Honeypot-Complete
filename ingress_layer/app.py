"""
ingress_layer/app.py
--------------------
Layer 1: Hardened Telegram Ingress Layer
Handles script-agnostic normalization (Banglish/Hinglish -> English) 
and localized outbound re-translation for persona authenticity.
"""
import os
import sys
import time
import logging
import asyncio
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from telegram.constants import ChatAction
from dotenv import load_dotenv

# Import your new translation utility
from ingress_layer.utils.translator import translate_to_english, local_english_to_indic
from ingress_layer.utils.language_detector import detect_language

logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(CURRENT_DIR, ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from ml_model.pipeline import run_layer2_engine

_LAYER3_CALLBACK_ROUTER = None
SESSION_TELEMETRY = {}

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    SESSION_TELEMETRY[user_id] = {
        "turns": 0, "time_gaps": [], 
        "last_message_time": time.time(), 
        "detected_script": "eng_Latn"
    }
    await update.message.reply_text("Hello? Who is this?")

async def send_typing_heartbeat(bot, chat_id, stop_event):
    """Keeps the Telegram gateway open by sending a typing flag every 4 seconds."""
    try:
        while not stop_event.is_set():
            await bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
            await asyncio.sleep(4)
    except Exception: pass

async def handle_incoming_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global _LAYER3_CALLBACK_ROUTER
    message = update.message
    if not message or not message.text: return
    
    user_id = message.from_user.id
    raw_text = message.text
    provided_time = time.time()

    if user_id not in SESSION_TELEMETRY:
        SESSION_TELEMETRY[user_id] = {"turns": 0, "time_gaps": [], "last_message_time": provided_time, "detected_script": "eng_Latn"}

    session = SESSION_TELEMETRY[user_id]
    session["turns"] += 1
    
    # 1. PERIMETER TRANSLATION: Detect and Normalize to English
    language_info = detect_language(raw_text)

    session["detected_script"] = language_info["script_tag"]

    normalized_english_text = translate_to_english(
       raw_text,
       src_lang=language_info["script_tag"]
    )

    print(f"🌍 [LANG DETECTOR] {language_info}")
    
    print(f"\n📥 [L1 FIREWALL] Raw: '{raw_text}' -> Normalized: '{normalized_english_text}'")

    # 2. ANALYSIS
    ml_signals = run_layer2_engine(normalized_english_text)
    time_gap = provided_time - session["last_message_time"]
    session["last_message_time"] = provided_time

    raw_telemetry_packet = {
        "user_id": str(user_id),
        "text": normalized_english_text,
        "turns": session["turns"],
        "time_gaps": session["time_gaps"],
        "last_delta_t": round(time_gap, 2),
        "ml_signals": ml_signals
    }

    if _LAYER3_CALLBACK_ROUTER:
        stop_heartbeat = asyncio.Event()
        heartbeat_task = asyncio.create_task(send_typing_heartbeat(context.bot, message.chat_id, stop_heartbeat))
        
        try:
            # 3. ORCHESTRATION & RE-LOCALIZATION
            english_reply = await _LAYER3_CALLBACK_ROUTER(raw_telemetry_packet)
            if not english_reply or "[Ingress Log]" in str(english_reply) or str(english_reply).strip() == "":
                print(f"🤫 [L1 FIREWALL] Low scam probability detected. Passive observation active; suppression armed.")
                return
            print("=" * 70)
            print(f"🌍 SCRIPT TAG : {session['detected_script']}")
            print(f"🤖 LAYER4 ENGLISH : {english_reply}")
            final_reply = local_english_to_indic(str(english_reply), session["detected_script"])
            print(f"🈯 FINAL LOCALIZED : {final_reply}")
            print("=" * 70)
        finally:
            stop_heartbeat.set()
            await heartbeat_task

        print(f"👑 [L1 FIREWALL] Outbound: {final_reply}")
        await message.reply_text(final_reply, parse_mode=None)
    else:
        await message.reply_text("Understood.")

def start_telegram_ingress_node(token: str, layer3_router_func):
    global _LAYER3_CALLBACK_ROUTER
    _LAYER3_CALLBACK_ROUTER = layer3_router_func
    
    application = Application.builder().token(token).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_incoming_message))
    
    print("🚀 [POLLING MODE] Outbound long-polling connection loop started...")
    application.run_polling()
