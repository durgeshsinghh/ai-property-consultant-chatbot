import json
import logging
import re
from typing import Dict, Any, Optional, Tuple

from app.booking import book_site_visit_internal
from app.prompts import load_system_prompt
from app.services.llm_service import get_chat_completion, _detect_language

logger = logging.getLogger("agent")

# ---------------------------------------------------------------------------
# Session Store — ALL business state owned by the backend
# ---------------------------------------------------------------------------
SESSION_STORE: Dict[str, Dict[str, Any]] = {}

# Intent constants
INTENT_OPT_OUT                   = "OPT_OUT"
INTENT_HUMAN_ESCALATION          = "HUMAN_ESCALATION"
INTENT_SITE_VISIT_YES            = "SITE_VISIT_CONFIRMATION_YES"
INTENT_SITE_VISIT_NO             = "SITE_VISIT_CONFIRMATION_NO"
INTENT_DATE_ANSWER               = "DATE_ANSWER"
INTENT_TIME_ANSWER               = "TIME_ANSWER"
INTENT_DATE_AND_TIME_ANSWER      = "DATE_AND_TIME_ANSWER"
INTENT_BOOKING_INTENT            = "BOOKING_INTENT"
INTENT_BOOKING_RETRY_DATE        = "BOOKING_RETRY_DATE"
INTENT_CALLBACK_YES              = "CALLBACK_YES"
INTENT_CALLBACK_NO               = "CALLBACK_NO"
INTENT_CONFIG_ANSWER             = "CONFIG_ANSWER"
INTENT_PURPOSE_ANSWER            = "PURPOSE_ANSWER"
INTENT_TIMELINE_ANSWER           = "TIMELINE_ANSWER"
INTENT_PRICE_QUERY               = "PRICE_QUERY"
INTENT_PRICE_OBJECTION           = "PRICE_OBJECTION"
INTENT_CONTACT_REQUEST           = "CONTACT_REQUEST"
INTENT_UNKNOWN_QUESTION          = "UNKNOWN_QUESTION"
INTENT_GREETING                  = "GREETING"
INTENT_THANKS                    = "THANKS"
INTENT_BUSY_CALLBACK             = "BUSY_CALLBACK"
INTENT_GENERAL                   = "GENERAL"


def _new_session(session_id: str) -> Dict[str, Any]:
    system_prompt = load_system_prompt()
    return {
        "history": [{"role": "system", "content": system_prompt}],
        "customer": {
            "name": None,
            "configuration": None,   # "2 BHK" | "3 BHK"
            "budget": None,
            "purpose": None,
            "purchase_timeline": None,
        },
        "site_visit": {
            "interested": "UNKNOWN",   # UNKNOWN | YES | NO
            "status": "NOT_STARTED",   # NOT_STARTED|COLLECTING|READY_TO_BOOK|BOOKING|BOOKED|FAILED|ESCALATED|CANCELLED
            "preferred_date": None,
            "preferred_time": None,
            "booking_id": None,
            "booking_attempts": 0,
        },
        "follow_up": {
            "required": False,
            "preferred_time": None,
        },
        "escalation": {
            "requested": False,
            "accepted": False,
        },
        "opted_out": False,
        "interest_level": "UNKNOWN",
        "primary_objections": [],
        "conversation_language": "English",
        "last_question": None,       # verbatim last question agent asked
        "last_intent": None,         # intent of last agent turn
        "is_new_session": True,
    }


def get_or_create_session(session_id: str) -> Dict[str, Any]:
    if session_id not in SESSION_STORE:
        SESSION_STORE[session_id] = _new_session(session_id)
        logger.info(f"[{session_id}] New session created")
    return SESSION_STORE[session_id]


def clear_session(session_id: str):
    if session_id in SESSION_STORE:
        del SESSION_STORE[session_id]
        logger.info(f"[{session_id}] Session cleared")


# ---------------------------------------------------------------------------
# Entity extractors — used in pre-processing
# ---------------------------------------------------------------------------

