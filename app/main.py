import os
import logging
from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from app.models import ChatRequest, ChatResponse, BookingRequest, BookingResponse
from app.booking import book_site_visit_internal
from app.agent import process_agent_turn
from app.services.llm_service import MODEL_NAME, is_api_key_configured

# Initialize logger
logger = logging.getLogger("main")
logging.basicConfig(level=logging.INFO)

app = FastAPI(
    title="Northstar Homes AI Sales Agent",
    description="AI sales coordinator for Northstar One residential project in Gurugram.",
    version="1.0.0"
)

# Enable CORS for frontend flexibility
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/health", status_code=status.HTTP_200_OK)
async def health_check():
    """
    Health check endpoint returning application status, configured model, and API key presence.
    """
    return {
        "status": "healthy",
        "configured_model": MODEL_NAME,
        "api_key_set": is_api_key_configured(),
        "mode": "live" if is_api_key_configured() else "mock"
    }

@app.post("/chat", response_model=ChatResponse, status_code=status.HTTP_200_OK)
async def chat_endpoint(request: ChatRequest):
    """
    Chat endpoint. Manages conversation memory, qualification progress,
    objection handling, site visit schedules, and human escalations.
    """
    if not request.session_id.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="session_id cannot be empty"
        )
    if not request.message.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="message cannot be empty"
        )

    try:
        response_text, analytics = await process_agent_turn(
            session_id=request.session_id,
            user_message=request.message
        )
        return ChatResponse(
            session_id=request.session_id,
            response=response_text,
            analytics=analytics
        )
    except Exception as e:
        logger.error(f"Error processing chat turn: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"An error occurred while processing the request: {str(e)}"
        )

@app.post("/book-site-visit", response_model=BookingResponse, status_code=status.HTTP_200_OK)
async def book_site_visit_endpoint(request: BookingRequest):
    """
    Simulated backend endpoint for scheduling a physical site visit.
    """
    if not request.date.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="date cannot be empty"
        )
    if not request.time.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="time cannot be empty"
        )

    try:
        result = book_site_visit_internal(date=request.date, time=request.time)
        if result.get("success"):
            return BookingResponse(
                success=True,
                booking_id=result.get("booking_id")
            )
        else:
            return BookingResponse(
                success=False,
                error=result.get("error")
            )
    except Exception as e:
        logger.error(f"Error booking site visit: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Booking simulation failed: {str(e)}"
        )

# Serve Frontend static assets
frontend_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "frontend")
if os.path.exists(frontend_dir):
    # Mount files like style.css, script.js
    app.mount("/assets", StaticFiles(directory=frontend_dir), name="static")

    # Route root path to index.html
    @app.get("/")
    async def serve_frontend():
        index_path = os.path.join(frontend_dir, "index.html")
        if os.path.exists(index_path):
            return FileResponse(index_path)
        raise HTTPException(status_code=404, detail="index.html not found in frontend directory")
else:
    logger.warning("Frontend directory not found. Static file hosting bypassed.")
