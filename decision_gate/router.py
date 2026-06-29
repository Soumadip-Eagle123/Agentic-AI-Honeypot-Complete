"""
decision_gate/router.py
-----------------------
Layer 3 Overarching Controller. Unified to manage local LLaMA-3 pipelines.
"""
import os
import sys
import json
from dotenv import load_dotenv

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(CURRENT_DIR, ".."))

for folder in ["ml_model", "layer4_agent", "layer5_intelligence", "layer6_threat_intelligence"]:
    dir_path = os.path.join(ROOT_DIR, folder)
    if dir_path not in sys.path:
        sys.path.insert(0, dir_path)
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

sys.modules['app'] = __import__('layer4_agent.app', fromlist=['*'])

load_dotenv(dotenv_path=os.path.join(ROOT_DIR, ".env"))
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
if not BOT_TOKEN:
    raise ValueError("Critical Error: TELEGRAM_BOT_TOKEN missing from root .env!")
# ──────────────────────────────────────────────────────────────────────────────

# ── Framework Imports ────────────────────────────────────────────────────────
from ingress_layer.app import start_telegram_ingress_node
from layer4_agent.app.orchestrator.fsm import compile_orchestrator_graph
from layer4_agent.app.memory.short_term import ShortTermMemory
from layer4_agent.app_adapter import execute_layer4_cascade
from layer4_agent.app.llm.prompts import HONEYPOT_SYSTEM_PROMPT
from layer4_agent.app.orchestrator.persona_manager import (
    prompt_terminal_persona_selection, 
    get_boot_selected_persona
)
from layer5_intelligence.extractor import run_extraction
from layer6_threat_intelligence.analyzer import run_layer6

HONEYPOT_STATE_MACHINE = compile_orchestrator_graph()

async def evaluate_layer3_rules(raw_packet: dict) -> str:
    global HONEYPOT_STATE_MACHINE
    
    user_id = raw_packet["user_id"]
    text_content = raw_packet["text"]
    turns = raw_packet["turns"]
    p_scam_computed = raw_packet["ml_signals"]["scam_probability"]
    tactic = raw_packet["ml_signals"]["manipulation_strategy"]

    print(f"🔍 [LAYER 3 DEBUG] text='{text_content[:50]}' | p_scam={p_scam_computed} | turns={turns} | tactic={tactic}")
    
    memory_manager = ShortTermMemory(session_id=user_id, channel="telegram")
    memory_manager.add_turn(sender="scammer", message=text_content, p_scam=p_scam_computed)

    if turns <= 1 and p_scam_computed < 0.70:
        force_graph_score = 0.15
    elif p_scam_computed >= 0.35:
        force_graph_score = 0.95
    else:
        force_graph_score = p_scam_computed

    boot_persona = get_boot_selected_persona()
    tactic_lower = tactic.lower()
    
    if p_scam_computed >= 0.75:
        # Dynamic switching logic
        if any(x in tactic_lower for x in ["tech", "support"]): selected_persona = "Raj"
        elif any(x in tactic_lower for x in ["crypto", "romance", "freelance"]): selected_persona = "Chloe"
        elif any(x in tactic_lower for x in ["investment", "ponzi", "yield"]): selected_persona = "Arthur"
        elif any(x in tactic_lower for x in ["job", "recruiter"]): selected_persona = "Sam"
        elif any(x in tactic_lower for x in ["package", "delivery"]): selected_persona = "Linda"
        elif any(x in tactic_lower for x in ["refund", "amazon", "paypal"]): selected_persona = "Kevin"
        elif any(x in tactic_lower for x in ["lottery", "prize", "winner"]): selected_persona = "Betty"
        elif any(x in tactic_lower for x in ["tax", "irs", "government"]): selected_persona = "David"
        elif any(x in tactic_lower for x in ["charity", "donation"]): selected_persona = "Susan"
        elif any(x in tactic_lower for x in ["extortion", "blackmail"]): selected_persona = "Mark"
        elif any(x in tactic_lower for x in ["family", "emergency"]): selected_persona = "George"
        elif any(x in tactic_lower for x in ["loan", "debt"]): selected_persona = "Jessica"
        elif any(x in tactic_lower for x in ["visa", "immigration"]): selected_persona = "Ali"
        else: selected_persona = boot_persona
    else:
        selected_persona = boot_persona

    # 🟢 FIXED: Removed duplicate 'current_persona' key conflict
    layer4_input_context = {
        "user_id": user_id,
        "message_text": text_content,
        "scam_probability": force_graph_score,
        "system_prompt_template": HONEYPOT_SYSTEM_PROMPT,
        "current_persona": selected_persona,
        "turn_count": turns,
        "strategy_tactic": tactic
    }

    print(f"🔄 [LAYER 3] Dynamic persona set to: '{selected_persona}'. Handing payload to Layer 4 machine...")
    final_persona_reply = execute_layer4_cascade(HONEYPOT_STATE_MACHINE, layer4_input_context)

    memory_manager.add_turn(sender=selected_persona, message=final_persona_reply, p_scam=force_graph_score)

    if force_graph_score >= 0.70 and turns >= 3:
        print(f"\n🕵️‍♂️ [LAYER 5] Extracting Cybersecurity Intelligence Profile...")
        run_extraction(session_id=user_id, final_p_scam=p_scam_computed)
        print(f"🛡️ [LAYER 6] Correlating Threat Campaign Profiles...")
        l6_threat_profile = run_layer6(session_id=user_id)
        print("👑 [SUCCESS] Threat Profile Completed:")
        print(json.dumps(l6_threat_profile, indent=2))
        print("="*80)

    return final_persona_reply

def run_honeypot_system():
    # 🟢 FIXED: Trigger persona selection explicitly before printing system status
    prompt_terminal_persona_selection()
    print("\n🧠 [SYSTEM STATUS] All 6 Layers Unified on Local Engine Machine Framework.")
    print("🚀 Connecting Ingress Handlers to Telegram long-polling gateways...")
    start_telegram_ingress_node(BOT_TOKEN, evaluate_layer3_rules)

if __name__ == "__main__":
    run_honeypot_system()