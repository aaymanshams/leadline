"""English / Hindi (incl. romanized Hinglish) detection, per utterance."""
import re

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_LATIN = re.compile(r"[A-Za-z]")
# Common romanized-Hindi function words. Two or more hits => Hinglish.
_HINGLISH = {
    "hai", "hain", "nahi", "nahin", "chahiye", "mujhe", "mera", "meri", "mere", "kya", "kab", "kitna",
    "kitne", "ghar", "aap", "aapka", "haan", "han", "theek", "thik", "accha", "acha", "bhai", "ji", "hoon",
    "hun", "se", "tak", "wala", "wali", "kal", "parso", "baje", "batao", "bataiye", "dikhao", "lena",
    "chahte", "chahta", "chahti", "karna", "karo", "kijiye", "abhi", "turant", "agle", "mahine", "hazaar",
    "hazar", "naam", "matlab", "lekin", "aur", "bhi", "koi", "mein", "kaise", "kahan", "yaar", "dekhna",
    "sakta", "sakti", "sakte", "bahut", "bakwas", "insaan", "baat", "ho", "gaya", "rahe", "raha",
}


def detect_language(text: str, previous: str = "en") -> str:
    """Return "hi" or "en". Neutral input (numbers, "ok", "2 BHK") keeps the previous language."""
    if not text or not text.strip():
        return previous
    dev = len(_DEVANAGARI.findall(text))
    lat = len(_LATIN.findall(text))
    if dev and dev >= lat * 0.3:
        return "hi"
    words = re.findall(r"[a-z]+", text.lower())
    hits = sum(1 for w in words if w in _HINGLISH)
    if hits >= 2 or (hits == 1 and len(words) <= 3 and words and words[0] in _HINGLISH and words[0] not in {"se", "ho", "ji"}):
        return "hi"
    english_words = [w for w in words if len(w) > 2 and w not in {"bhk", "rent", "lakh"}]
    if len(english_words) >= 2 or (len(english_words) == 1 and not re.search(r"\d", text)):
        return "en"
    return previous


TWILIO_LANG = {"en": "en-IN", "hi": "hi-IN"}
