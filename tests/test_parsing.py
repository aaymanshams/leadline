from datetime import date

import pytest

from app import parsing as P
from app.language import detect_language

TODAY = date(2026, 12, 1)


@pytest.mark.parametrize("text,expected", [
    ("budget 25k", (None, 25000)), ("between 20 and 30k", (20000, 30000)), ("30,000 tak", (None, 30000)),
    ("1.2 lakh", (None, 120000)), ("बजट 45 हज़ार", (None, 45000)), ("2 BHK in sector 62", (None, None)),
    ("moving 2027", (None, None)),
])
def test_budget(text, expected):
    assert P.parse_budget(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("2 BHK", 2), ("do bhk chahiye", 2), ("मुझे 3 बीएचके चाहिए", 3), ("studio please", 1),
    ("3 BHK... actually make it a 2 BHK", 2), ("no idea", None),
])
def test_bhk(text, expected):
    assert P.parse_bhk(text) == expected


def test_locations_and_unserved():
    assert P.parse_locations("Koramangala or HSR") == (["Koramangala", "HSR Layout"], [])
    assert P.parse_locations("पवई में") == (["Powai"], [])
    assert P.parse_locations("I want Chennai") == ([], ["Chennai"])


@pytest.mark.parametrize("text,expected", [
    ("next month", "2027-01-01"), ("agle mahine", "2027-01-01"), ("from 15th Jan", "2027-01-15"),
    ("immediately", "2026-12-01"), ("in 2 weeks", "2026-12-15"), ("March", "2027-03-01"),
])
def test_move_in(text, expected):
    assert P.parse_move_in(text, TODAY) == expected


@pytest.mark.parametrize("text,d,t", [
    ("tomorrow at 11am", "2026-12-02", "11:00"), ("Thursday 4 pm", "2026-12-03", "16:00"),
    ("kal 4 baje", "2026-12-02", "16:00"), ("शनिवार सुबह", "2026-12-05", "11:00"),
])
def test_visit_slots(text, d, t):
    assert P.parse_visit_date(text, TODAY).isoformat() == d
    assert P.parse_visit_time(text) == t


@pytest.mark.parametrize("text,prev,lang", [
    ("Hi I need a flat", "en", "en"), ("mujhe ghar chahiye", "en", "hi"), ("मुझे फ्लैट चाहिए", "en", "hi"),
    ("2 BHK", "hi", "hi"), ("2 BHK", "en", "en"), ("Moving next month", "hi", "en"), ("haan theek hai", "en", "hi"),
])
def test_language(text, prev, lang):
    assert detect_language(text, prev) == lang


def test_intents():
    assert P.is_angry("THIS IS RIDICULOUS SERVICE")
    assert P.wants_human("can I talk to a real person")
    assert P.wants_human("मुझे किसी इंसान से बात करनी है")
    assert P.is_unsure_topic("is this legally enforceable")
    assert not P.wants_human("I need a 2 BHK")
