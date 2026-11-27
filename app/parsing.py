"""Deterministic extractors for lead details, dates and intents (English + Hindi).

Used by the offline mock LLM, and as hints for speech handling. The real agent
(Claude) does its own understanding; these do not gate it.
"""
import re
from datetime import date, timedelta

from app.kb import UNSERVED, normalize_location

MONTHS = {
    "jan": 1, "january": 1, "जनवरी": 1, "feb": 2, "february": 2, "फरवरी": 2, "mar": 3, "march": 3, "मार्च": 3,
    "apr": 4, "april": 4, "अप्रैल": 4, "may": 5, "मई": 5, "jun": 6, "june": 6, "जून": 6,
    "jul": 7, "july": 7, "जुलाई": 7, "aug": 8, "august": 8, "अगस्त": 8, "sep": 9, "sept": 9,
    "september": 9, "सितंबर": 9, "सितम्बर": 9, "oct": 10, "october": 10, "अक्टूबर": 10,
    "nov": 11, "november": 11, "नवंबर": 11, "नवम्बर": 11, "dec": 12, "december": 12, "दिसंबर": 12, "दिसम्बर": 12,
}
WEEKDAYS = {
    "monday": 0, "somvar": 0, "सोमवार": 0, "tuesday": 1, "mangalvar": 1, "मंगलवार": 1,
    "wednesday": 2, "budhvar": 2, "बुधवार": 2, "thursday": 3, "guruvar": 3, "गुरुवार": 3,
    "friday": 4, "shukravar": 4, "शुक्रवार": 4, "saturday": 5, "shanivar": 5, "शनिवार": 5,
    "sunday": 6, "ravivar": 6, "रविवार": 6,
}
NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "ek": 1, "do": 2, "teen": 3, "char": 4,
             "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "single": 1, "double": 2}

_MONTH_RE = "|".join(sorted(MONTHS, key=len, reverse=True))


def _clean(text: str) -> str:
    return re.sub(r"(?<=\d),(?=\d{2,3}\b)", "", text.lower())


def _has(text: str, words) -> bool:
    t = text.lower()
    for w in words:
        if re.search(r"[ऀ-ॿ]", w):
            if w in t:
                return True
        elif re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", t):
            return True
    return False


# ---------------------------------------------------------------- lead fields
def parse_budget(text: str) -> tuple[int | None, int | None]:
    t = _clean(text)
    unit = r"(k|thousand|hazaa?r|हज़ार|हजार|lakh|lac|लाख)"

    def scale(num: str, u: str | None) -> int:
        v = float(num)
        if u and u.startswith(("l", "ला")):
            return int(v * 100000)
        if u:
            return int(v * 1000)
        return int(v)

    m = re.search(rf"(\d+(?:\.\d+)?)\s*{unit}?\s*(?:-|to|and|se|से)\s*(\d+(?:\.\d+)?)\s*{unit}", t)
    if m:
        u2 = m.group(4)
        lo = scale(m.group(1), m.group(2) or u2)
        hi = scale(m.group(3), u2)
        if 3000 <= lo <= hi <= 2000000:
            return lo, hi
    m = re.search(rf"(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)\s*{unit}(?![a-z])", t)
    if m:
        v = scale(m.group(1), m.group(2))
        if 3000 <= v <= 2000000:
            return None, v
    m = re.search(r"(?:₹|rs\.?\s*|inr\s*)?(?<![\w-])(\d{4,7})(?!\s*(?:sq|sqft|square))\b", t)
    if m and not re.search(r"\b(19|20)\d{2}\b", m.group(0)):
        v = int(m.group(1))
        if 5000 <= v <= 2000000:
            return None, v
    return None, None


def parse_bhk(text: str) -> int | None:
    t = text.lower()
    if re.search(r"\b(1\s*rk|studio)\b", t):
        return 1
    found = re.findall(r"(\d)\s*-?\s*(?:bhk|b\.h\.k|bed\s?rooms?|bedroom|बीएचके|बेडरूम)", t)
    if found:
        return int(found[-1])  # last mention wins ("3 BHK... actually 2 BHK")
    m = re.search(r"(\S+)\s*-?\s*(?:bhk|b\.h\.k|bed\s?rooms?|बीएचके|बेडरूम)", t)
    if m and m.group(1) in NUM_WORDS:
        return NUM_WORDS[m.group(1)]
    return None


