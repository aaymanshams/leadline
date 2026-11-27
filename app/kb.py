"""Property-listings knowledge base: seed data generation + location aliases.

Listings are synthetic but realistic (Indian rental market, monthly rent in INR).
"""
import random
from datetime import date, timedelta

# canonical locality -> (city, aliases incl. Hindi/Devanagari spellings)
LOCALITIES: dict[str, tuple[str, list[str]]] = {
    "Koramangala": ("Bengaluru", ["koramangala", "कोरमंगला"]),
    "Indiranagar": ("Bengaluru", ["indiranagar", "indira nagar", "इंदिरानगर", "इंदिरा नगर"]),
    "Whitefield": ("Bengaluru", ["whitefield", "white field", "व्हाइटफील्ड", "वाइटफील्ड"]),
    "HSR Layout": ("Bengaluru", ["hsr layout", "hsr", "एचएसआर"]),
    "Electronic City": ("Bengaluru", ["electronic city", "e city", "इलेक्ट्रॉनिक सिटी"]),
    "Andheri West": ("Mumbai", ["andheri west", "andheri", "अंधेरी"]),
    "Powai": ("Mumbai", ["powai", "पवई"]),
    "Bandra West": ("Mumbai", ["bandra west", "bandra", "बांद्रा"]),
    "Thane West": ("Mumbai", ["thane west", "thane", "ठाणे"]),
    "DLF Phase 2": ("Gurugram", ["dlf phase 2", "dlf", "डीएलएफ"]),
    "Sohna Road": ("Gurugram", ["sohna road", "sohna", "सोहना"]),
    "Sector 62": ("Noida", ["sector 62", "noida", "नोएडा", "सेक्टर 62"]),
    "Hinjewadi": ("Pune", ["hinjewadi", "hinjawadi", "हिंजवडी", "हिंजेवाड़ी"]),
    "Baner": ("Pune", ["baner", "बानेर"]),
}

CITIES = {
    "Bengaluru": ["bengaluru", "bangalore", "बेंगलुरु", "बैंगलोर"],
    "Mumbai": ["mumbai", "bombay", "मुंबई"],
    "Gurugram": ["gurugram", "gurgaon", "गुरुग्राम", "गुड़गांव"],
    "Noida": ["noida", "नोएडा"],
    "Pune": ["pune", "पुणे"],
}

# Places people commonly ask about that we do NOT serve (used for "wrong info" handling).
UNSERVED = ["chennai", "kolkata", "hyderabad", "jaipur", "marine drive", "चेन्नई", "कोलकाता", "हैदराबाद"]

BASE_RENT = {  # per-BHK base rent by locality, INR/month
    "Koramangala": 32000, "Indiranagar": 34000, "Whitefield": 22000, "HSR Layout": 28000,
    "Electronic City": 16000, "Andheri West": 42000, "Powai": 40000, "Bandra West": 60000,
    "Thane West": 22000, "DLF Phase 2": 30000, "Sohna Road": 20000, "Sector 62": 16000,
    "Hinjewadi": 17000, "Baner": 22000,
}

AMENITIES = ["gym", "swimming pool", "power backup", "lift", "24x7 security", "clubhouse",
             "children's play area", "gated society", "metro nearby", "covered parking"]
HIGHLIGHTS = [
    "walking distance to the metro station", "close to the main IT parks", "quiet tree-lined lane",
    "corner unit with cross ventilation", "newly renovated kitchen", "east-facing balcony",
    "near schools and a hospital", "five minutes from the market", "great natural light",
    "society allows bachelors", "family-only society", "lake view from the living room",
]


def normalize_location(text: str) -> str | None:
    """Map free text (English/Hindi) to a canonical locality or city name."""
    t = text.lower().strip()
    best = None
    for loc, (_, aliases) in LOCALITIES.items():
        for a in aliases:
            if a in t and (best is None or len(a) > best[1]):
                best = (loc, len(a))
    if best:
        return best[0]
    for city, aliases in CITIES.items():
        if any(a in t for a in aliases):
            return city
    return None


def city_of(location: str) -> str | None:
    if location in LOCALITIES:
        return LOCALITIES[location][0]
    if location in CITIES:
        return location
    return None


def generate_listings(seed: int = 42, today: date | None = None) -> list[dict]:
    rng = random.Random(seed)
    today = today or date.today()
    out = []
    n = 0
    for loc, (city, _) in LOCALITIES.items():
        for _ in range(3):
            n += 1
            bhk = rng.choice([1, 2, 2, 3, 3, 4])
            furnishing = rng.choice(["fully furnished", "semi-furnished", "unfurnished"])
            mult = {1: 0.6, 2: 1.0, 3: 1.45, 4: 2.0}[bhk]
            furn_mult = {"fully furnished": 1.15, "semi-furnished": 1.0, "unfurnished": 0.9}[furnishing]
            rent = int(round(BASE_RENT[loc] * mult * furn_mult * rng.uniform(0.9, 1.1), -3))
            pets = rng.random() < 0.45
            parking = rng.random() < 0.7
            amen = sorted(rng.sample(AMENITIES, rng.randint(2, 5)))
            hl = rng.sample(HIGHLIGHTS, 2)
            out.append({
                "id": f"L{n:03d}",
                "title": f"{bhk} BHK {furnishing} apartment in {loc}",
                "city": city,
                "locality": loc,
                "bhk": bhk,
                "rent": rent,
                "deposit": rent * rng.choice([2, 3, 3, 6]) if city != "Bengaluru" else rent * rng.choice([5, 6, 10]),
                "furnishing": furnishing,
                "area_sqft": int(bhk * rng.randint(420, 620)),
                "available_from": today + timedelta(days=rng.choice([0, 7, 15, 30, 45, 60])),
                "pets_allowed": pets,
                "parking": parking,
                "amenities": amen,
                "description": f"{hl[0].capitalize()}, {hl[1]}. Lock-in period {rng.choice([6, 11])} months; "
                               f"maintenance {'included' if rng.random() < 0.5 else 'extra (about 2,500/month)'}.",
            })
    return out
