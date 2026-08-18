import os
import json
import logging
import re
import httpx
from dotenv import load_dotenv
from typing import Optional

logger = logging.getLogger("llm_service")
logging.basicConfig(level=logging.INFO)

load_dotenv()

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_BASE_URL = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
MODEL_NAME = os.getenv("MODEL_NAME", "nvidia/llama-3.1-nemotron-70b-instruct")


def get_api_key() -> str:
    load_dotenv(override=True)
    key = os.getenv("OPENROUTER_API_KEY", "").strip().strip('"').strip("'")
    return key


def is_api_key_configured() -> bool:
    key = get_api_key()
    return bool(key and not key.startswith("your_openrouter") and len(key) > 10)


# ---------------------------------------------------------------------------
# Language detection utility (imported by agent.py)
# ---------------------------------------------------------------------------

def _detect_language(text: str) -> str:
    devanagari = any(0x0900 <= ord(c) <= 0x097F for c in text)
    if devanagari or "namaste" in text.lower():
        return "Hindi"
    hinglish_markers = [
        "mera", "naam", "hai", "kya", "batao", "chahiye", "dekhna",
        "karna", "hoon", "nahi", "bahut", "aur", "mujhe", "haan",
        "acha", "theek", "bilkul", "shukriya", "dhanyawad", "baje",
        "kitne", "kimat", "aapka", "aapki", "apna", "karo", "karenge",
    ]
    t = text.lower()
    if any(m in t for m in hinglish_markers):
        return "Hinglish"
    return "English"


# ---------------------------------------------------------------------------
# MOCK COMPLETION
# Receives pre-resolved intent + already-updated session state.
# Generates the appropriate response directly — NO re-computation of intent.
# ---------------------------------------------------------------------------