def _extract_date(text: str) -> Optional[str]:
    t = text.lower().strip()
    month_map = {
        "january": "January", "february": "February", "march": "March",
        "april": "April", "may": "May", "june": "June", "july": "July",
        "august": "August", "september": "September", "october": "October",
        "november": "November", "december": "December",
        "jan": "January", "feb": "February", "mar": "March", "apr": "April",
        "jun": "June", "jul": "July", "aug": "August", "sep": "September",
        "oct": "October", "nov": "November", "dec": "December",
    }
    for key, name in month_map.items():
        if key in t:
            m = re.search(r'\b(\d{1,2})\s*' + key, t)
            if m:
                return f"{m.group(1)} {name}"
            m = re.search(key + r'\s*(\d{1,2})\b', t)
            if m:
                return f"{m.group(1)} {name}"

    # Bare number only (e.g. "24") — default month August for demo
    m = re.match(r'^\s*(\d{1,2})\s*$', t)
    if m:
        day = int(m.group(1))
        if 1 <= day <= 31:
            return f"{day} August"

    if "tomorrow" in t:
        return "Tomorrow"
    if "sunday" in t:
        return "Sunday"
    if "saturday" in t:
        return "Saturday"
    if "today" in t or "aaj" in t:
        return "Today"
    return None


def _extract_time(text: str) -> Optional[str]:
    t = text.lower().strip()
    m = re.search(r'\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b', t)
    if m:
        hour = int(m.group(1))
        period = m.group(3).upper()
        return f"{hour} {period}"
    # bare number with baje / o'clock context
    m2 = re.match(r'^\s*(\d{1,2})\s*(pm|am|baje)?\s*$', t)
    if m2 and m2.group(2):
        hour = int(m2.group(1))
        period = "PM" if m2.group(2) in ("pm", "baje") else "AM"
        return f"{hour} {period}"
    if "morning" in t or "subah" in t:
        return "10 AM"
    if "evening" in t or "shaam" in t:
        return "5 PM"
    if "afternoon" in t or "dopahar" in t:
        return "2 PM"
    return None


def _extract_config(text: str) -> Optional[str]:
    t = text.lower()
    if "2 bhk" in t or "2bhk" in t or "two bhk" in t:
        return "2 BHK"
    if "3 bhk" in t or "3bhk" in t or "three bhk" in t:
        return "3 BHK"
    m = re.match(r'^\s*([23])\s*$', t)
    if m:
        return f"{m.group(1)} BHK"
    return None


def _extract_name(text: str) -> Optional[str]:
    """Very simple name extraction — match 'my name is X' patterns."""
    patterns = [
        r'\bmy name is\s+([A-Z][a-z]+)',
        r'\bI am\s+([A-Z][a-z]+)',
        r'\bmain\s+([A-Z][a-z]+)\s+hoon\b',
        r'\bmera naam\s+([A-Z][a-z]+)\b',
        r'\bnaam\s+([A-Z][a-z]+)\b',
    ]
    for p in patterns:
        m = re.search(p, text, re.IGNORECASE)
        if m:
            candidate = m.group(1).capitalize()
            # Exclude common false positives
            if candidate.lower() not in ("interested", "looking", "a", "the"):
                return candidate
    return None


# ---------------------------------------------------------------------------
# Pre-processing: Intent Extraction + State Update
# RUNS BEFORE THE LLM. Returns (intent, extracted_entities)
# ---------------------------------------------------------------------------

AFFIRMATIVES = {
    "yes", "yep", "yup", "yeah", "yess", "yesss", "yes please", "sure",
    "okay", "ok", "please", "please do", "done", "bilkul", "theek hai",
    "alright", "of course", "definitely", "haan", "ha", "haa", "haanji",
    "ji haan", "ji", "absolutely", "correct", "right", "go ahead",
}
NEGATIVES = {
    "no", "nope", "not now", "nah", "nahi", "nahin", "na", "no thanks",
    "not interested", "cancel", "skip", "don't", "dont", "no need",
}


def _is_affirmative(msg: str) -> bool:
    m = msg.lower().strip()
    return m in AFFIRMATIVES or (m.startswith("yes") and len(m) <= 8)


def _is_negative(msg: str) -> bool:
    m = msg.lower().strip()
    return m in NEGATIVES


