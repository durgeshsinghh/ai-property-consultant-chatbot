from pydantic import BaseModel, Field
from typing import Optional
from app.analytics import ConversationAnalytics

class ChatRequest(BaseModel):
    session_id: str = Field(..., description="Unique session identifier for conversation history")
    message: str = Field(..., description="The user's message text")

class ChatResponse(BaseModel):
    session_id: str = Field(..., description="The session identifier")
    response: str = Field(..., description="The agent's text response")
    analytics: ConversationAnalytics = Field(..., description="Structured analytics collected so far")

class BookingRequest(BaseModel):
    session_id: Optional[str] = Field(None, description="Session ID, optional")
    date: str = Field(..., description="Date for the site visit")
    time: str = Field(..., description="Time slot for the site visit")

class BookingResponse(BaseModel):
    success: bool = Field(..., description="True if booking succeeded, False otherwise")
    booking_id: Optional[str] = Field(None, description="Generated booking reference number on success")
    error: Optional[str] = Field(None, description="Error message describing booking failure if applicable")
