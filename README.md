# 🕵️‍♂️ Agentic AI Honeypot: Autonomous Conversational Scam Baiting System

An advanced, multi-layered agentic defense framework engineered to intercept, identify, and actively neutralize financial scammers in real-time. Instead of acting as a static text filter, this system treats incoming malicious attacks as evolving narratives. It deploys an autonomous state-machine agent that traps fraudsters in stalling conversation loops, protects high-risk populations, enforces anti-prompt-injection walls, and extracts structured threat intelligence for Security Operations Centers (SOC).

---

# 🏗️ 6-Layer System Architecture

The project is split into decoupled operational layers to ensure clean execution boundaries and high data throughput.

```text
[Layer 1: Ingress (Telegram Polling)]
                │
                ▼
[Layer 2: Scam Signal Engine (ML)]
                │
                ▼
[Layer 3: Decision Gate Router]
                │
                ▼
[Layer 4: Agent Orchestrator]
                │
                ▼
[Layer 5: Scam Intelligence Extractor]
                │
                ▼
[Layer 6: Threat Intelligence Analytics]
```

---

## Layer 1: Ingress Layer (`ingress_layer/`)

The asynchronous gateway connecting Telegram to the internal pipeline.

**Responsibilities**

- Captures incoming Telegram messages
- Maintains polling loops
- Tracks message timestamps
- Records response delay behavior
- Performs translation routing before ML processing

---

## Layer 2: Scam Signal Engine (`ml_model/`)

A dual-model analytical engine responsible for determining whether an incoming message should enter the conversational pipeline.

### Components

- Language Identification Model
- Scam Classification Model

The scam classifier is an ensemble consisting of:

- Logistic Regression
- Random Forest
- Calibrated Linear SVC

The models leverage **22 handcrafted linguistic features** extracted using **spaCy**.

---

## Layer 3: Decision Gate Router (`decision_gate/`)

Acts as the orchestration controller between detection and response.

Responsibilities include:

- Cost-aware routing
- Token budget management
- Operational rule enforcement
- Determining whether conversations should enter the agent pipeline

---

## Layer 4: Agent Orchestrator (`layer4_agent/`)

The conversational core of the system.

Built using:

- LangGraph
- LangChain

Features include:

- Stateful conversation graph
- Persistent memory
- Persona management
- ReAct reasoning loop
- Multi-turn conversation tracking

---

## Layer 5: Scam Intelligence Profile Extractor (`layer5_intelligence/`)

Extracts actionable intelligence from scam conversations.

Information collected includes:

- UPI IDs
- Phone numbers
- Email addresses
- URLs
- Bank details
- Other Indicators of Compromise (IOCs)

Extraction combines:

- spaCy Named Entity Recognition
- Regex matchers
- Custom parsers

---

## Layer 6: Threat Intelligence Correlation Engine (`layer6_threat_intelligence/`)

Correlates extracted indicators across historical data.

Capabilities include:

- Campaign correlation
- Risk profiling
- Database matching
- Repeated scammer detection
- Threat intelligence reporting

---

# 🛠️ Prerequisites

- Linux (tested on Ubuntu / Pop!_OS)
- Python 3.12+
- SQLite3
- Ollama (optional for local inference)
- API keys (optional for cloud models)

---

# 📦 Installation

## Step 1 — Clone the Repository

```bash
git clone https://github.com/your-repo/Agentic-AI-Honeypot.git
cd Agentic-AI-Honeypot

python3 -m venv venv
source venv/bin/activate

pip install -r requirements.txt

python3 -m spacy download en_core_web_sm
```

---

## Step 2 — Configure Environment Variables

Create a `.env` file inside the project root.

```env
# Telegram
TELEGRAM_BOT_TOKEN="your_telegram_bot_api_token_here"

# Optional Cloud APIs
GOOGLE_API_KEY="your_gemini_api_key_here"
OPENAI_API_KEY="your_openai_api_key_here"
MISTRAL_API_KEY="your_mistral_api_key_here"
TAVILY_API_KEY="your_tavily_search_key_here"
```

---

# 🔌 Multi-Model Configuration

The Layer 4 Agent Orchestrator is backend agnostic.