async def get_mock_completion(messages: list, session: dict, intent: str) -> dict:
    """
    Intent-driven mock agent.
    The intent has ALREADY been extracted and state has ALREADY been updated
    by agent.py before this is called. This function only generates the
    appropriate natural language response.
    """
    logger.info(f"Mock agent responding to intent: {intent}")

    sv   = session["site_visit"]
    cust = session["customer"]
    esc  = session["escalation"]
    fu   = session["follow_up"]
    lang = session.get("conversation_language", "English")

    # Pull known data
    config    = cust.get("configuration") or ""
    name      = cust.get("name") or ""
    date      = sv.get("preferred_date") or ""
    time_slot = sv.get("preferred_time") or ""
    purpose   = cust.get("purpose") or ""
    timeline  = cust.get("purchase_timeline") or ""
    attempts  = sv.get("booking_attempts", 0)
    sv_status = sv.get("status", "NOT_STARTED")

    def t(en: str, hi: str, hin: str) -> str:
        """Return text in the correct language."""
        if lang == "Hindi":   return hi
        if lang == "Hinglish": return hin
        return en

    def base_analytics(**kw) -> dict:
        a = {
            "customer_name": name,
            "configuration": config,
            "budget": cust.get("budget") or "",
            "purpose": purpose,
            "purchase_timeline": timeline,
            "location_preference": "Sector 79, Gurugram",
            "interest_level": session.get("interest_level", "UNKNOWN"),
            "site_visit_status": sv_status,
            "follow_up_required": fu["required"],
            "follow_up_time": fu["preferred_time"] or "",
            "opted_out": session.get("opted_out", False),
            "human_escalation": esc["requested"],
            "primary_objections": list(session.get("primary_objections", [])),
            "conversation_language": lang,
            "conversation_outcome": "",
        }
        a.update(kw)
        return a

    def resp(text: str, booking_req=None, **kw):
        return {"response": text, "booking_request": booking_req, "analytics": base_analytics(**kw)}

    # ── Pass 2: Booking result ─────────────────────────────────────────────
    if intent == "BOOKING_RESULT":
        last_sys = next((m for m in reversed(messages) if m.get("role") == "system"), {})
        content = last_sys.get("content", "")
        success = '"success": true' in content or '"success": True' in content

        if success:
            bid = "NS-24001"
            if '"booking_id": "' in content:
                try:
                    bid = content.split('"booking_id": "')[1].split('"')[0]
                except Exception:
                    pass
            text = t(
                f"Your site visit for Northstar One is confirmed for {date} at {time_slot}. Your booking ID is {bid}.",
                f"{date} को {time_slot} बजे नॉर्थस्टार वन का साइट विजिट कन्फर्म हो गया। बुकिंग आईडी: {bid}।",
                f"Northstar One ka site visit {date} ko {time_slot} ke liye confirm ho gaya. Booking ID: {bid}.",
            )
            return resp(text, site_visit_status="BOOKED", interest_level="HOT",
                        conversation_outcome=f"Site visit booked (ID: {bid})")
        else:
            if attempts >= 3:
                text = t(
                    "I've tried several times but no slot is available. Would you like our sales team to contact you?",
                    "मैंने कई बार कोशिश की लेकिन कोई स्लॉट उपलब्ध नहीं है। क्या बिक्री टीम आपसे संपर्क करे?",
                    "Maine kai baar try kiya par koi slot available nahi hai. Kya sales team aapse contact kare?",
                )
                return resp(text, site_visit_status="FAILED", human_escalation=True,
                            follow_up_required=True)
            else:
                text = t(
                    "Unfortunately, that slot isn't available. Would you like to try another date or time?",
                    "दुर्भाग्य से वह स्लॉट उपलब्ध नहीं है। क्या आप कोई और तारीख या समय आज़माना चाहेंगे?",
                    "Unfortunately, wo slot available nahi hai. Kya aap koi aur date ya time try karna chahenge?",
                )
                return resp(text, site_visit_status="FAILED",
                            conversation_outcome="Booking failed — asking for alternative")

    # ── Opt-out ─────────────────────────────────────────────────────────────
    if intent == "OPT_OUT":
        text = t(
            "Understood. I won't contact you again. Thank you for your time.",
            "समझ गया। मैं अब संपर्क नहीं करूँगा। आपके समय के लिए धन्यवाद।",
            "Samajh gaya. Ab contact nahi karunga. Aapke time ke liye shukriya.",
        )
        return resp(text, opted_out=True, interest_level="COLD",
                    conversation_outcome="Customer opted out")

    # ── Human escalation ─────────────────────────────────────────────────────
    if intent == "HUMAN_ESCALATION":
        text = t(
            "I'll arrange for a relationship manager to contact you. May I have your name and contact number?",
            "मैं रिलेशनशिप मैनेजर से संपर्क करवाता हूँ। आपका नाम और फ़ोन नंबर क्या है?",
            "Main relationship manager se contact karwata hoon. Aapka naam aur phone number kya hai?",
        )
        return resp(text, human_escalation=True, follow_up_required=True, interest_level="HOT",
                    conversation_outcome="Escalation requested")

    # ── Callback yes ─────────────────────────────────────────────────────────
    if intent == "CALLBACK_YES":
        text = t(
            "Our sales team will contact you shortly. May I have your name and contact number?",
            "हमारी बिक्री टीम जल्द संपर्क करेगी। आपका नाम और फ़ोन नंबर क्या है?",
            "Humari sales team jald contact karegi. Aapka naam aur phone number kya hai?",
        )
        return resp(text, human_escalation=True, follow_up_required=True, interest_level="HOT",
                    conversation_outcome="Callback confirmed")

    # ── Callback no ──────────────────────────────────────────────────────────
    if intent == "CALLBACK_NO":
        text = t(
            "No problem. Feel free to reach out anytime if you need assistance.",
            "कोई बात नहीं। जब भी ज़रूरत हो, बेझिझक संपर्क करें।",
            "No problem. Jab bhi zaroorat ho, contact kar sakte hain.",
        )
        return resp(text, interest_level="WARM")

    # ── Site visit: YES (confirmed interest) → ask for NEXT missing field ────
    if intent == "SITE_VISIT_CONFIRMATION_YES":
        if not date:
            text = t(
                "What date would be convenient for your site visit?",
                "आपकी साइट विजिट के लिए कौन सी तारीख सुविधाजनक रहेगी?",
                "Aapki site visit ke liye kaunsi date convenient rahegi?",
            )
        elif not time_slot:
            text = t(
                f"I've noted {date}. What time would be convenient?",
                f"मैंने {date} नोट कर लिया। कौन सा समय सुविधाजनक रहेगा?",
                f"Maine {date} note kar liya. Kaunsa time convenient rahega?",
            )
        else:
            text = t(
                f"Let me book a site visit for {date} at {time_slot}.",
                f"{date} को {time_slot} बजे बुकिंग कर रहे हैं।",
                f"{date} ko {time_slot} ke liye booking kar rahe hain.",
            )
        return resp(text, site_visit_status="COLLECTING", interest_level="HOT")

    # ── Site visit: NO ────────────────────────────────────────────────────────
    if intent == "SITE_VISIT_CONFIRMATION_NO":
        text = t(
            "No problem. If you'd like information about Northstar One or want to schedule a visit later, just let me know.",
            "कोई बात नहीं। बाद में जानकारी या विजिट के लिए बताइएगा।",
            "No problem. Baad mein visit ya information ke liye batao.",
        )
        return resp(text, site_visit_status="CANCELLED", interest_level="WARM")

    # ── Date answer ─────────────────────────────────────────────────────────
    if intent == "DATE_ANSWER":
        if not time_slot:
            text = t(
                f"I've noted {date}. What time would be convenient for your visit?",
                f"मैंने {date} नोट कर लिया। विजिट के लिए कौन सा समय सुविधाजनक रहेगा?",
                f"Maine {date} note kar liya. Visit ke liye kaunsa time convenient rahega?",
            )
        else:
            # Both date and time known → will book after this turn
            text = t(
                f"Let me book a site visit for {date} at {time_slot}.",
                f"{date} को {time_slot} बजे बुकिंग कर रहे हैं।",
                f"{date} ko {time_slot} ke liye booking kar rahe hain.",
            )
        return resp(text, site_visit_status="COLLECTING", interest_level="HOT")

    # ── Time answer ─────────────────────────────────────────────────────────
    if intent == "TIME_ANSWER":
        if not date:
            text = t(
                f"I've noted {time_slot}. What date would be convenient?",
                f"मैंने {time_slot} बजे नोट कर लिया। कौन सी तारीख सुविधाजनक रहेगी?",
                f"Maine {time_slot} note kar liya. Kaunsi date convenient rahegi?",
            )
        else:
            text = t(
                f"Let me book a site visit for {date} at {time_slot}.",
                f"{date} को {time_slot} बजे बुकिंग कर रहे हैं।",
                f"{date} ko {time_slot} ke liye booking kar rahe hain.",
            )
        return resp(text, site_visit_status="COLLECTING", interest_level="HOT")

    # ── Both date and time provided at once ──────────────────────────────────
    if intent == "DATE_AND_TIME_ANSWER":
        text = t(
            f"Let me book a site visit for {date} at {time_slot}.",
            f"{date} को {time_slot} बजे साइट विजिट बुक कर रहे हैं।",
            f"{date} ko {time_slot} baje site visit book kar rahe hain.",
        )
        return resp(text, site_visit_status="READY_TO_BOOK", interest_level="HOT")

    # ── Booking retry date ───────────────────────────────────────────────────
    if intent == "BOOKING_RETRY_DATE":
        if time_slot:
            text = t(
                f"Sure. Let me try {date} at {time_slot}.",
                f"ठीक है, {date} को {time_slot} बजे कोशिश करते हैं।",
                f"Theek hai, {date} ko {time_slot} ke liye try karte hain.",
            )
        else:
            text = t(
                f"I've noted {date}. What time would be convenient?",
                f"मैंने {date} नोट कर लिया। कौन सा समय सुविधाजनक रहेगा?",
                f"Maine {date} note kar liya. Kaunsa time convenient rahega?",
            )
        return resp(text, site_visit_status="COLLECTING", interest_level="HOT")

    # ── Booking intent (has keyword, needs to collect date/time) ────────────
    if intent == "BOOKING_INTENT":
        # Determine what is still missing
        if not config:
            text = t(
                "I'd be happy to arrange a site visit. Are you interested in a 2 BHK or 3 BHK?",
                "साइट विजिट की व्यवस्था करने में खुशी होगी। आप 2 BHK या 3 BHK में रुचि रखते हैं?",
                "Site visit arrange karne mein khushi hogi. Aap 2 BHK ya 3 BHK mein interested hain?",
            )
        elif not date:
            text = t(
                f"I can arrange a site visit for the {config}. What date would be convenient?",
                f"{config} के लिए साइट विजिट कर सकते हैं। कौन सी तारीख सुविधाजनक रहेगी?",
                f"{config} ke liye site visit arrange kar sakte hain. Kaunsi date convenient rahegi?",
            )
        elif not time_slot:
            text = t(
                f"I've noted {date}. What time would be convenient for your visit?",
                f"मैंने {date} नोट कर लिया। कौन सा समय सुविधाजनक रहेगा?",
                f"Maine {date} note kar liya. Kaunsa time convenient rahega?",
            )
        else:
            text = t(
                f"Let me book a site visit for {date} at {time_slot}.",
                f"{date} को {time_slot} बजे बुकिंग कर रहे हैं।",
                f"{date} ko {time_slot} ke liye booking kar rahe hain.",
            )
        return resp(text, site_visit_status="COLLECTING", interest_level="HOT")

    # ── Config answer (no booking keyword) ───────────────────────────────────
    if intent == "CONFIG_ANSWER":
        price = "₹1.35 crore" if "2" in config else "₹1.75 crore"
        price_hi = "₹1.35 करोड़" if "2" in config else "₹1.75 करोड़"
        text = t(
            f"The {config} starts at {price} onwards. Is this for your own use or as an investment?",
            f"{config} की शुरुआती कीमत {price_hi} है। क्या यह अपने उपयोग के लिए है या निवेश के लिए?",
            f"{config} ki starting price {price} onwards hai. Kya yeh apne use ke liye hai ya investment?",
        )
        return resp(text, interest_level="WARM", conversation_outcome="Configuration captured")

    # ── Purpose answer ───────────────────────────────────────────────────────
    if intent == "PURPOSE_ANSWER":
        if config and not timeline:
            text = t(
                "When are you looking to purchase?",
                "आप कब तक खरीदना चाहते हैं?",
                "Aap kab tak purchase karna chahenge?",
            )
        elif config and timeline:
            # Move to site visit
            text = t(
                f"Would you like to schedule a site visit for the {config}?",
                f"क्या आप {config} के लिए साइट विजिट शेड्यूल करना चाहेंगे?",
                f"Kya aap {config} ke liye site visit schedule karna chahenge?",
            )
        else:
            text = t(
                "Got it. Which configuration are you interested in — 2 BHK or 3 BHK?",
                "समझ गया। आप 2 BHK या 3 BHK में रुचि रखते हैं?",
                "Samajh gaya. Aap 2 BHK ya 3 BHK mein interested hain?",
            )
        return resp(text, purpose=purpose, interest_level="WARM")

    # ── Timeline answer ──────────────────────────────────────────────────────
    if intent == "TIMELINE_ANSWER":
        if config:
            text = t(
                f"Would you like to schedule a site visit for the {config}?",
                f"क्या आप {config} के लिए साइट विजिट शेड्यूल करना चाहेंगे?",
                f"Kya aap {config} ke liye site visit schedule karna chahenge?",
            )
        else:
            text = t(
                "Which configuration are you interested in — 2 BHK or 3 BHK?",
                "आप 2 BHK या 3 BHK में रुचि रखते हैं?",
                "Aap 2 BHK ya 3 BHK mein interested hain?",
            )
        return resp(text, interest_level="WARM")

    # ── Price query ──────────────────────────────────────────────────────────
    if intent == "PRICE_QUERY":
        if config == "2 BHK":
            text = t(
                "2 BHK homes start at ₹1.35 crore onwards. Would you like to schedule a site visit?",
                "2 BHK घरों की शुरुआती कीमत ₹1.35 करोड़ है। क्या साइट विजिट शेड्यूल करें?",
                "2 BHK homes ki starting price ₹1.35 crore onwards hai. Kya site visit schedule karein?",
            )
        elif config == "3 BHK":
            text = t(
                "3 BHK homes start at ₹1.75 crore onwards. Would you like to schedule a site visit?",
                "3 BHK घरों की शुरुआती कीमत ₹1.75 करोड़ है। क्या साइट विजिट शेड्यूल करें?",
                "3 BHK homes ki starting price ₹1.75 crore onwards hai. Kya site visit schedule karein?",
            )
        else:
            text = t(
                "2 BHK homes start at ₹1.35 crore and 3 BHK homes start at ₹1.75 crore. Which configuration interests you?",
                "2 BHK ₹1.35 करोड़ से और 3 BHK ₹1.75 करोड़ से शुरू होती है। आपकी पसंद?",
                "2 BHK ₹1.35 crore se aur 3 BHK ₹1.75 crore se start hoti hai. Aapki pasand?",
            )
        return resp(text, interest_level="WARM")

    # ── Price objection ───────────────────────────────────────────────────────
    if intent == "PRICE_OBJECTION":
        text = t(
            "I understand. The starting prices are ₹1.35 crore for 2 BHK and ₹1.75 crore for 3 BHK. Would you like our sales team to discuss options with you?",
            "समझ गया। 2 BHK ₹1.35 करोड़ से और 3 BHK ₹1.75 करोड़ से शुरू है। क्या बिक्री टीम विकल्पों पर चर्चा करे?",
            "Samajh gaya. 2 BHK ₹1.35 crore se aur 3 BHK ₹1.75 crore se start hai. Kya sales team options discuss kare?",
        )
        return resp(text, primary_objections=["price"], interest_level="WARM",
                    conversation_outcome="Price objection handled")

    # ── Contact request ───────────────────────────────────────────────────────
    if intent == "CONTACT_REQUEST":
        text = t(
            "I don't have the official contact details available right now. Would you like me to arrange a callback from the sales team?",
            "मेरे पास अभी आधिकारिक संपर्क विवरण नहीं हैं। क्या बिक्री टीम से कॉल बैक की व्यवस्था करूँ?",
            "Mere paas abhi official contact details nahi hain. Kya main sales team se callback arrange karu?",
        )
        return resp(text, interest_level="WARM", conversation_outcome="Contact request — callback offered")

    # ── Unknown question ──────────────────────────────────────────────────────
    if intent == "UNKNOWN_QUESTION":
        text = t(
            "I don't have that information available right now. I can arrange for our sales team to assist you.",
            "मेरे पास यह जानकारी अभी उपलब्ध नहीं है। मैं बिक्री टीम से सहायता दिला सकता हूँ।",
            "Mere paas yeh information abhi nahi hai. Main sales team ko aapki help ke liye arrange kar sakta hoon.",
        )
        return resp(text, interest_level="WARM", conversation_outcome="Unknown info — callback offered")

    # ── Busy / callback later ─────────────────────────────────────────────────
    if intent == "BUSY_CALLBACK":
        ft = fu.get("preferred_time", "Later")
        text = t(
            f"No problem. When would be a good time for our team to contact you?",
            f"कोई बात नहीं। हमारी टीम आपसे कब संपर्क करे?",
            f"No problem. Humari team aapse kab contact kare?",
        )
        return resp(text, follow_up_required=True, follow_up_time=ft, interest_level="WARM",
                    conversation_outcome="Callback requested")

    # ── Greeting ──────────────────────────────────────────────────────────────
    if intent == "GREETING":
        sv_status = sv.get("status", "NOT_STARTED")
        sv_interested = sv.get("interested", "UNKNOWN")
        is_new = session.get("is_new_session", True)

        if is_new or sv_status == "NOT_STARTED":
            text = t(
                "Namaste! Welcome to Northstar Homes. I'm your property advisor for Northstar One in Sector 79, Gurugram. We have 2 BHK homes starting at ₹1.35 crore and 3 BHK homes starting at ₹1.75 crore. Which layout are you interested in?",
                "नमस्ते! नॉर्थस्टार होम्स में आपका स्वागत है। मैं सेक्टर 79, गुरुग्राम के नॉर्थस्टार वन का प्रॉपर्टी सलाहकार हूँ। 2 BHK ₹1.35 करोड़ से और 3 BHK ₹1.75 करोड़ से। आप किसमें रुचि रखते हैं?",
                "Namaste! Northstar Homes mein aapka swagat hai. Main Northstar One, Sector 79, Gurugram ka property advisor hoon. 2 BHK ₹1.35 crore se aur 3 BHK ₹1.75 crore se. Aap kismein interested hain?",
            )
        elif sv_status in ("COLLECTING", "FAILED"):
            text = t(
                "Hello! We can continue with your site visit booking. What date would work for you?",
                "नमस्ते! साइट विजिट बुकिंग जारी रख सकते हैं। कौन सी तारीख?",
                "Hello! Site visit booking continue kar sakte hain. Kaunsi date?",
            ) if not date else t(
                f"Hello! I have {date} noted. What time would work for you?",
                f"नमस्ते! {date} नोट है। कौन सा समय?",
                f"Hello! {date} note hai. Kaunsa time?",
            )
        else:
            text = t(
                "Hello! How can I help you today?",
                "नमस्ते! आज मैं आपकी कैसे सहायता कर सकता हूँ?",
                "Hello! Aaj main aapki kaise help kar sakta hoon?",
            )
        return resp(text, interest_level="WARM")

    # ── Thanks ────────────────────────────────────────────────────────────────
    if intent == "THANKS":
        text = t(
            "You're welcome! Feel free to reach out anytime.",
            "आपका स्वागत है! जब भी ज़रूरत हो बताइएगा।",
            "You're welcome! Jab bhi zaroorat ho batao.",
        )
        return resp(text, interest_level="WARM")

    # ── Purpose answer details ────────────────────────────────────────────────
    if intent == "PURPOSE_ANSWER":
        next_q = t(
            "When are you looking to purchase?",
            "आप कब तक खरीदना चाहते हैं?",
            "Aap kab tak purchase karna chahenge?",
        )
        return resp(next_q, interest_level="WARM")

    # ── General fallback ──────────────────────────────────────────────────────
    if config:
        if sv.get("interested") == "YES" and not date:
            text = t(
                f"What date would be convenient for your {config} site visit?",
                f"{config} साइट विजिट के लिए कौन सी तारीख सुविधाजनक रहेगी?",
                f"{config} site visit ke liye kaunsi date convenient rahegi?",
            )
            return resp(text, site_visit_status="COLLECTING", interest_level="HOT")
        text = t(
            f"You're interested in a {config}. Would you like to schedule a site visit?",
            f"आप {config} में रुचि रखते हैं। क्या साइट विजिट शेड्यूल करना चाहेंगे?",
            f"Aap {config} mein interested hain. Kya site visit schedule karna chahenge?",
        )
        return resp(text, interest_level="WARM")

    text = t(
        "Northstar One in Sector 79, Gurugram offers 2 BHK (₹1.35 crore+) and 3 BHK (₹1.75 crore+). Which configuration are you interested in?",
        "नॉर्थस्टार वन, सेक्टर 79, गुरुग्राम में 2 BHK (₹1.35 करोड़+) और 3 BHK (₹1.75 करोड़+) उपलब्ध हैं। आप किसमें रुचि रखते हैं?",
        "Northstar One, Sector 79, Gurugram mein 2 BHK (₹1.35 crore+) aur 3 BHK (₹1.75 crore+) available hain. Aap kismein interested hain?",
    )
    return resp(text, interest_level="UNKNOWN")


