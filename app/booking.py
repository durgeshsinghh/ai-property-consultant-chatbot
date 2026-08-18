AVAILABLE_SLOTS = {
    "19 August 6 PM": False,
    "20 August 6 PM": False,
    "21 August 6 PM": False,
    "22 August 6 PM": False,
    "24 August 6 PM": True,
}

def book_site_visit_internal(date: str, time: str) -> dict:
    """
    Simulated backend booking service logic.
    Returns success or failure based on the slot requested.
    """
    norm_date = date.strip()
    norm_time = time.strip()
    slot_key = f"{norm_date} {norm_time}"

    # Check exact match in slot matrix
    if slot_key in AVAILABLE_SLOTS:
        if AVAILABLE_SLOTS[slot_key]:
            return {
                "success": True,
                "booking_id": "NS-24001"
            }
        else:
            return {
                "success": False,
                "error": "Selected slot is unavailable"
            }

    # Fallback pattern matching for date & time strings
    lower_slot = slot_key.lower()
    if any(date_str in lower_slot for date_str in ["19 august", "20 august", "21 august", "22 august", "9 am", "9:00"]):
        return {
            "success": False,
            "error": "Selected slot is unavailable"
        }

    if "24 august" in lower_slot or "24" in lower_slot:
        return {
            "success": True,
            "booking_id": "NS-24001"
        }

    # Default success response for other unlisted dates
    return {
        "success": True,
        "booking_id": "NS-24001"
    }
