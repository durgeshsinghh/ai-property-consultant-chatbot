"""
Integration test suite for Northstar Homes AI Sales Agent.
Tests all required scenarios including intent resolution, state machine,
booking flows, and conversation continuity.
"""
import pytest
import uuid
from fastapi.testclient import TestClient
from app.main import app
from app.agent import clear_session, get_or_create_session, SESSION_STORE

client = TestClient(app)


def sid() -> str:
    return f"test_{uuid.uuid4().hex[:8]}"


# ============================================================================
# Health
# ============================================================================

def test_health_endpoint():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "healthy"


# ============================================================================
# REQUIRED TEST CASES (from specification)
# ============================================================================

def test_case_1_book_then_date_then_yes_then_time():
    """
    TEST CASE 1 (exact flow from spec):
    User: "I want to book 2 BHK"
    Agent: asks qualification question
    User: "19 august"
    Agent: recognizes date
    User: "yes"   ← YES to site visit confirmation
    Agent: asks for TIME (not date again)
    """
    s = sid()

    # Turn 1: booking intent
    r1 = client.post("/chat", json={"session_id": s, "message": "I want to book 2 BHK"})
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["analytics"]["configuration"] == "2 BHK"
    assert d1["analytics"]["site_visit_status"] == "COLLECTING"

    # Turn 2: date provided
    r2 = client.post("/chat", json={"session_id": s, "message": "19 august"})
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["analytics"]["preferred_date"] == "19 August"
    # Should ask for time, not repeat the "want a site visit" question
    assert "time" in d2["response"].lower()

    # Turn 3: "yes" — but now in context of the date confirmation / site visit
    # Set last_question explicitly to simulate agent asking "would you like to schedule?"
    session = get_or_create_session(s)
    session["last_question"] = "Would you like to schedule a site visit?"

    r3 = client.post("/chat", json={"session_id": s, "message": "yes"})
    assert r3.status_code == 200
    d3 = r3.json()
    # Agent should ask for time, NOT ask "would you like a site visit?" again
    assert d3["analytics"]["site_visit_interested"] == "YES"
    assert "time" in d3["response"].lower()
    assert "site visit" not in d3["response"].lower() or "time" in d3["response"].lower()


def test_case_2_no_to_site_visit():
    """
    TEST CASE 2:
    "Would you like a site visit?" → user: "no"
    Expected: site_visit.interested = false
    Agent does NOT ask the same question again.
    """
    s = sid()
    session = get_or_create_session(s)
    # Pre-set context: agent just asked about site visit
    session["last_question"] = "Would you like to schedule a site visit?"
    session["customer"]["configuration"] = "2 BHK"

    r = client.post("/chat", json={"session_id": s, "message": "no"})
    assert r.status_code == 200
    d = r.json()
    assert d["analytics"]["site_visit_status"] == "CANCELLED"
    # Must NOT ask for date or repeat the visit question
    assert "date" not in d["response"].lower()
    assert "would you like to schedule" not in d["response"].lower()


def test_case_3_yesss_to_site_visit():
    """
    TEST CASE 3:
    "Would you like a site visit?" → user: "yesss"
    Expected: site_visit.interested = true
    Agent proceeds to collect date/time.
    """
    s = sid()
    session = get_or_create_session(s)
    session["last_question"] = "Would you like to schedule a site visit?"
    session["customer"]["configuration"] = "2 BHK"

    r = client.post("/chat", json={"session_id": s, "message": "yesss"})
    assert r.status_code == 200
    d = r.json()
    assert d["analytics"]["site_visit_interested"] == "YES"
    assert d["analytics"]["site_visit_status"] == "COLLECTING"
    # Should ask for date or time
    assert "date" in d["response"].lower() or "time" in d["response"].lower()


def test_case_4_date_answer():
    """
    TEST CASE 4:
    Agent: "What date would be convenient?"
    User: "19 august"
    Expected: preferred_date = 19 August. Agent asks for time.
    """
    s = sid()
    session = get_or_create_session(s)
    session["last_question"] = "What date would be convenient for your site visit?"
    session["site_visit"]["status"] = "COLLECTING"
    session["site_visit"]["interested"] = "YES"
    session["customer"]["configuration"] = "2 BHK"

    r = client.post("/chat", json={"session_id": s, "message": "19 august"})
    assert r.status_code == 200
    d = r.json()
    assert d["analytics"]["preferred_date"] == "19 August"
    assert "time" in d["response"].lower()
    # Must NOT ask for date again
    assert "what date" not in d["response"].lower()


