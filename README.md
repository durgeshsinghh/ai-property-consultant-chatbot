# Northstar One — AI Sales Agent

An advanced, production-grade conversational AI Sales Agent built with **Python + FastAPI** for **Northstar Homes**' luxury project, **Northstar One**, in Sector 79, Gurugram. 

The agent is designed to interact natively in **English, Hindi, and Hinglish**, understand customer preferences (budgets, layouts), qualify leads, handle price objections, prevent hallucination of unverified details, and orchestrate simulated site visit bookings using a double-pass agent execution loop.

---

## Architecture Diagram

The system employs a double-pass interception loop to safely orchestrate actions (like site visit bookings) while keeping the LLM as the natural interface:

```
[ User Client ] (HTML/JS)
      │
      ▼  (POST /chat)
[ FastAPI Router ] (app/main.py)
      │
      ├───► [ Agent Coordinator ] (app/agent.py)
      │            │
      │            ▼  (Pass 1: User Msg + History)
      │       [ OpenRouter LLM Service ] (app/services/llm_service.py)
      │            │
      │            ▼ (Returns response & booking_request JSON)
      │       [ Agent Interceptor ] 
      │            │
      │            ├───► (Has Booking Request?) ──► [ Booking Backend ] (app/booking.py)
      │            │                                       │
      │            │                                       ▼
      │            ├───► (Appends System Update) ◄─────────┘
      │            │
      │            ▼  (Pass 2: System Booking Update)
      │       [ OpenRouter LLM Service ]
      │            │
      │            ▼ (Returns final parsed response)
      │       [ Update In-Memory Analytics ] (app/analytics.py)
      │
      ▼  (Returns Response + Extracted Analytics JSON)
[ User Client ] (Updates Chat Panel & Live Analytics Sidepane)
```

---

## Features

1. **Multilingual Adaptation**: Automatically detects and matches conversational tones across English, Hindi, and Hinglish.
2. **Dynamic Lead Qualification**: Quietly identifies customer parameters (Name, Budget, Config Preference, Purchase Timeline, Purpose) step-by-step without interrogating the user.
3. **Objection & Opt-Out Handling**: Integrates pre-designed rules for objections (e.g. price objections) and respects opt-out commands by marking interest levels `COLD` and halting communications.
4. **Anti-Hallucination Guardrails**: Guarantees the agent never invents discounts, amenities, floor plans, possession dates, or slot inventories.
5. **Real-time Live Analytics Console**: Split-screen design displaying real-time analytical parameters and raw JSON payloads.
6. **Automatic Mock Fallback**: Includes a rule-based mock completion parser so the entire system and automated tests run out-of-the-box locally even if no OpenRouter API key is configured.

---

## Prompt Engineering Approach

The prompt (`prompts/system_prompt.txt`) is tailored for both **Text Chat** and **Voice Interactions**:
- **Structured JSON Output Constraint**: The system prompt forces the LLM to output a structured JSON containing a natural `response`, a structured `booking_request`, and a running state of `analytics`. This ensures zero formatting inconsistencies.
- **Conciseness & Micro-Dialogue**: Instructs the agent to provide brief, single-sentence or double-sentence answers with at most one or two questions. This maps perfectly to voice interfaces (minimizing latency and speech fatigue) while remaining engaging in chat.
- **Explicit Instruction Following**: Details exactly how to translate terms (Hindi/Hinglish) and how to respond to system-level updates during double-pass booking phases.

---

## Project Structure

```
northstar-ai-agent/
├── app/
│   ├── main.py           # FastAPI server routing & static asset server mapping
│   ├── models.py         # Pydantic schemas (ChatRequest, BookingRequest, etc.)
│   ├── agent.py          # Session manager & double-pass execution logic
│   ├── prompts.py        # System prompt file loader
│   ├── booking.py        # Simulated site-visit booking backend logic
│   ├── analytics.py      # Conversation analytics schema definitions
│   └── services/
│       └── llm_service.py # OpenRouter API HTTP Client & Local mock agent
│
├── prompts/
│   └── system_prompt.txt # Master system prompt for text/voice context
│
├── frontend/
│   ├── index.html        # Split-Pane Chat interface HTML
│   ├── style.css         # Glassmorphism dark-theme CSS stylesheet
│   └── script.js         # Frontend session storage and chat handler script
│
├── tests/
│   ├── test_agent.py     # Unit tests for session tracking
│   ├── test_booking.py   # Unit tests for simulated bookings
│   └── test_scenarios.py # Integration test suite for all 15 scenarios
│
├── .env.example          # Environment variable template
├── .gitignore            # Git exclusion rules
├── requirements.txt      # Project dependencies list
└── README.md             # This guide
```

---

## Environment Setup & Installation

