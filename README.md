# LeadLine

A voice and WhatsApp AI agent that qualifies real-estate rental leads in **English and Hindi**. It greets the caller and captures budget, location, move-in date and BHK. It answers questions from a property-listings knowledge base (RAG), books site visits, pushes every lead to a CRM, and hands off to a human when the caller is angry, asks for a person, or the agent is unsure.

**Stack:** Python 3.12 · FastAPI · Claude (Anthropic Messages API, tool use) · Twilio Voice and WhatsApp sandbox · PostgreSQL + pgvector · Docker · Locust

> **Demo video:** _[add link here]_ (record with the steps in [Recording the demo](#recording-the-demo))

---

## Architecture

```mermaid
flowchart LR
    caller([Caller phone]) -- PSTN --> tv[Twilio Voice<br/>STT: Gather speech en-IN/hi-IN<br/>TTS: Say Polly.Kajal-Neural]
    wa([WhatsApp user]) --> tw[Twilio WhatsApp sandbox]
    web([Tests · Locust · web chat]) --> chat

    subgraph api[LeadLine API · FastAPI]
        voice[/voice/incoming<br/>/voice/gather/]
        whats[/whatsapp/incoming/]
        chat[/chat/]
        core[Agent core<br/>silence · low-confidence speech<br/>language tracking · tool loop<br/>per-stage timings]
        tools[Tools<br/>search_listings · book_visit<br/>update_crm · escalate_to_human]
        dash[/dashboard · /api/metrics/]
    end

    tv -- webhook --> voice
    tw -- webhook --> whats
    voice & whats & chat --> core
    core <-- messages + tools --> claude[(Claude<br/>claude-opus-5-5)]
    core --> tools
    tools --> pg[(PostgreSQL + pgvector<br/>listings · sessions · turns · visits)]
    tools -- webhook POST --> crm[Mock CRM · FastAPI<br/>/webhook/leads]
    crm --> pg
    core -- turn timings --> pg
    pg --> dash
    voice -. escalation: Dial .-> human([Human agent])
```

**One agent core, three channels.** Voice, WhatsApp and the text API all call `app.agent.run_turn()`, so the QA suite and load tests exercise the same code path as real calls.

| Piece | Where | Notes |
|---|---|---|
| Agent loop | [app/agent.py](app/agent.py) | Manual Claude tool-use loop (we own the loop for latency control). Handles silence and low-confidence speech before calling the LLM, tracks the language on each turn, logs `stt/llm/tool/tts/total` ms per turn, and commits between LLM calls so no DB transaction is held during a model call. Falls back to a human on API errors. |
| Prompt | [app/prompts.py](app/prompts.py) | Qualification policy, fact grounding, escalation rules, language mirroring, and per-channel style (short and spoken for voice; Devanagari for Hindi TTS). |
| Tools | [app/tools.py](app/tools.py) | JSON schemas plus implementations. `book_visit` validates hours, the date window and slot conflicts (unique constraint). `update_crm` merges fields, computes `qualified`, and fires the CRM webhook with retry. |
| RAG | [app/rag.py](app/rag.py), [app/kb.py](app/kb.py) | 42 synthetic listings across 14 localities in 5 cities. Structured filters (budget, BHK, locality/city with Hindi aliases) are combined with vector similarity (`pgvector <=>`), using multilingual MiniLM embeddings. If nothing matches it relaxes the filters (budget +15%, then the same city, then any BHK) and says so. |
| LLM backends | [app/llm/](app/llm/) | `claude` (real) and `mock`, an offline rule-based stand-in that speaks the same `tool_use`/`text` protocol so CI, QA plumbing and load tests run for free. |
| Mock CRM | [crm/main.py](crm/main.py) | Separate FastAPI service. Takes `POST /webhook/leads` (shared-secret header), upserts by lead, and tracks stage (`new → qualified → visit_booked / escalated`). Has an HTML table at `/`. |
| Dashboard | [app/static/dashboard.html](app/static/dashboard.html) | Calls handled, qualification rate, escalation rate, visits booked, latency p50/p95 per stage, conversations per day, and escalation reasons. Has channel and time-range filters and auto-refreshes. |

### Call flow

1. **Greet** (`/voice/incoming`) in English with a note that Hindi works too. `<Gather input="speech">` listens with barge-in on, so callers can interrupt.
2. **Qualify.** Each answer goes through `update_crm`, which pushes the lead to the CRM. A lead is *qualified* once budget, location, move-in date and BHK are all known.
3. **Answer** questions about rent, deposit, pets, parking, lock-in and so on only from `search_listings` results. Wrong claims ("it's 15k, right?") get corrected from the data.
4. **Book** a site visit (10:00–19:00, tomorrow to +30 days, no double-booking).
5. **Escalate** with `escalate_to_human` when the caller is angry, asks for a person, or the question is off-limits (legal, negotiation, complaints). The same happens after two unintelligible utterances or an LLM error. On voice the call is `<Dial>`-transferred to `HUMAN_AGENT_NUMBER`. On WhatsApp and text the bot stops answering and holds.
6. **Silence:** re-prompt twice, then say goodbye and hang up.

### English ↔ Hindi

Language is detected on **every utterance**: Devanagari script, or two or more romanized-Hindi markers for Hinglish. That drives the next `<Gather language>` (`en-IN` / `hi-IN`) and the `<Say>` language. Claude is told to reply in the language of the caller's *latest* message, so a mid-call switch takes effect on the very next turn. Neutral replies like "2 BHK" or "ok" keep the current language.

---

## Quick start

### Option A: Docker (Postgres + pgvector, mock CRM, API)

```bash
cp .env.example .env          # set ANTHROPIC_API_KEY (or LLM_MODE=mock to try it for free)
```

```bash
docker compose up --build -d
```

- API: http://localhost:8000 (`/docs` for OpenAPI)
- Dashboard: http://localhost:8000/dashboard
- Mock CRM: http://localhost:8001

Try a text conversation:

```bash
curl -s localhost:8000/chat -H 'content-type: application/json' -d '{"message":"Hi, I need a 2 BHK in Whitefield under 30k, moving next month"}' | python3 -m json.tool
```

Pass the returned `session_id` back in to continue the conversation.

### Option B: local Python (SQLite)

```bash
make install
```

```bash
LLM_MODE=mock make run        # or put ANTHROPIC_API_KEY in .env and leave LLM_MODE=claude
```

### Connecting Twilio

1. Expose the API: `ngrok http 8000`, then set `PUBLIC_BASE_URL` in `.env` to the https URL.
2. **Voice:** Twilio Console → Phone Numbers → your number → *A call comes in*: **Webhook** `POST {PUBLIC_BASE_URL}/voice/incoming`. Set *Call status changes* to `{PUBLIC_BASE_URL}/voice/status`.
3. **WhatsApp sandbox:** Console → Messaging → Try it out → WhatsApp → join the sandbox from your phone → *When a message comes in*: `POST {PUBLIC_BASE_URL}/whatsapp/incoming`.
4. Set `TWILIO_AUTH_TOKEN` and `VALIDATE_TWILIO_SIGNATURE=true` so forged webhooks are rejected.
5. Optional: set `HUMAN_AGENT_NUMBER` so escalated calls are transferred. Without it the agent apologizes and hangs up after notifying the CRM.

---

## QA: 41 scripted conversations

```bash
make qa                         # offline mock LLM, free and deterministic (runs in CI)
```

```bash
make qa-live                    # real agent: Claude plus an LLM judge (claude-haiku-5-5)
```

Scenarios live in [qa/scenarios/](qa/scenarios/) as YAML, each with turns plus expectations. The runner ([qa/run.py](qa/run.py)) drives them through the agent core with a fixed "today" (2026-12-01) and scores **task success** using deterministic checks:

- tools called / not called
- `qualified` / `escalated` / `visit_booked`, and the escalation reason
- extracted lead fields (budget, locations, move-in month, BHK, name)
- language of each reply (per turn and final)
- facts that must appear in a reply (e.g. the real deposit amount)
- the call ended, the LLM was never called, no tools ran after escalation

In live mode an **LLM judge** also grades a per-scenario rubric (tone, honesty, no invented listings). A scenario passes only if every check passes. Reports go to `qa/reports/qa_<mode>.md` and `.json`, broken down by category, with per-stage latency.

| Category | # | Examples |
|---|---|---|
| happy_path | 8 | step-by-step, all-in-one utterance, budget ranges, "1.2 lakh", city-level, WhatsApp shorthand |
| language | 7 | Devanagari, Hinglish, en→hi, hi→en, back-and-forth, booking in Hindi |
| knowledge (RAG) | 4 | pets, deposit, parking, no exact match → alternatives |
| wrong_info | 2 | wrong price claim, unserved city |
| interruption | 3 | mid-flow question, fragments / barge-in, "actually make it 2 BHK" |
| silence | 3 | re-prompt, hang up after 3 silences, low speech confidence |
| off_topic | 3 | cricket, joke, gibberish |
| booking | 2 | out-of-hours time, slot already taken |
| escalation | 9 | angry (en/hi), human request (en/hi), legal, negotiation, unintelligible ×2, hold after hand-off |

**Results so far:** the mock run scores 41/41, but that only proves the pipeline works: tools, RAG, the database, scoring, channels and the CRM. The mock is rule-based and was tuned against these scenarios, so it says nothing about real agent quality. `make qa-live` is the real measure. _(Live results: run `make qa-live` and paste the summary from `qa/reports/qa_claude.md` here.)_

---

## Load test and latency

```bash
make load                       # 50 users, 2 min, headless; CSVs in loadtest/results/
```

```bash
make latency                    # p50/p95 per stage and channel from the turns table
```

The Locust file ([loadtest/locustfile.py](loadtest/locustfile.py)) replays multi-turn conversations from the QA scenarios against `POST /chat`. Every response carries the server's per-stage timings, which are fed back into Locust as a `STAGE` request type. That puts **p50/p95 for LLM, tools, STT, TTS and total** in the Locust UI and CSV next to end-to-end HTTP latency. Every turn is also stored in the `turns` table and shown on the dashboard.

**What each stage measures**

| Stage | Text / WhatsApp | Voice |
|---|---|---|
| `stt_ms` | n/a (no speech) | **Not exposed by Twilio.** `<Gather>` returns only the transcript and a `Confidence` score, which we store. |
| `llm_ms` | sum of all Claude calls in the turn | same |
| `tool_ms` | sum of tool execution (DB, RAG, CRM webhook) | same |
| `tts_ms` | n/a | time to build the `<Say>` TwiML only. Twilio's synthesis time is not exposed. |
| `total_ms` | server time for the whole turn | same |

To measure true STT and TTS time per stage, swap `<Gather>`/`<Say>` for Twilio Media Streams with your own STT (e.g. Deepgram) and TTS. The `stt_ms` and `tts_ms` columns and the dashboard are already wired for it.

**Baseline run** (mock LLM with 400 ms simulated latency per model call, 40 users for 60 s, SQLite, one uvicorn process on an M-series MacBook Air):

| Metric | p50 | p95 |
|---|---|---|
| HTTP `/chat` | 810 ms | 1,200 ms |
| LLM stage | 813 ms | 1,222 ms |
| Tools stage | 0 ms | 5 ms |
| Requests / failures | 4,792 / 0 | |

The first run of this test found a real bug. The agent held a database transaction open while waiting on the LLM, which serialized conversations: HTTP p95 was 25 s and 105 requests returned 500s. It now commits between LLM calls; that fix produced the numbers above. With Claude, `llm_ms` dominates, so expect roughly 1–3 s per model call at `effort: low`, and 1–3 calls per turn. Run `make load` with `LLM_MODE=claude` to measure it (note that this uses API credits).

---

## Configuration

All settings are environment variables; see [.env.example](.env.example) and [app/config.py](app/config.py). The key ones:

| Variable | Default | Purpose |
|---|---|---|
| `LLM_MODE` | `claude` | `claude` or `mock` |
| `ANTHROPIC_MODEL` | `claude-opus-5-5` | Agent model. Swap to `claude-sonnet-5-5` / `claude-haiku-5-5` if voice latency matters more than quality. |
| `ANTHROPIC_EFFORT` | `low` | Thinking effort (`low`…`max`). Low keeps voice turns short. |
| `ANTHROPIC_FALLBACKS` | `true` | Server-side refusal fallback (beta `server-side-fallback-2026-07-01`, `fallbacks: "default"`) |
| `EMBEDDER` | `hash` local / `minilm` Docker | `minilm` = `paraphrase-multilingual-MiniLM-L12-v2` (Hindi-capable); `hash` = no download |
| `HUMAN_AGENT_NUMBER` | | Number to transfer escalated calls to |
| `SPEECH_CONFIDENCE_THRESHOLD` | `0.35` | Below this, ask the caller to repeat. Escalate after `MAX_UNCLEAR` (2). |
| `MAX_SILENCES` | `2` | Re-prompts before hanging up |

Claude calls use prompt caching (`cache_control` on the growing prefix), `effort: low`, a 20 s timeout with 2 retries, and replay every content block unchanged on the next turn, thinking blocks included.

---

## Tests and CI

```bash
make test                                   # 50 unit + API tests (SQLite)
```

```bash
TEST_DATABASE_URL=postgresql+psycopg://leadline:leadline@localhost:5432/leadline make test   # against Postgres + pgvector
```

The tests cover the parsers and language detection, every tool (validation, slot conflicts, the CRM webhook), RAG (filters, unserved cities, relaxation, vector ranking), the voice TwiML flow (language switch → `hi-IN`, silence → hang up, escalation → `<Dial>`), WhatsApp, the mock CRM, metrics, and the Claude request shape and tool loop, using a fake client so no API key is needed.

[GitHub Actions](.github/workflows/ci.yml) runs the tests on SQLite **and** Postgres + pgvector, plus the mock QA suite (gate: ≥95% task success). A manual `workflow_dispatch` with `live_qa: true` runs the suite against Claude using the `ANTHROPIC_API_KEY` secret.

---

## Recording the demo

1. `docker compose up --build -d` with a real `ANTHROPIC_API_KEY`, then `ngrok http 8000` and point the Twilio webhooks at it.
2. Call your Twilio number. Ask in English for a 2 BHK in Whitefield, then switch to Hindi for the budget, ask about pets, and book "the first one tomorrow at 11".
3. Show the lead appearing in the mock CRM (http://localhost:8001) and the dashboard updating.
4. Send a WhatsApp message in Hinglish, then type "I want to talk to a human" to show escalation.
5. Run `make qa-live` and `make load` on screen.

## Limitations and next steps

- STT and TTS stage timings need Media Streams with your own STT/TTS (see above).
- Twilio's `<Gather>` uses a single recognizer language per turn. LeadLine switches it to follow the caller, so the first utterance after a switch is recognized with the previous language's model. Google's `hi-IN` handles Hinglish and English words reasonably well; a streaming STT with automatic language ID would remove the gap.
- Listings are synthetic. Replace `app/kb.py:generate_listings` with your inventory feed; embeddings are rebuilt automatically when the embedder changes.
- Session state lives in Postgres, so the API is stateless and can scale horizontally behind a load balancer.