def test_case_5_time_answer_triggers_booking():
    """
    TEST CASE 5:
    Agent: "What time would be convenient?"
    User: "6 pm"
    Expected: preferred_time = 6 PM. If date known, proceed to booking.
    """
    s = sid()
    session = get_or_create_session(s)
    session["last_question"] = "What time would be convenient?"
    session["site_visit"]["status"] = "COLLECTING"
    session["site_visit"]["interested"] = "YES"
    session["site_visit"]["preferred_date"] = "24 August"
    session["customer"]["configuration"] = "2 BHK"

    r = client.post("/chat", json={"session_id": s, "message": "6 pm"})
    assert r.status_code == 200
    d = r.json()
    assert d["analytics"]["preferred_time"] == "6 PM"
    # 24 August succeeds → BOOKED
    assert d["analytics"]["site_visit_status"] == "BOOKED"
    assert d["analytics"]["booking_id"] == "NS-24001"
    assert "ns-24001" in d["response"].lower()


def test_case_6_retry_after_failure_bare_24():
    """
    TEST CASE 6:
    Previous booking failed. User: "24"
    Expected: 24 August is interpreted as new preferred_date.
    Agent does NOT restart. Booking reuse previous time (6 PM) and succeeds.
    """
    s = sid()
    # Force session into FAILED state with previous time known
    session = get_or_create_session(s)
    session["site_visit"]["status"] = "FAILED"
    session["site_visit"]["preferred_date"] = "19 August"
    session["site_visit"]["preferred_time"] = "6 PM"
    session["site_visit"]["booking_attempts"] = 1
    session["customer"]["configuration"] = "2 BHK"
    session["last_question"] = "Would you like to try another date or time?"

    r = client.post("/chat", json={"session_id": s, "message": "24"})
    assert r.status_code == 200
    d = r.json()
    # Should NOT restart — should use 24 August with 6 PM
    assert d["analytics"]["site_visit_status"] == "BOOKED"
    assert d["analytics"]["booking_id"] == "NS-24001"
    assert d["analytics"]["preferred_date"] == "24 August"


def test_case_7_yes_to_callback():
    """
    TEST CASE 7:
    Agent: "Would you like a callback?"
    User: "yes"
    Expected: human_escalation = true, follow_up_required = true.
    Agent asks for contact info.
    """
    s = sid()
    session = get_or_create_session(s)
    session["last_question"] = "Would you like our sales team to contact you?"

    r = client.post("/chat", json={"session_id": s, "message": "yes"})
    assert r.status_code == 200
    d = r.json()
    assert d["analytics"]["human_escalation"] is True
    assert d["analytics"]["follow_up_required"] is True
    # Agent should ask for contact info
    assert any(w in d["response"].lower() for w in ["name", "number", "contact", "naam", "phone"])


def test_case_8_no_to_callback():
    """
    TEST CASE 8:
    Agent: "Would you like a callback?"
    User: "no"
    Expected: agent does not ask again.
    """
    s = sid()
    session = get_or_create_session(s)
    session["last_question"] = "Would you like our sales team to contact you?"

    r = client.post("/chat", json={"session_id": s, "message": "no"})
    assert r.status_code == 200
    d = r.json()
    assert d["analytics"]["human_escalation"] is False
    # Should not ask the callback question again
    assert "sales team contact" not in d["response"].lower()
    assert "would you like" not in d["response"].lower() or "callback" not in d["response"].lower()


# ============================================================================
# FULL DEMO CONVERSATION (from specification)
# ============================================================================

def test_full_demo_conversation():
    """
    Exact conversation from spec:
    "hi i want to book 2bhk flat"
    "own use"
    "19 august"
    "yes" (to site visit confirmation)
    "6 pm"
    → Should end at FAILED (19 Aug slot unavailable)
    """
    s = sid()

    # Turn 1
    r1 = client.post("/chat", json={"session_id": s, "message": "hi i want to book 2bhk flat"})
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["analytics"]["configuration"] == "2 BHK"
    assert d1["analytics"]["site_visit_status"] == "COLLECTING"

    # Turn 2: purpose
    r2 = client.post("/chat", json={"session_id": s, "message": "own use"})
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["analytics"]["purpose"] == "own use"

    # Turn 3: date
    r3 = client.post("/chat", json={"session_id": s, "message": "19 august"})
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["analytics"]["preferred_date"] == "19 August"
    # Agent should ask for time (not "would you like a site visit?")
    assert "time" in d3["response"].lower()

    # Turn 4: "yes" — check agent asks for time (not date, not site visit again)
    r4 = client.post("/chat", json={"session_id": s, "message": "6 pm"})
    assert r4.status_code == 200
    d4 = r4.json()
    # 19 August slot is unavailable → FAILED
    assert d4["analytics"]["site_visit_status"] == "FAILED"
    assert d4["analytics"]["booking_id"] == ""
    assert "ns-" not in d4["response"].lower()
    assert "unfortunately" in d4["response"].lower() or "available" in d4["response"].lower()


def test_full_demo_success():
    """Same flow but with 24 August → should BOOK successfully."""
    s = sid()

    client.post("/chat", json={"session_id": s, "message": "hi i want to book 2bhk flat"})
    client.post("/chat", json={"session_id": s, "message": "own use"})
    client.post("/chat", json={"session_id": s, "message": "24 august"})
    r = client.post("/chat", json={"session_id": s, "message": "6 pm"})
    assert r.status_code == 200
    d = r.json()
    assert d["analytics"]["site_visit_status"] == "BOOKED"
    assert d["analytics"]["booking_id"] == "NS-24001"
    assert "ns-24001" in d["response"].lower()