### 1. Requirements
Ensure you have **Python 3.8+** installed.

### 2. Clone and Setup Environment
Navigate to the directory and copy the environment file:
```bash
cp .env.example .env
```
*Note: Your `.env` contains sensitive variables and should never be committed to source control (it is excluded via `.gitignore`).*

Open `.env` and enter your OpenRouter key:
```ini
OPENROUTER_API_KEY=your_actual_openrouter_api_key
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
MODEL_NAME=nvidia/llama-3.1-nemotron-70b-instruct
PORT=8000
```
*Note: If no API key is specified, the server will run in a deterministic Mock mode, allowing you to test and verify the entire system offline.*

### 3. Install Dependencies
Create a virtual environment and install requirements:
```bash
# Create virtual environment
python -m venv .venv

# Activate virtual environment
# On Windows:
.venv\Scripts\activate
# On Linux/macOS:
source .venv/bin/activate

# Install packages
pip install -r requirements.txt
```

---

## Running the Application

### 1. Launch FastAPI Server
Run the application using `uvicorn`:
```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### 2. Open the Interface
Open your web browser and navigate to:
```
http://127.0.0.1:8000/
```
The FastAPI server will serve the responsive frontend chat client directly from the root path. You can chat with the agent and watch the Live Analytics Console update on the right!

---

## Running the Tests

A comprehensive suite of **18 test assertions** is located in the `tests/` directory, validating session memory, simulated booking slots, and all **15 conversational scenarios** (English, Hindi, Hinglish, price objections, callbacks, opt-outs, unspecified parameters, human escalations, and successful/failed bookings).

Run the tests inside your virtual environment using `pytest`:
```bash
pytest -v
```

---

## Simulation Mechanics & Site Visits

### 1. Booking Simulation (`POST /book-site-visit`)
The backend booking simulator (`app/booking.py`) uses a simple rule to test failure recovery paths:
- Requests for any time slot containing **`9 AM`** (e.g. `9 AM`, `9:00 AM`) return a **Failure**: `{"success": false, "error": "Selected slot is unavailable..."}`.
- Requests for any other slot return a **Success** along with a generated booking reference ID starting with `NS-`.

### 2. Agent Interception (Double-Pass)
When the user says *"I want to visit the site on Sunday at 9 AM"*:
1. **Pass 1**: The LLM output flags a `booking_request`.
2. **Interception**: The backend intercepts this request and submits it to `/book-site-visit`.
3. **Execution**: The booking returns a failure because of the 9 AM rule.
4. **Pass 2**: The backend feeds this failure update to the LLM.
5. **Generation**: The LLM responds to the user: *"I apologize, but the 9 AM slot is fully booked. Would you like to select another time, or shall I have our manager call you?"*, updating `site_visit_status` to `FAILED` and preventing the hallucination of a fake booking ID.

---

## Design Decision: Backend-Managed State vs. LLM State

A core architectural principle of this project is that the **business state is strictly managed and validated by the backend**, rather than trusting the LLM to independently transition states or invent success criteria.

### Why this design is critical for production AI agents:
1. **Preventing Action Hallucinations**: An LLM alone might confidently claim *"Your booking is confirmed! Booking ID: NS-12345"* even if the backend booking API failed or the requested slot was fully booked. By separating intent recognition from action execution, the backend remains the sole source of truth.
2. **Deterministic State Transitions**: Booking site-visits follows a strict sequence: `NOT_STARTED` -> `COLLECTING` -> `READY_TO_BOOK` -> `BOOKED`/`FAILED`. Backend state machines enforce this sequence, ensuring no booking is attempted without all required inputs, and preventing invalid state jumps.
3. **Analytics & Compliance Integrity**: Critical session flags like `opted_out` (opt-out list) and `human_escalation` must be strictly write-once or sticky. Relying on an LLM to output these flags dynamically is risky, as it might forget them or change them due to prompt injection or context drift. The backend manages and locks these fields securely.
4. **Enabling Contextual Micro-Dialogue**: The backend injects the current session state as structured context before calling the LLM. This enables the LLM to correctly resolve highly contextual and brief inputs (such as a bare number `"24"` as a date, or a simple `"yes"` confirming a callback question).

---

## Key Assumptions & Limitations
- **In-Memory Storage**: Sessions are kept in RAM (`SESSION_STORE` dictionary). Restarting the FastAPI server clears session histories. In production, this can be swapped with a Redis session manager.
- **Mock Fallback**: While OpenRouter provides access to the NVIDIA model, rate limits or network latency may occur. The local mock completion mode behaves like a deterministic state machine to ensure perfect testability.

## AI Tools Used
- Gemini: Assisted in code structuring, UI styling, and drafting test scenarios.