def parse_locations(text: str) -> tuple[list[str], list[str]]:
    """Return (served canonical locations, unserved places mentioned)."""
    served, unserved = [], []
    t = text.lower()
    for chunk in re.split(r",|\bor\b|\band\b|\bya\b|या|और", t):
        loc = normalize_location(chunk)
        if loc and loc not in served:
            served.append(loc)
    for u in UNSERVED:
        if u in t:
            unserved.append(u.title())
    return served, unserved


def _next_month_start(today: date, month: int, day: int = 1) -> date:
    year = today.year if (month, day) >= (today.month, today.day) else today.year + 1
    try:
        return date(year, month, day)
    except ValueError:
        return date(year, month, 1)


def parse_calendar_date(text: str, today: date) -> date | None:
    t = text.lower()
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", t)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(rf"(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:of\s+)?({_MONTH_RE})(?![a-z])", t)
    if m:
        return _next_month_start(today, MONTHS[m.group(2)], int(m.group(1)))
    m = re.search(rf"(?<![a-z])({_MONTH_RE})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", t)
    if m:
        return _next_month_start(today, MONTHS[m.group(1)], int(m.group(2)))
    m = re.search(rf"(?<![a-z])({_MONTH_RE})(?![a-z])", t)
    if m and not (m.group(1) == "may" and not re.search(r"\b(in|from|by|of|mid|end|early|late|start)\s+may\b", t)):
        return _next_month_start(today, MONTHS[m.group(1)], 1)
    return None


def parse_move_in(text: str, today: date) -> str | None:
    t = text.lower()
    if _has(t, ["immediately", "asap", "right away", "turant", "तुरंत", "abhi", "अभी", "as soon as possible"]):
        return today.isoformat()
    if _has(t, ["next week", "agle hafte", "अगले हफ्ते", "अगले सप्ताह"]):
        return (today + timedelta(days=7)).isoformat()
    if _has(t, ["next month", "agle mahine", "अगले महीने", "agle month"]):
        nm = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
        return nm.isoformat()
    m = re.search(r"in\s+(\d+)\s+(day|week|month)s?", t)
    if m:
        n = int(m.group(1))
        days = {"day": 1, "week": 7, "month": 30}[m.group(2)] * n
        return (today + timedelta(days=days)).isoformat()
    d = parse_calendar_date(t, today)
    return d.isoformat() if d else None


def parse_name(text: str) -> str | None:
    m = re.search(r"(?:my name is|this is|i am|i'm|mera naam|मेरा नाम)\s+([A-Za-zऀ-ॿ]+)", text, re.I)
    if not m:
        return None
    name = m.group(1)
    if name.lower() in {"looking", "searching", "interested", "not", "very", "a", "an", "the", "moving",
                        "calling", "fine", "ok", "okay", "planning", "still", "really", "so"}:
        return None
    return name.capitalize() if name.isascii() else name


# ---------------------------------------------------------------- visit booking
def parse_visit_date(text: str, today: date) -> date | None:
    t = text.lower()
    if _has(t, ["day after tomorrow", "parso", "परसों"]):
        return today + timedelta(days=2)
    if _has(t, ["tomorrow", "kal", "कल"]):
        return today + timedelta(days=1)
    if _has(t, ["today", "aaj", "आज"]):
        return today
    if _has(t, ["this weekend", "weekend"]):
        return today + timedelta(days=(5 - today.weekday()) % 7 or 7)
    for w, wd in WEEKDAYS.items():
        if _has(t, [w]):
            return today + timedelta(days=(wd - today.weekday()) % 7 or 7)
    return parse_calendar_date(t, today)


def parse_visit_time(text: str) -> str | None:
    t = text.lower()
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.|baje|बजे|o'?clock)", t)
    if m:
        h, mi, suf = int(m.group(1)), int(m.group(2) or 0), m.group(3)
        if suf.startswith("p") and h < 12:
            h += 12
        elif suf.startswith("a") and h == 12:
            h = 0
        elif not suf.startswith(("a", "p")) and h < 8:
            h += 12
        return f"{h:02d}:{mi:02d}"
    if _has(t, ["morning", "subah", "सुबह"]):
        return "11:00"
    if _has(t, ["afternoon", "dopahar", "दोपहर"]):
        return "14:00"
    if _has(t, ["evening", "shaam", "शाम"]):
        return "17:00"
    return None