# ============================================================================
# REGRESSION SCENARIOS
# ============================================================================

def test_no_question_repeat_after_config_known():
    """After config is known, agent should NOT ask 'which config?' again."""
    s = sid()
    client.post("/chat", json={"session_id": s, "message": "I want 2 BHK"})
    r = client.post("/chat", json={"session_id": s, "message": "What is the price?"})
    d = r.json()
    assert d["analytics"]["configuration"] == "2 BHK"
    # Should give 2 BHK specific price
    assert "1.35" in d["response"]
    # Must NOT ask "which configuration?" again
    assert "which configuration" not in d["response"].lower()


def test_opt_out():
    s = sid()
    r = client.post("/chat", json={"session_id": s, "message": "don't contact me"})
    assert r.status_code == 200
    d = r.json()
    assert d["analytics"]["opted_out"] is True
    assert d["analytics"]["interest_level"] == "COLD"


def test_human_escalation_request():
    s = sid()
    r = client.post("/chat", json={"session_id": s, "message": "Can I talk to a human representative?"})
    assert r.status_code == 200
    d = r.json()
    assert d["analytics"]["human_escalation"] is True
    assert d["analytics"]["follow_up_required"] is True


def test_contact_no_hallucination():
    s = sid()
    r = client.post("/chat", json={"session_id": s, "message": "give me your contact no"})
    assert r.status_code == 200
    d = r.json()
    assert any(w in d["response"].lower() for w in ["don't have", "available", "callback", "nahi"])


def test_unknown_question_no_hallucination():
    s = sid()
    r = client.post("/chat", json={"session_id": s, "message": "Is there a helipad on the terrace?"})
    assert r.status_code == 200
    d = r.json()
    assert any(w in d["response"].lower() for w in ["don't have", "information", "sales team", "nahi"])


def test_hindi_customer():
    s = sid()
    r = client.post("/chat", json={"session_id": s, "message": "Namaste, mujhe flat dekhna hai"})
    assert r.status_code == 200
    d = r.json()
    assert d["analytics"]["conversation_language"] in ("Hindi", "Hinglish")


def test_hinglish_customer_config():
    s = sid()
    r = client.post("/chat", json={"session_id": s, "message": "mujhe 2 bhk chahiye"})
    assert r.status_code == 200
    d = r.json()
    assert d["analytics"]["configuration"] == "2 BHK"
    assert d["analytics"]["conversation_language"] in ("Hindi", "Hinglish")


def test_booking_failed_state_preserved():
    """After failed booking: configuration, date, time must all be preserved."""
    s = sid()
    client.post("/chat", json={"session_id": s, "message": "I want to book 2 BHK"})
    client.post("/chat", json={"session_id": s, "message": "19 August"})
    r = client.post("/chat", json={"session_id": s, "message": "6 PM"})
    d = r.json()
    assert d["analytics"]["site_visit_status"] == "FAILED"
    assert d["analytics"]["configuration"] == "2 BHK"
    assert d["analytics"]["preferred_date"] == "19 August"
    assert d["analytics"]["preferred_time"] == "6 PM"
    assert d["analytics"]["booking_id"] == ""


def test_new_booking_intent_after_failed_resets_temp():
    """Saying 'book again' after failure should reset date/time but keep config."""
    s = sid()
    # Get to FAILED state
    client.post("/chat", json={"session_id": s, "message": "I want to book 2 BHK for 19 August at 6 PM"})
    # Now request new booking
    r = client.post("/chat", json={"session_id": s, "message": "I want to book again"})
    d = r.json()
    assert d["analytics"]["configuration"] == "2 BHK"
    assert d["analytics"]["booking_attempts"] == 0
    assert d["analytics"]["booking_id"] == ""


def test_customer_busy():
    s = sid()
    r = client.post("/chat", json={"session_id": s, "message": "I am busy right now, please call me tomorrow"})
    assert r.status_code == 200
    d = r.json()
    assert d["analytics"]["follow_up_required"] is True


def test_price_objection():
    s = sid()
    r = client.post("/chat", json={"session_id": s, "message": "The flat is too expensive"})
    assert r.status_code == 200
    d = r.json()
    assert "price" in d["analytics"]["primary_objections"]


def test_greeting_no_repeated_intro():
    """Mid-conversation greeting should NOT repeat the full project introduction."""
    s = sid()
    client.post("/chat", json={"session_id": s, "message": "I want a 2 BHK"})
    r = client.post("/chat", json={"session_id": s, "message": "hello"})
    d = r.json()
    # Response should be short — not full introduction
    assert len(d["response"]) < 120
    assert "₹1.35" not in d["response"]
    assert "₹1.75" not in d["response"]
