from app.booking import book_site_visit_internal

def test_booking_success():
    """
    Test that a valid slot (e.g., Sunday 11 AM) succeeds and returns a valid booking ID.
    """
    res = book_site_visit_internal(date="Sunday", time="11 AM")
    assert res["success"] is True
    assert "booking_id" in res
    assert res["booking_id"].startswith("NS-")

def test_booking_failure_9am():
    """
    Test that the 9 AM slot fails as expected to simulate the backend failure scenario.
    """
    res = book_site_visit_internal(date="Sunday", time="9 AM")
    assert res["success"] is False
    assert "error" in res
    assert "unavailable" in res["error"].lower()

def test_booking_failure_9am_alternative_format():
    """
    Test that the 9:00 AM slot also triggers the failure pathway.
    """
    res = book_site_visit_internal(date="Saturday", time="9:00 AM")
    assert res["success"] is False
    assert "error" in res
