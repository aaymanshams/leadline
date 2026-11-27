"""Offline, rule-based stand-in for the LLM.

It speaks the same protocol as Claude (returns `text` / `tool_use` content blocks and is
driven by the same tool loop), so the whole pipeline - tools, RAG, CRM webhook, DB,
channels, QA scoring, load tests - can run for free and deterministically in CI.

It is NOT a measure of real agent quality: run the QA suite with LLM_MODE=claude for that.
"""
import json
import time
from datetime import date

from app import parsing as P
from app.config import get_settings
from app.language import detect_language
from app.llm.base import LLMResponse

ASK = {
    "budget": {"en": "What's your monthly budget for rent?",
               "hi": "आपका मासिक किराये का बजट कितना है?"},
    "location": {"en": "Which area or city are you looking in?",
                 "hi": "आप किस इलाके या शहर में घर ढूंढ रहे हैं?"},
    "move_in_date": {"en": "When are you planning to move in?",
                     "hi": "आप कब तक शिफ्ट होना चाहते हैं?"},
    "bhk": {"en": "How many bedrooms do you need: 1, 2 or 3 BHK?",
            "hi": "आपको कितने BHK चाहिए: 1, 2 या 3?"},
}
T = {
    "ack": {"en": "Got it.", "hi": "ठीक है।"},
    "handoff": {"en": "I'm connecting you to a member of our team who can help you right away.",
                "hi": "मैं आपको हमारी टीम के एक सदस्य से जोड़ रही हूँ, वे तुरंत आपकी मदद करेंगे।"},
    "offer_visit": {"en": "Would you like to book a site visit?", "hi": "क्या आप साइट विज़िट बुक करना चाहेंगे?"},
    "offtopic": {"en": "I can only help with rental homes, I'm afraid.",
                 "hi": "माफ़ कीजिए, मैं सिर्फ़ किराये के घर में मदद कर सकती हूँ।"},
    "need_date": {"en": "Which day and time would suit you for the visit? We do 10 am to 7 pm.",
                  "hi": "विज़िट के लिए कौन सा दिन और समय ठीक रहेगा? हम सुबह 10 से शाम 7 बजे तक विज़िट करवाते हैं।"},
    "need_time": {"en": "What time on that day? Anytime between 10 am and 7 pm.",
                  "hi": "उस दिन किस समय? सुबह 10 से शाम 7 बजे के बीच।"},
    "need_listing": {"en": "Which flat would you like to see?", "hi": "आप कौन सा फ़्लैट देखना चाहेंगे?"},
    "anything_else": {"en": "Is there anything else I can help you with?",
                      "hi": "क्या मैं आपकी और कोई मदद कर सकती हूँ?"},
}


def _t(key, lang):
    return T[key][lang]


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    return " ".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")


def _is_user_text(msg) -> bool:
    if msg["role"] != "user":
        return False
    c = msg["content"]
    return isinstance(c, str) or any(b.get("type") == "text" for b in c)


def _fmt_rent(n: int, lang: str) -> str:
    return f"{n:,} rupees a month" if lang == "en" else f"{n:,} रुपये महीना"


def _describe(l: dict, lang: str) -> str:
    if lang == "hi":
        return f"{l['locality']} में {l['bhk']} BHK ({l['furnishing']}), किराया {_fmt_rent(l['rent'], lang)} (आईडी {l['id']})"
    return f"a {l['bhk']} BHK {l['furnishing']} flat in {l['locality']} at {_fmt_rent(l['rent'], lang)} (id {l['id']})"


def _answer(topic: str, l: dict, lang: str) -> str:
    yes = lang == "en"
    name = f"{l['bhk']} BHK in {l['locality']} ({l['id']})" if yes else f"{l['locality']} वाले {l['bhk']} BHK ({l['id']})"
    if topic == "pets":
        return (f"Pets are {'allowed' if l['pets_allowed'] else 'not allowed'} at the {name}." if yes else
                f"{name} में पालतू जानवर {'रख सकते हैं' if l['pets_allowed'] else 'नहीं रख सकते'}।")
    if topic == "parking":
        return (f"The {name} {'has' if l['parking'] else 'does not have'} parking." if yes else
                f"{name} में पार्किंग {'है' if l['parking'] else 'नहीं है'}।")
    if topic == "deposit":
        return (f"The deposit for the {name} is {l['deposit']:,} rupees." if yes else
                f"{name} का डिपॉजिट {l['deposit']:,} रुपये है।")
    if topic == "furnishing":
        return f"The {name} is {l['furnishing']}." if yes else f"{name} {l['furnishing']} है।"
    if topic == "amenities":
        return (f"The {name} has {', '.join(l['amenities'])}." if yes else
                f"{name} में ये सुविधाएं हैं: {', '.join(l['amenities'])}।")
    if topic in ("maintenance", "lock_in"):
        return f"For the {name}: {l['description']}" if yes else f"{name}: {l['description']}"
    if topic == "available":
        return (f"The {name} is available from {l['available_from']}." if yes else
                f"{name} {l['available_from']} से उपलब्ध है।")
    if topic == "area":
        return f"The {name} is about {l['area_sqft']} square feet." if yes else f"{name} लगभग {l['area_sqft']} वर्ग फुट का है।"
    return (f"The rent for the {name} is {_fmt_rent(l['rent'], lang)}." if yes else
            f"{name} का किराया {_fmt_rent(l['rent'], lang)} है।")


