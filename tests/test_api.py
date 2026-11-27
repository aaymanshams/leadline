import xml.etree.ElementTree as ET


def test_chat_flow_and_session(client):
    r = client.post("/chat", json={"message": "I need a 2 BHK in Whitefield, 30k, moving next month"}).json()
    assert r["qualified"] and "update_crm" in [c["name"] for c in r["tool_calls"]]
    sid = r["session_id"]
    r2 = client.post("/chat", json={"session_id": sid, "message": "Can I talk to a real person?"}).json()
    assert r2["escalated"]
    s = client.get(f"/sessions/{sid}").json()
    assert len(s["turns"]) == 2 and s["lead"]["escalation_reason"] == "caller_requested"
    assert client.post("/chat", json={"session_id": "nope", "message": "hi"}).status_code == 404


def test_whatsapp_twiml(client):
    r = client.post("/whatsapp/incoming", data={"From": "whatsapp:+919811111111", "Body": "mujhe Baner mein 2 bhk chahiye"})
    assert r.status_code == 200
    msg = ET.fromstring(r.text).find("Message").text
    assert any("ऀ" <= ch <= "ॿ" for ch in msg)  # replied in Hindi
    r = client.post("/whatsapp/incoming", data={"From": "whatsapp:+919811111111", "Body": "budget 30k"})
    assert "Message" in r.text


def test_voice_flow(client):
    call = {"CallSid": "CA_test_1", "From": "+919822222222"}
    r = client.post("/voice/incoming", data=call)
    root = ET.fromstring(r.text)
    g = root.find("Gather")
    assert g.get("input") == "speech" and g.get("language") == "en-IN" and g.find("Say") is not None

    r = client.post("/voice/gather", data={**call, "SpeechResult": "मुझे पवई में 2 बीएचके चाहिए", "Confidence": "0.9"})
    g = ET.fromstring(r.text).find("Gather")
    assert g.get("language") == "hi-IN"  # switched recogniser + voice to Hindi

    r = client.post("/voice/gather", data={**call, "SpeechResult": "", "Confidence": ""})
    assert ET.fromstring(r.text).find("Gather") is not None  # silence -> reprompt

    r = client.post("/voice/gather", data={**call, "SpeechResult": "I want to talk to a manager", "Confidence": "0.95"})
    root = ET.fromstring(r.text)
    assert root.find("Dial").text == "+911234567890"  # transferred to a human


def test_voice_silence_hangs_up(client):
    call = {"CallSid": "CA_test_2", "From": "+919833333333"}
    client.post("/voice/incoming", data=call)
    for _ in range(2):
        client.post("/voice/gather", data={**call, "SpeechResult": ""})
    r = client.post("/voice/gather", data={**call, "SpeechResult": ""})
    assert ET.fromstring(r.text).find("Hangup") is not None


def test_metrics_and_dashboard(client):
    client.post("/chat", json={"message": "2 BHK in Baner 30k January"})
    m = client.get("/api/metrics").json()
    assert m["calls_handled"] >= 1 and 0 <= m["qualification_rate"] <= 1
    assert m["latency_ms"]["total_ms"]["p50"] is not None
    assert client.get("/api/metrics", params={"channel": "voice"}).json()["channel"] == "voice"
    assert "LeadLine" in client.get("/dashboard").text