# ---------------------------------------------------------------------------
# Live LLM via OpenRouter
# ---------------------------------------------------------------------------

async def get_chat_completion(messages: list, session: dict, intent: str = "GENERAL") -> dict:
    if not is_api_key_configured():
        return await get_mock_completion(messages, session, intent)

    api_key = get_api_key()
    url = f"{OPENROUTER_BASE_URL}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/huvo-ai-assignment",
        "X-Title": "Northstar AI Sales Agent",
    }
    payload = {
        "model": MODEL_NAME,
        "messages": messages,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
    }

    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            logger.info(f"Calling OpenRouter ({MODEL_NAME}) for intent={intent}...")
            r = await client.post(url, headers=headers, json=payload)
            if r.status_code != 200:
                logger.error(f"OpenRouter {r.status_code}: {r.text[:400]}")
                return await get_mock_completion(messages, session, intent)
            result = r.json()
            raw = result["choices"][0]["message"]["content"].strip()
            if raw.startswith("```"):
                lines = raw.splitlines()
                lines = lines[1:] if lines[0].startswith("```") else lines
                lines = lines[:-1] if lines[-1].strip() == "```" else lines
                raw = "\n".join(lines).strip()
            parsed = json.loads(raw)
            logger.info("OpenRouter response parsed successfully.")
            return parsed
    except httpx.RequestError as e:
        logger.error(f"HTTP error: {e}")
        return await get_mock_completion(messages, session, intent)
    except json.JSONDecodeError as e:
        logger.error(f"JSON parse error: {e}")
        return await get_mock_completion(messages, session, intent)
    except Exception as e:
        logger.error(f"LLM error: {e}")
        return await get_mock_completion(messages, session, intent)