Simply modify:

```
layer4_agent/app/llm/engine_factory.py
```

to switch between supported providers.

---

## 1. Ollama (Default)

```python
from langchain_ollama import ChatOllama

def initialize_base_model():
    return ChatOllama(
        model="llama3:8b",
        temperature=0.3,
        num_predict=512,
        base_url="http://localhost:11434"
    )
```

---

## 2. Google Gemini

```python
from langchain_google_genai import ChatGoogleGenerativeAI
import os

def initialize_base_model():
    return ChatGoogleGenerativeAI(
        model="gemini-2.5-flash",
        temperature=0.0,
        max_output_tokens=512,
        google_api_key=os.getenv("GOOGLE_API_KEY")
    )
```

---

## 3. OpenAI

```python
from langchain_openai import ChatOpenAI
import os

def initialize_base_model():
    return ChatOpenAI(
        model="gpt-4o-mini",
        temperature=0.2,
        max_tokens=512,
        openai_api_key=os.getenv("OPENAI_API_KEY")
    )
```

---

## 4. Mistral

```python
from langchain_mistralai import ChatMistralAI
import os

def initialize_base_model():
    return ChatMistralAI(
        model="mistral-large-latest",
        temperature=0.2,
        max_tokens=512,
        mistral_api_key=os.getenv("MISTRAL_API_KEY")
    )
```

---

# 🤖 Telegram Bot Setup

## Step 1 — Create a Telegram Bot

1. Open Telegram.
2. Search for **@BotFather**.
3. Run:

```
/newbot
```

4. Choose a bot name.
5. Choose a username ending with `_bot`.
6. Copy the generated API token.
7. Place it inside the `.env` file.

---

## Step 2 — Train ML Models

```bash
cd ml_model

python3 train.py --eval --cv 5

python3 train_language_detector.py

cd ..
```

This generates:

- `scam_detector.joblib`
- `language_detector.joblib`

---

## Step 3 — Launch the System

```bash
pkill -9 -u $USER python

find . -type d -name "__pycache__" -exec rm -rf {} +

python3 -m decision_gate.router
```

---

# 🛡️ Production Hardening

## Dynamic Model Imports

Reworked:

```
ingress_layer/utils/language_detector.py
```

Features:

- Absolute path resolution
- Dynamic project root detection
- Safe loading of

```
ml_model/models/*.joblib
```

regardless of launch directory.

---

## Multi-turn State Alignment

Updated:

```
layer4_agent/app_adapter.py
```

Now:

- Retrieves conversation history
- Loads previous SQLite conversation turns
- Maintains conversational continuity
- Eliminates persona reset issues

---

## Compliance Verification Loop

Enhanced:

```
react_agent.py
```

Automatically detects and removes responses such as:

- "Sure, I can transfer..."
- "As an AI..."

These are replaced with persona-consistent stalling responses.

---

## System Path Modularity

Introduced:

- Dynamic `ROOT_DIR`
- Relative imports
- `sys.path` fallback handling

This eliminates `ModuleNotFoundError` issues when launching modules independently.

---

# 📊 Threat Intelligence API

The intelligence extraction layer can run independently.

```bash
cd layer5_intelligence

uvicorn api:app --reload --port 8005
```

Available endpoints can be tested using:

- `/manual_turn`
- `/extract`

Example payloads include:

- `paying@paytm`
- `http://fake-link.net`

These allow local testing of indicator extraction without connecting to Telegram.

---

# 🚀 Commit Changes

```bash
cd ~/Desktop/AI\ Engineering/Agentic-AI-Honeypot/

git add .

git commit -m "Architectural milestone: Fixed multi-turn state alignment, synchronized CSV lexicons, hardened path resolution for language detection, and updated installation guide"
```

---

# 📌 Project Summary

**Agentic AI Honeypot** combines traditional machine learning with autonomous LLM agents to create an adaptive conversational defense system against online financial fraud.

Its layered architecture enables:

- Scam detection
- Intelligent routing
- Autonomous scam baiting
- Multi-turn memory
- Threat intelligence extraction
- Campaign correlation

while remaining backend-agnostic and supporting both fully local and cloud-hosted language models.