def _extract_intent_and_update_state(user_message: str, session: Dict[str, Any]) -> str:
    """
    CRITICAL: This runs BEFORE the LLM is called.
    Extracts the user's intent, updates session state, and returns the intent string.
    The LLM then receives ALREADY-UPDATED state.
    """
    msg = user_message.lower().strip()
    sv   = session["site_visit"]
    cust = session["customer"]
    esc  = session["escalation"]
    fu   = session["follow_up"]
    last_q = (session.get("last_question") or "").lower()

    aff = _is_affirmative(user_message)
    neg = _is_negative(user_message)

    # Detect language immediately and persist
    lang = _detect_language(user_message)
    if lang != "English" or not session.get("conversation_language"):
        session["conversation_language"] = lang

    # ---- PRIORITY 1: Opt-out ------------------------------------------------
    opt_out_triggers = [
        "don't contact", "dont contact", "stop contacting", "remove my number",
        "stop calling", "don't call", "mat karo", "band karo", "stop messaging",
        "please stop", "not interested anymore",
    ]
    if any(w in msg for w in opt_out_triggers):
        session["opted_out"] = True
        session["interest_level"] = "COLD"
        return INTENT_OPT_OUT

    # ---- PRIORITY 2: Human escalation ----------------------------------------
    escalation_triggers = [
        "human", "manager", "representative", "real person",
        "speak to someone", "talk to someone", "call back", "call me",
        "insaan", "baat karni hai", "kisi se baat",
    ]
    if any(w in msg for w in escalation_triggers):
        esc["requested"] = True
        fu["required"] = True
        session["interest_level"] = "HOT"
        return INTENT_HUMAN_ESCALATION

    # ---- PRIORITY 3: Contextual YES/NO resolution against last_agent_question ---
    if (aff or neg) and last_q:

        # YES/NO to "would you like a site visit?"
        site_visit_q = any(w in last_q for w in ["site visit", "visit schedule", "schedule a visit", "book a visit", "visit karna"])
        if site_visit_q:
            if aff:
                sv["interested"] = "YES"
                if sv["status"] in ("NOT_STARTED",):
                    sv["status"] = "COLLECTING"
                session["interest_level"] = "HOT"
                return INTENT_SITE_VISIT_YES
            elif neg:
                sv["interested"] = "NO"
                sv["status"] = "CANCELLED"
                return INTENT_SITE_VISIT_NO

        # YES/NO to "would you like a callback / connect to sales team?"
        callback_q = any(w in last_q for w in ["callback", "call back", "sales team", "contact you", "reach out", "connect you"])
        if callback_q:
            if aff:
                esc["requested"] = True
                esc["accepted"] = True
                fu["required"] = True
                session["interest_level"] = "HOT"
                return INTENT_CALLBACK_YES
            elif neg:
                return INTENT_CALLBACK_NO

        # YES/NO to "try another date/time?" (after booking failure)
        retry_q = any(w in last_q for w in ["another date", "another time", "try again", "different date", "different time", "other date"])
        if retry_q:
            if aff:
                sv["status"] = "COLLECTING"
                # Clear old date so we prompt for new one
                sv["preferred_date"] = None
                session["interest_level"] = "HOT"
                return INTENT_SITE_VISIT_YES  # continue booking flow
            elif neg:
                sv["status"] = "CANCELLED"
                sv["interested"] = "NO"
                return INTENT_SITE_VISIT_NO

        # "no" in response to "what date?" → user is cancelling visit
        date_q = any(w in last_q for w in ["what date", "which date", "date convenient", "kaunsi date", "konsi date"])
        if date_q and neg:
            sv["interested"] = "NO"
            sv["status"] = "CANCELLED"
            return INTENT_SITE_VISIT_NO

    # ---- PRIORITY 4: Busy / callback later -----------------------------------
    busy_triggers = ["busy", "meeting", "bad mein", "baad mein", "abhi nahi", "call me later", "call back later", "not now", "later"]
    if any(w in msg for w in busy_triggers) and not aff:
        follow_time = "Tomorrow" if "tomorrow" in msg else ("Evening" if "evening" in msg else "Later")
        fu["required"] = True
        fu["preferred_time"] = follow_time
        return INTENT_BUSY_CALLBACK

    # ---- Entity extraction (date, time, config, name, purpose, timeline) ------
    extracted_date   = _extract_date(user_message)
    extracted_time   = _extract_time(user_message)
    extracted_config = _extract_config(user_message)
    extracted_name   = _extract_name(user_message)

    # Persist extracted customer entities immediately
    if extracted_name and not cust["name"]:
        cust["name"] = extracted_name

    if extracted_config:
        if cust["configuration"] != extracted_config:
            cust["configuration"] = extracted_config
            cust["budget"] = "₹1.35 crore onwards" if "2" in extracted_config else "₹1.75 crore onwards"

    # Purpose detection
    if any(w in msg for w in ["own use", "self use", "personal use", "apne liye", "ghar lena", "khud ke liye"]):
        cust["purpose"] = "own use"
        return INTENT_PURPOSE_ANSWER
    if any(w in msg for w in ["investment", "niveshan", "rent", "resale"]):
        cust["purpose"] = "investment"
        return INTENT_PURPOSE_ANSWER

    # Timeline detection
    timeline_triggers = ["immediate", "6 months", "3 months", "next year", "this year", "asap",
                         "jaldi", "turant", "6 mahine", "3 mahine"]
    if any(w in msg for w in timeline_triggers):
        if not cust["purchase_timeline"]:
            cust["purchase_timeline"] = user_message.strip()
        return INTENT_TIMELINE_ANSWER

    # ---- PRIORITY 5: Answer to agent's date question --------------------------
    date_being_asked = last_q and any(w in last_q for w in [
        "what date", "which date", "date convenient", "date would", "kaunsi date",
        "konsi date", "date prefer", "kab aana", "kab visit"
    ])
    if date_being_asked and extracted_date:
        sv["preferred_date"] = extracted_date
        if sv["status"] in ("NOT_STARTED", "COLLECTING", "FAILED"):
            sv["status"] = "COLLECTING"
        # If time is already known, we're ready to book
        if sv["preferred_time"] and sv["preferred_date"]:
            sv["status"] = "READY_TO_BOOK"
        return INTENT_DATE_ANSWER

    # ---- PRIORITY 6: Answer to agent's time question --------------------------
    time_being_asked = last_q and any(w in last_q for w in [
        "what time", "which time", "time convenient", "time would", "kaunsa time",
        "konsa time", "time prefer", "kitne baje", "baje"
    ])
    if time_being_asked and extracted_time:
        sv["preferred_time"] = extracted_time
        if sv["preferred_date"]:
            sv["status"] = "READY_TO_BOOK"
        else:
            sv["status"] = "COLLECTING"
        return INTENT_TIME_ANSWER

    # ---- PRIORITY 7: Booking intent keywords ----------------------------------
    booking_triggers = [
        "book", "visit", "site visit", "site dekhna", "dekhna hai", "dekhna chahta",
        "dekhni hai", "visit karna", "karna hai", "schedule", "appointment",
        "deno", "demo", "jao", "chalo dekhte", "dekhne chalna",
    ]
    has_booking_intent = any(w in msg for w in booking_triggers)

    if has_booking_intent:
        # If coming from FAILED/BOOKED, reset temp booking data
        if sv["status"] in ("FAILED", "BOOKED", "CANCELLED"):
            sv["status"] = "COLLECTING"
            sv["preferred_date"] = None
            sv["preferred_time"] = None
            sv["booking_id"] = None
            sv["booking_attempts"] = 0

        if sv["interested"] != "NO":
            sv["interested"] = "YES"
        if sv["status"] == "NOT_STARTED":
            sv["status"] = "COLLECTING"

        # Persist any date/time extracted from this message
        if extracted_date:
            sv["preferred_date"] = extracted_date
        if extracted_time:
            sv["preferred_time"] = extracted_time
        if extracted_date and extracted_time:
            sv["status"] = "READY_TO_BOOK"
            return INTENT_DATE_AND_TIME_ANSWER

        session["interest_level"] = "HOT"
        return INTENT_BOOKING_INTENT

    # ---- PRIORITY 8: Date/time provided in COLLECTING or FAILED state ---------
    if sv["status"] in ("COLLECTING", "FAILED"):
        if extracted_date and extracted_time:
            sv["preferred_date"] = extracted_date
            sv["preferred_time"] = extracted_time
            sv["status"] = "READY_TO_BOOK"
            return INTENT_DATE_AND_TIME_ANSWER
        if extracted_date:
            sv["preferred_date"] = extracted_date
            if sv["preferred_time"]:
                sv["status"] = "READY_TO_BOOK"
            return INTENT_DATE_ANSWER
        if extracted_time:
            sv["preferred_time"] = extracted_time
            if sv["preferred_date"]:
                sv["status"] = "READY_TO_BOOK"
            return INTENT_TIME_ANSWER

    # Retry after FAILED: bare date/time
    if sv["status"] == "FAILED":
        if extracted_date:
            sv["preferred_date"] = extracted_date
            if sv["preferred_time"]:
                sv["status"] = "READY_TO_BOOK"
            return INTENT_BOOKING_RETRY_DATE
        if extracted_time:
            sv["preferred_time"] = extracted_time
            if sv["preferred_date"]:
                sv["status"] = "READY_TO_BOOK"
            return INTENT_TIME_ANSWER

    # ---- PRIORITY 9: Contact request ------------------------------------------
    contact_triggers = ["contact", "phone number", "mobile", "whatsapp", "email",
                        "number chahiye", "conatct no", "contact no", "number do"]
    if any(w in msg for w in contact_triggers):
        return INTENT_CONTACT_REQUEST

    # ---- PRIORITY 10: Price query ---------------------------------------------
    if any(w in msg for w in ["price", "rate", "cost", "kitne", "kitna", "how much", "kimat", "lagega"]):
        return INTENT_PRICE_QUERY

    # ---- Price objection -------------------------------------------------------
    objection_triggers = ["expensive", "costly", "mehnga", "mahanga", "too much", "high price",
                          "afford nahi", "budget nahi", "zyada hai"]
    if any(w in msg for w in objection_triggers):
        if "price" not in session["primary_objections"]:
            session["primary_objections"].append("price")
        return INTENT_PRICE_OBJECTION

    # ---- Unknown question (hallucination guard) --------------------------------
    unknown_triggers = ["amenities", "amenity", "gym", "pool", "swimming", "clubhouse", "parking",
                        "helipad", "garden", "playground", "possession", "ready to move",
                        "construction", "payment plan", "emi", "discount", "offer",
                        "launch", "inventory", "floor", "size", "area", "carpet"]
    if any(w in msg for w in unknown_triggers):
        return INTENT_UNKNOWN_QUESTION

    # ---- Greeting --------------------------------------------------------------
    greeting_triggers = ["hello", "hi", "hey", "namaste", "namaskar", "good morning",
                         "good evening", "good afternoon", "hii", "helo", "hey there"]
    if any(w in msg for w in greeting_triggers):
        return INTENT_GREETING

    # ---- Thanks ---------------------------------------------------------------
    thanks_triggers = ["thank", "thanks", "dhanyawad", "shukriya", "shukriyaa"]
    if any(w in msg for w in thanks_triggers):
        return INTENT_THANKS

    # ---- Config only (no booking keyword) -------------------------------------
    if extracted_config:
        session["interest_level"] = "WARM"
        return INTENT_CONFIG_ANSWER

    return INTENT_GENERAL