class MockLLM:
    name = "mock"

    def __init__(self):
        self._n = 0

    # ------------------------------------------------------------------ protocol
    def complete(self, system, messages, tools, context) -> LLMResponse:
        delay = get_settings().mock_llm_latency_ms
        if delay:
            time.sleep(delay / 1000)
        st = self._state(messages, context)
        step = self._next_tool(st)
        if step:
            self._n += 1
            name, args = step
            block = {"type": "tool_use", "id": f"toolu_mock_{int(time.time()*1000)}_{self._n}", "name": name, "input": args}
            return LLMResponse(content=[block], stop_reason="tool_use", model="mock")
        return LLMResponse(content=[{"type": "text", "text": self._final_text(st)}], stop_reason="end_turn",
                           model="mock")

    # ------------------------------------------------------------------ state
    def _state(self, messages, context) -> dict:
        idx = max(i for i, m in enumerate(messages) if _is_user_text(m))
        user_text = _text_of(messages[idx]["content"])
        today: date = context["today"]
        lead = context["lead"]
        lang = detect_language(user_text, context.get("language", "en"))

        # Tool calls/results made so far in THIS turn
        done: dict[str, list] = {}
        pending = {}
        for m in messages[idx + 1:]:
            if isinstance(m["content"], str):
                continue
            for b in m["content"]:
                if b.get("type") == "tool_use":
                    pending[b["id"]] = (b["name"], b["input"])
                elif b.get("type") == "tool_result":
                    name, args = pending.get(b["tool_use_id"], ("?", {}))
                    raw = b["content"] if isinstance(b["content"], str) else _text_of(b["content"])
                    try:
                        res = json.loads(raw)
                    except ValueError:
                        res = {"error": raw}
                    done.setdefault(name, []).append((args, res, bool(b.get("is_error"))))

        # Listings shown earlier in the conversation (latest search wins) and prior searches
        shown: list[dict] = []
        searched_before = False
        pending_all = {}
        for m in messages[:idx]:
            if isinstance(m["content"], str):
                continue
            for b in m["content"]:
                if b.get("type") == "tool_use":
                    pending_all[b["id"]] = b["name"]
                elif b.get("type") == "tool_result" and pending_all.get(b["tool_use_id"]) == "search_listings":
                    searched_before = True
                    try:
                        res = json.loads(b["content"] if isinstance(b["content"], str) else _text_of(b["content"]))
                    except ValueError:
                        continue
                    found = res.get("results") or res.get("alternatives") or []
                    if found:
                        shown = found
        user_texts = [_text_of(m["content"]) for m in messages[: idx + 1] if _is_user_text(m)]
        # Slot memory for booking restarts after each successful booking
        last_booking_at = -1
        uses = {}
        for i, m in enumerate(messages[:idx]):
            if isinstance(m["content"], str):
                continue
            for b in m["content"]:
                if b.get("type") == "tool_use":
                    uses[b["id"]] = b["name"]
                elif (b.get("type") == "tool_result" and uses.get(b["tool_use_id"]) == "book_visit"
                      and not b.get("is_error")):
                    last_booking_at = i
        user_texts_since_booking = [_text_of(m["content"]) for i, m in enumerate(messages[: idx + 1])
                                    if _is_user_text(m) and i > last_booking_at]
        prev_assistant = ""
        for m in reversed(messages[:idx]):
            if m["role"] == "assistant" and _text_of(m["content"]).strip():
                prev_assistant = _text_of(m["content"])
                break
        return dict(text=user_text, lang=lang, today=today, lead=lead, done=done, shown=shown,
                    searched_before=searched_before, user_texts=user_texts,
                    user_texts_since_booking=user_texts_since_booking, prev_assistant=prev_assistant)

    @staticmethod
    def _claim_check(text: str) -> bool:
        return any(w in text.lower() for w in ["right?", "isn't it", "correct?", "hai na", "है ना", "na?"])

    def _topics(self, st) -> list[str]:
        topics = P.question_topics(st["text"])
        if self._claim_check(st["text"]) and "rent" not in topics:
            topics.append("rent")  # "it's just 15k, right?" -> verify against the data
        return topics

    def _extract(self, st) -> dict:
        text, lead, today = st["text"], st["lead"], st["today"]
        fields = {}
        claim_check = self._claim_check(text)
        booking = self._booking_intent(st)
        if not claim_check and not booking:
            lo, hi = P.parse_budget(text)
            if hi and hi != lead.get("budget_max"):
                fields["budget_max"] = hi
            if lo and lo != lead.get("budget_min"):
                fields["budget_min"] = lo
        bhk = P.parse_bhk(text)
        if bhk and bhk != lead.get("bhk") and not claim_check and not booking:
            fields["bhk"] = bhk
        served, _ = P.parse_locations(text)
        if served and not booking and not claim_check and sorted(served) != sorted(lead.get("locations") or []):
            fields["locations"] = served
        if not booking:
            mi = P.parse_move_in(text, today)
            if mi and mi != lead.get("move_in_date"):
                fields["move_in_date"] = mi
        name = P.parse_name(text)
        if name and name != lead.get("name"):
            fields["name"] = name
        return fields

    def _booking_intent(self, st) -> bool:
        text = st["text"]
        if (P.question_topics(text) or self._claim_check(text)) and not P._has(text, ["book", "schedule", "appointment", "बुक"]):
            return False  # "is parking available in the first one?" is a question, not a booking
        if P.wants_booking(text):
            return True
        asked = any(w in st["prev_assistant"].lower() for w in ["visit", "विज़िट", "which day", "what time", "other time", "कौन सा दिन", "किस समय", "और समय", "which flat"])
        has_slot = P.parse_visit_time(text) or P.parse_listing_ref(text, [l["id"] for l in st["shown"]])
        if asked and (has_slot or (P.parse_visit_date(text, st["today"]) and "move" not in text.lower())):
            return True
        gives_details = any(P.parse_budget(text)) or P.parse_bhk(text) or P.parse_locations(text)[0] \
            or P.parse_move_in(text, st["today"])
        return asked and not gives_details and P._has(
            text, ["yes", "sure", "ok", "okay", "haan", "हाँ", "हां", "ji", "जी", "please"])

    def _booking_slots(self, st) -> tuple[str | None, str | None, str | None]:
        shown_ids = [l["id"] for l in st["shown"]]
        listing = date_ = time_ = None
        for t in reversed(st["user_texts_since_booking"][-4:]):
            listing = listing or P.parse_listing_ref(t, shown_ids)
            d = P.parse_visit_date(t, st["today"])
            date_ = date_ or (d.isoformat() if d else None)
            time_ = time_ or P.parse_visit_time(t)
        if not listing and shown_ids:
            listing = shown_ids[0]
        return listing, date_, time_

    def _filters(self, lead) -> dict:
        f = {"locations": lead.get("locations") or [], "budget_max": lead.get("budget_max"), "bhk": lead.get("bhk")}
        if lead.get("budget_min"):
            f["budget_min"] = lead["budget_min"]
        return {k: v for k, v in f.items() if v}

    # ------------------------------------------------------------------ policy
    def _next_tool(self, st):
        text, done, lead = st["text"], st["done"], st["lead"]

        if P.is_angry(text) or P.wants_human(text) or P.is_unsure_topic(text):
            if "escalate_to_human" not in done:
                reason = ("caller_angry" if P.is_angry(text) else
                          "caller_requested" if P.wants_human(text) else "agent_unsure")
                return "escalate_to_human", {"reason": reason, "summary": f"Caller said: {text[:200]}"}
            return None
        if "escalate_to_human" in done:
            return None

        fields = self._extract(st)
        if fields and "update_crm" not in done:
            return "update_crm", fields

        served, unserved = P.parse_locations(text)
        if unserved and not served and "search_listings" not in done:
            return "search_listings", {"locations": unserved}

        if self._booking_intent(st):
            listing, d, t = self._booking_slots(st)
            if not st["shown"] and lead.get("qualified") and "search_listings" not in done:
                return "search_listings", self._filters(lead)
            if listing and d and t and "book_visit" not in done:
                args = {"listing_id": listing, "date": d, "time": t}
                if lead.get("name"):
                    args["name"] = lead["name"]
                return "book_visit", args
            return None

        topics = self._topics(st)
        shown_ids = [l["id"] for l in st["shown"]]
        if topics and not P.parse_listing_ref(text, shown_ids) and "search_listings" not in done:
            return "search_listings", {**self._filters(lead), "query": text, "limit": 3}

        if lead.get("qualified") and "search_listings" not in done:
            changed = "update_crm" in done and any(
                k in a for a, _, _ in done["update_crm"] for k in ("locations", "budget_max", "budget_min", "bhk"))
            if changed or not st["searched_before"] or ("update_crm" in done and not st["shown"]):
                return "search_listings", self._filters(lead)
        return None

    def _final_text(self, st) -> str:
        lang, done, lead, text = st["lang"], st["done"], st["lead"], st["text"]
        if "escalate_to_human" in done:
            return _t("handoff", lang)

        parts = []
        if P.is_off_topic(text):
            parts.append(_t("offtopic", lang))

        if "book_visit" in done:
            args, res, err = done["book_visit"][-1]
            if err:
                msg = res.get("error", "")
                parts.append(f"Sorry, I couldn't book that: {msg} Which other time works for you?" if lang == "en"
                             else f"माफ़ कीजिए, यह बुक नहीं हो पाया: {msg} कोई और समय बताइए?")
            else:
                parts.append(
                    f"Done! Your visit to {res['title']} is booked for {res['date']} at {res['time']}. "
                    f"Confirmation number {res['confirmation_id']}." if lang == "en" else
                    f"हो गया! {res['locality']} वाले फ़्लैट की विज़िट {res['date']} को {res['time']} बजे बुक है। "
                    f"कन्फ़र्मेशन नंबर {res['confirmation_id']}।")
                parts.append(_t("anything_else", lang))
            return " ".join(parts)

        if self._booking_intent(st) and "search_listings" not in done:
            listing, d, t = self._booking_slots(st)
            if not listing:
                missing = lead.get("missing_fields") or []
                parts.append(ASK[missing[0]][lang] if missing else _t("need_listing", lang))
            elif not d:
                parts.append(_t("need_date", lang))
            else:
                parts.append(_t("need_time", lang))
            return " ".join(parts)

        topics = self._topics(st)
        shown_ids = [l["id"] for l in st["shown"]]
        ref = P.parse_listing_ref(text, shown_ids)
        if topics and ref:
            l = next((x for x in st["shown"] if x["id"] == ref), None)
            if l:
                parts.extend(_answer(tp, l, lang) for tp in topics[:2])
                parts.append(_t("offer_visit", lang))
                return " ".join(parts)

        if "search_listings" in done:
            args, res, err = done["search_listings"][-1]
            results, alts, note = res.get("results") or [], res.get("alternatives") or [], res.get("note")
            if topics and (results or alts):
                l = (results or alts)[0]
                parts.extend(_answer(tp, l, lang) for tp in topics[:2])
                parts.append(_t("offer_visit", lang))
            elif results:
                if "update_crm" in done:
                    parts.append(_t("ack", lang))
                n = len(results)
                if lang == "en":
                    parts.append(f"I found {n} option{'s' if n > 1 else ''}. The best match is {_describe(results[0], lang)}.")
                    if n > 1:
                        parts.append(f"There's also {_describe(results[1], lang)}.")
                else:
                    parts.append(f"मुझे {n} विकल्प मिले। सबसे अच्छा: {_describe(results[0], lang)}।")
                    if n > 1:
                        parts.append(f"दूसरा: {_describe(results[1], lang)}।")
                parts.append(_t("offer_visit", lang))
            elif alts:
                parts.append(("I couldn't find an exact match. " if lang == "en" else "बिल्कुल सही मैच नहीं मिला। ")
                             + (f"Closest option: {_describe(alts[0], lang)}." if lang == "en"
                                else f"सबसे नज़दीकी विकल्प: {_describe(alts[0], lang)}।"))
                parts.append(_t("offer_visit", lang))
            else:
                parts.append(note if lang == "en" else
                             "माफ़ कीजिए, वहाँ हमारे पास कोई लिस्टिंग नहीं है। हम बेंगलुरु, मुंबई, गुरुग्राम, नोएडा और पुणे में घर दिलाते हैं।")
                parts.append(ASK["location"][lang])
            return " ".join(parts)

        missing = lead.get("missing_fields") or []
        if "update_crm" in done:
            parts.append(_t("ack", lang))
        if missing:
            parts.append(ASK[missing[0]][lang])
        elif st["shown"]:
            parts.append(_t("offer_visit", lang))
        else:
            parts.append(_t("anything_else", lang))
        return " ".join(parts)