def parse_listing_ref(text: str, shown_ids: list[str]) -> str | None:
    t = text.lower()
    m = re.search(r"\bl\s?-?(\d{3})\b", t)
    if m:
        return f"L{m.group(1)}"
    ordinals = [(["first", "1st", "pehla", "pehle", "पहला", "पहले", "पहली"], 0),
                (["second", "2nd", "dusra", "doosra", "दूसरा", "दूसरे", "दूसरी"], 1),
                (["third", "3rd", "teesra", "तीसरा", "तीसरे"], 2)]
    for words, i in ordinals:
        if _has(t, words) and i < len(shown_ids):
            return shown_ids[i]
    return None


# ---------------------------------------------------------------- intents
ANGRY = ["stupid", "useless", "idiot", "worst", "angry", "frustrated", "fed up", "waste of time", "ridiculous",
         "pathetic", "nonsense", "bakwas", "बकवास", "bekaar", "बेकार", "pagal", "पागल", "गुस्सा", "gussa",
         "shut up", "hopeless", "terrible service", "बेवकूफ", "bewakoof"]
HUMAN = ["human", "real person", "speak to someone", "talk to someone", "speak to a person", "talk to a person",
         "manager", "representative", "customer care", "an agent", "real agent", "human agent", "insaan",
         "इंसान", "kisi se baat", "किसी से बात", "असली व्यक्ति", "agent se baat", "एजेंट से बात", "operator"]
UNSURE = ["legal", "legally", "enforceable", "lawyer", "court", "lawsuit", "negotiate", "negotiation", "discount", "reduce the rent",
          "brokerage refund", "complaint", "police verification", "tax", "gst", "loan", "emi",
          "वकील", "कानूनी", "मोलभाव", "डिस्काउंट", "शिकायत", "kam kar", "कम कर"]
OFF_TOPIC = ["weather", "cricket", "joke", "movie", "politics", "election", "stock", "recipe", "football",
             "who won", "song", "मौसम", "क्रिकेट", "चुटकुला", "फिल्म", "mausam", "capital of"]
BOOKING = ["book", "visit", "schedule", "site visit", "see the flat", "see it", "see the place", "dekhna",
           "dekhne", "देखना", "देखने", "विजिट", "बुक", "appointment"]
QUESTION = {
    "pets": ["pet", "pets", "dog", "cat", "पालतू", "kutta", "कुत्ता"],
    "parking": ["parking", "car", "bike", "पार्किंग"],
    "deposit": ["deposit", "advance", "डिपॉजिट", "जमा", "security amount"],
    "furnishing": ["furnished", "furnishing", "furniture", "फर्निश", "फर्नीचर"],
    "amenities": ["amenities", "gym", "pool", "lift", "security", "clubhouse", "सुविधा", "सुविधाएं"],
    "maintenance": ["maintenance", "मेंटेनेंस"],
    "lock_in": ["lock-in", "lock in", "lockin", "लॉक-इन", "लॉक इन"],
    "available": ["available from", "availability", "when can i move", "kab se", "कब से"],
    "rent": ["rent", "price", "cost", "kitna", "कितना", "किराया", "kiraya"],
    "area": ["sqft", "square feet", "area", "size", "बड़ा"],
}


def is_angry(text: str) -> bool:
    letters = [c for c in text if c.isalpha() and c.isascii()]
    shouting = len(letters) > 12 and sum(c.isupper() for c in letters) / len(letters) > 0.8
    return shouting or _has(text, ANGRY) or "!!!" in text


def wants_human(text: str) -> bool:
    return _has(text, HUMAN)


def is_unsure_topic(text: str) -> bool:
    return _has(text, UNSURE)


def is_off_topic(text: str) -> bool:
    return _has(text, OFF_TOPIC)


def wants_booking(text: str) -> bool:
    return _has(text, BOOKING)


def question_topics(text: str) -> list[str]:
    return [k for k, words in QUESTION.items() if _has(text, words)]