# ---------------------------------------------------------------------------
# State injection for LLM — sent AFTER pre-processing (already updated)
# ---------------------------------------------------------------------------

def _build_state_context(session: Dict[str, Any], intent: str) -> str:
    sv   = session["site_visit"]
    cust = session["customer"]
    esc  = session["escalation"]
    fu   = session["follow_up"]

    lines = [
        "=== BACKEND STATE (already updated for this turn) ===",
        f"resolved_intent: {intent}",
        f"conversation_language: {session['conversation_language']}",
        f"is_new_session: {session.get('is_new_session', False)}",
        f"customer_name: {cust['name'] or 'unknown'}",
        f"customer_configuration: {cust['configuration'] or 'unknown'}",
        f"customer_budget: {cust['budget'] or 'unknown'}",
        f"customer_purpose: {cust['purpose'] or 'unknown'}",
        f"customer_purchase_timeline: {cust['purchase_timeline'] or 'unknown'}",
        f"opted_out: {session['opted_out']}",
        f"interest_level: {session['interest_level']}",
        f"site_visit_interested: {sv['interested']}",
        f"site_visit_status: {sv['status']}",
        f"preferred_date: {sv['preferred_date'] or 'not set'}",
        f"preferred_time: {sv['preferred_time'] or 'not set'}",
        f"booking_attempts: {sv['booking_attempts']}",
        f"booking_id: {sv['booking_id'] or 'none'}",
        f"escalation_requested: {esc['requested']}",
        f"escalation_accepted: {esc['accepted']}",
        f"follow_up_required: {fu['required']}",
        f"follow_up_time: {fu['preferred_time'] or 'not set'}",
        f"primary_objections: {session['primary_objections']}",
        f"last_agent_question: {session['last_question'] or 'none'}",
        "=== END STATE ===",
        "",
        "GENERATION RULES:",
        f"1. The resolved intent is: {intent}. Generate a response appropriate to this intent.",
        "2. DO NOT ask for information that is already known (see state above).",
        "3. If preferred_date is set, DO NOT ask for date again.",
        "4. If preferred_time is set, DO NOT ask for time again.",
        "5. If site_visit_interested=YES, DO NOT ask 'would you like a site visit?' again.",
        "6. If site_visit_interested=NO, stop site-visit workflow entirely.",
        "7. Move to the NEXT missing piece of information only.",
        "8. Respond in the same language as the customer.",
        "9. Keep response concise (1-2 sentences max unless greeting).",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Analytics dict builder
# ---------------------------------------------------------------------------

def _build_analytics_dict(session: Dict[str, Any]) -> dict:
    cust = session["customer"]
    sv   = session["site_visit"]
    fu   = session["follow_up"]
    esc  = session["escalation"]
    return {
        "customer_name": cust["name"] or "",
        "budget": cust["budget"] or "",
        "configuration": cust["configuration"] or "",
        "purpose": cust["purpose"] or "",
        "purchase_timeline": cust["purchase_timeline"] or "",
        "location_preference": "Sector 79, Gurugram",
        "interest_level": session["interest_level"],
        "site_visit_interested": sv["interested"],
        "site_visit_status": sv["status"],
        "booking_attempts": sv["booking_attempts"],
        "preferred_date": sv["preferred_date"] or "",
        "preferred_time": sv["preferred_time"] or "",
        "booking_id": sv["booking_id"] or "",
        "follow_up_required": fu["required"],
        "follow_up_time": fu["preferred_time"] or "",
        "opted_out": session["opted_out"],
        "human_escalation": esc["requested"],
        "escalation_accepted": esc["accepted"],
        "primary_objections": session["primary_objections"],
        "conversation_language": session["conversation_language"],
        "conversation_outcome": _compute_outcome(session),
    }


def _compute_outcome(session: Dict[str, Any]) -> str:
    sv  = session["site_visit"]
    esc = session["escalation"]
    if session["opted_out"]:
        return "Customer opted out"
    if sv["status"] == "BOOKED":
        return f"Site visit booked (ID: {sv['booking_id']})"
    if esc["accepted"]:
        return "Escalated to sales team"
    if esc["requested"]:
        return "Escalation requested — collecting contact info"
    if sv["status"] == "FAILED":
        return f"Booking failed after {sv['booking_attempts']} attempt(s)"
    if sv["status"] == "CANCELLED":
        return "Customer declined site visit"
    if sv["status"] in ("COLLECTING", "READY_TO_BOOK"):
        parts = []
        if sv["preferred_date"]:
            parts.append(f"date: {sv['preferred_date']}")
        if sv["preferred_time"]:
            parts.append(f"time: {sv['preferred_time']}")
        label = ", ".join(parts) if parts else "pending details"
        return f"Collecting booking details ({label})"
    return "In conversation"


# ---------------------------------------------------------------------------
# Main processing loop
# ---------------------------------------------------------------------------

async def process_agent_turn(session_id: str, user_message: str) -> Tuple[str, dict]:
    """
    Processing order (CRITICAL — do not change):
    1. Load/create session.
    2. Extract intent + update state (PRE-PROCESSING).
    3. Inject UPDATED state to LLM.
    4. LLM generates response.
    5. If booking is READY_TO_BOOK → execute booking backend.
    6. LLM Pass 2 with booking result.
    7. Track last_question. Return response + analytics.
    """
    session = get_or_create_session(session_id)
    history = session["history"]
    sv  = session["site_visit"]
    esc = session["escalation"]

    is_new = session.get("is_new_session", False)
    session["is_new_session"] = False

    # ── STEP 1: Pre-process — extract intent and update state ─────────────────
    intent = _extract_intent_and_update_state(user_message, session)
    logger.info(f"[{session_id}] Intent: {intent} | sv.status={sv['status']} | sv.date={sv['preferred_date']} | sv.time={sv['preferred_time']}")

    # ── STEP 2: Build state context with UPDATED state ────────────────────────
    state_ctx = _build_state_context(session, intent)
    messages_for_llm = list(history)
    messages_for_llm.append({"role": "system", "content": state_ctx})
    messages_for_llm.append({"role": "user", "content": user_message})

    # ── STEP 3: LLM Pass 1 ───────────────────────────────────────────────────
    llm_out = await get_chat_completion(messages_for_llm, session, intent)
    response_text = llm_out.get("response", "How can I help you?")

    # Merge any extra analytics the LLM extracted (name, purpose, timeline, language)
    _merge_llm_analytics(llm_out, session)

    # Append to persistent history
    history.append({"role": "user", "content": user_message})
    history.append({"role": "assistant", "content": response_text})

    # ── STEP 4: Booking Gate (READY_TO_BOOK only) ─────────────────────────────
    should_book = (
        sv["status"] == "READY_TO_BOOK"
        and sv["preferred_date"]
        and sv["preferred_time"]
    )

    if should_book:
        date = sv["preferred_date"]
        time = sv["preferred_time"]
        sv["status"] = "BOOKING"
        logger.info(f"[{session_id}] Booking: {date} at {time}")

        booking_result = book_site_visit_internal(date, time)
        sv["booking_attempts"] += 1
        logger.info(f"[{session_id}] Result: {booking_result}")

        if booking_result.get("success"):
            sv["status"] = "BOOKED"
            sv["booking_id"] = booking_result["booking_id"]
            session["interest_level"] = "HOT"
        else:
            sv["status"] = "FAILED"
            # Keep preferred_time for re-use; clear date so customer provides new one

        system_update = (
            f"SYSTEM BOOKING SERVICE UPDATE: "
            f"Booking for {date} at {time} returned: {json.dumps(booking_result)}. "
            f"booking_attempts_total: {sv['booking_attempts']}. "
            f"{'Confirm booking with the booking_id from the result. Do NOT invent a booking ID.' if booking_result.get('success') else 'Apologize. Say slot is unavailable. Ask if they want to try another date or time.'} "
            f"Respond in {session['conversation_language']}. Keep it to 1-2 sentences."
        )

        messages_for_pass2 = list(history)
        messages_for_pass2.append({"role": "system", "content": system_update})

        final_out = await get_chat_completion(messages_for_pass2, session, "BOOKING_RESULT")
        response_text = final_out.get("response", response_text)

        # Update history with final response
        if history and history[-1]["role"] == "assistant":
            history[-1]["content"] = response_text
        else:
            history.append({"role": "assistant", "content": response_text})

    # ── STEP 5: Track last_question ───────────────────────────────────────────
    if "?" in response_text:
        session["last_question"] = response_text.strip()
        session["last_intent"] = intent

    return response_text, _build_analytics_dict(session)


def _merge_llm_analytics(llm_out: dict, session: Dict[str, Any]):
    """Merge non-critical LLM-extracted fields (name, language) into session."""
    analytics = llm_out.get("analytics", {}) or {}
    cust = session["customer"]

    if analytics.get("customer_name") and not cust["name"]:
        cust["name"] = analytics["customer_name"]
    if analytics.get("conversation_language"):
        session["conversation_language"] = analytics["conversation_language"]
    # Never let LLM override state machine fields — those are backend-owned
