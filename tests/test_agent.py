import pytest
from app.agent import (
    get_or_create_session, clear_session, process_agent_turn, SESSION_STORE
)


@pytest.mark.asyncio
async def test_session_lifecycle():
    """Test session initialization, retrieval, and clearing."""
    session_id = "test_lifecycle_session"
    clear_session(session_id)
    assert session_id not in SESSION_STORE

    session = get_or_create_session(session_id)
    assert session_id in SESSION_STORE
    assert len(session["history"]) == 1  # system prompt only
    assert session["customer"]["name"] is None
    assert session["site_visit"]["status"] == "NOT_STARTED"
    assert session["site_visit"]["interested"] == "UNKNOWN"

    # Retrieve — same object
    session2 = get_or_create_session(session_id)
    assert session is session2

    clear_session(session_id)
    assert session_id not in SESSION_STORE


@pytest.mark.asyncio
async def test_agent_turn_basic():
    """Test that a basic turn appends history and returns analytics."""
    session_id = "test_turn_basic"
    clear_session(session_id)

    response, analytics = await process_agent_turn(session_id, "Hi, my name is Amit")

    assert response
    assert analytics["customer_name"] == "Amit"

    session = get_or_create_session(session_id)
    # history: [system_prompt, user_msg, assistant_msg]
    assert len(session["history"]) == 3
    assert session["history"][1]["role"] == "user"
    assert session["history"][1]["content"] == "Hi, my name is Amit"

    clear_session(session_id)


@pytest.mark.asyncio
async def test_intent_extraction_yes_to_site_visit():
    """'yes' after site visit question should advance to date collection."""
    session_id = "test_yes_intent"
    clear_session(session_id)

    # Turn 1: booking intent
    await process_agent_turn(session_id, "I want to book a 2 BHK")

    # Manually set last_question to simulate agent asking about date
    session = get_or_create_session(session_id)
    session["last_question"] = "Would you like to schedule a site visit?"

    # Turn 2: yes
    response, analytics = await process_agent_turn(session_id, "yes")

    # Should ask for date, not repeat the site-visit question
    assert analytics["site_visit_status"] == "COLLECTING"
    assert "site visit" not in response.lower() or "date" in response.lower()
    assert "₹1.35" not in response  # No repetition of intro

    clear_session(session_id)


@pytest.mark.asyncio
async def test_intent_extraction_no_to_site_visit():
    """'no' after site visit question should cancel the visit."""
    session_id = "test_no_intent"
    clear_session(session_id)

    session = get_or_create_session(session_id)
    session["last_question"] = "Would you like to schedule a site visit?"

    response, analytics = await process_agent_turn(session_id, "no")

    assert analytics["site_visit_status"] == "CANCELLED"
    # Should NOT ask for a date
    assert "date" not in response.lower()

    clear_session(session_id)


@pytest.mark.asyncio
async def test_state_preserved_across_turns():
    """Name and configuration should persist across multiple turns."""
    session_id = "test_state_persist"
    clear_session(session_id)

    await process_agent_turn(session_id, "Hello, I am Rahul")
    _, a2 = await process_agent_turn(session_id, "I am looking for a 3 BHK")
    assert a2["customer_name"] == "Rahul"
    assert a2["configuration"] == "3 BHK"

    _, a3 = await process_agent_turn(session_id, "The price is too expensive")
    assert a3["customer_name"] == "Rahul"
    assert a3["configuration"] == "3 BHK"
    assert "price" in a3["primary_objections"]

    clear_session(session_id)
