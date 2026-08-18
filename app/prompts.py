import os
import logging

logger = logging.getLogger("prompts")

def load_system_prompt() -> str:
    """
    Loads the system prompt from prompts/system_prompt.txt.
    Provides a default fallback if the file is missing.
    """
    possible_paths = [
        os.path.join(os.getcwd(), "prompts", "system_prompt.txt"),
        os.path.join(os.path.dirname(os.path.dirname(__file__)), "prompts", "system_prompt.txt"),
        "prompts/system_prompt.txt"
    ]
    
    for path in possible_paths:
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    content = f.read().strip()
                    if content:
                        logger.info(f"Loaded system prompt from {path}")
                        return content
            except Exception as e:
                logger.error(f"Error reading system prompt from {path}: {e}")
                
    logger.warning("System prompt file not found. Using minimal fallback.")
    return "You are an AI sales agent for Northstar Homes' project Northstar One in Gurugram Sector 79. Adapt to English/Hindi/Hinglish. Respond in JSON with keys: response, booking_request, analytics."
