from pydantic import BaseModel, Field
from typing import List


class ConversationAnalytics(BaseModel):
    customer_name: str = Field(default="", description="Name of the customer if provided")
    budget: str = Field(default="", description="Customer's budget preference or range")
    configuration: str = Field(default="", description="Required configuration, e.g., 2 BHK or 3 BHK")
    purpose: str = Field(default="", description="Purpose of purchase, e.g., self-use or investment")
    purchase_timeline: str = Field(default="", description="Timeline for purchase, e.g., immediate, 3 months")
    location_preference: str = Field(default="Sector 79, Gurugram", description="Location preference")
    interest_level: str = Field(default="UNKNOWN", description="HOT / WARM / COLD / UNKNOWN")
    # Site visit state machine
    site_visit_interested: str = Field(default="UNKNOWN", description="UNKNOWN | YES | NO")
    site_visit_status: str = Field(
        default="NOT_STARTED",
        description="NOT_STARTED | COLLECTING | READY_TO_BOOK | BOOKING | BOOKED | FAILED | ESCALATED | CANCELLED"
    )
    booking_attempts: int = Field(default=0, description="Number of booking attempts made")
    preferred_date: str = Field(default="", description="Customer's preferred date for site visit")
    preferred_time: str = Field(default="", description="Customer's preferred time slot for site visit")
    booking_id: str = Field(default="", description="Backend-generated booking ID on success")
    # Follow-up / escalation flags
    follow_up_required: bool = Field(default=False, description="Whether a follow-up is required")
    follow_up_time: str = Field(default="", description="Preferred follow-up time")
    opted_out: bool = Field(default=False, description="Customer opted out from all communication")
    human_escalation: bool = Field(default=False, description="Escalation to human agent requested")
    escalation_accepted: bool = Field(default=False, description="Escalation accepted by customer")
    # Qualification
    primary_objections: List[str] = Field(default_factory=list, description="List of objections raised")
    conversation_language: str = Field(default="English", description="English | Hindi | Hinglish")
    conversation_outcome: str = Field(default="", description="Summary outcome of the conversation")
