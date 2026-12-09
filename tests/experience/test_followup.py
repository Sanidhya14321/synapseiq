"""Short follow-ups become full questions from the last answered one; standalone questions are left alone."""
from agent.followup import expand

H = [{"question": "Total revenue by billing country", "status": "success", "tool": "query_invoice"}]


def test_followups_expand():
    assert expand("only Brazil", H) == "Total revenue by billing country for Brazil"
    assert expand("by year instead", H) == "Total revenue by year"
    assert expand("break it down by city", H) == "Total revenue by city"
    assert expand("top 5", H) == "Top 5 total revenue by billing country"
    assert expand("what about Canada?", H) == "Total revenue by billing country for Canada"


def test_standalone_and_no_history():
    assert expand("Revenue by genre", H) is None
    assert expand("only Brazil", []) is None
    assert expand("only Brazil", [{"question": "x", "status": "clarification"}]) is None
