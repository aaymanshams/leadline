"""Load test for the text endpoint (POST /chat).

Each simulated user replays a multi-turn conversation from the QA scenarios. Besides the HTTP
response time, every stage timing the server reports (LLM, tools, STT, TTS, total) is fed back
into Locust as a custom request type "STAGE", so p50/p95 per stage show up in the Locust UI/CSV.

    locust -f loadtest/locustfile.py --host http://localhost:8000
    locust -f loadtest/locustfile.py --host http://localhost:8000 --headless -u 50 -r 10 -t 2m --csv loadtest/results/run
"""
import random
import time
from pathlib import Path

import yaml
from locust import HttpUser, between, events, task

SCEN = Path(__file__).resolve().parent.parent / "qa" / "scenarios"
CONVERSATIONS = []
for f in sorted(SCEN.glob("*.yaml")):
    for sc in yaml.safe_load(f.read_text()):
        turns = [t if isinstance(t, str) else t.get("user", "") for t in sc["turns"]]
        if any(turns) and sc.get("channel", "text") != "voice":
            CONVERSATIONS.append((sc["id"], turns))


def _stage(env, name, ms):
    if ms is not None:
        env.events.request.fire(request_type="STAGE", name=name, response_time=ms, response_length=0,
                                exception=None, context={})


class Caller(HttpUser):
    wait_time = between(0.5, 2.0)  # "think time" between caller turns

    @task
    def conversation(self):
        sid = None
        name, turns = random.choice(CONVERSATIONS)
        for i, text in enumerate(turns):
            with self.client.post("/chat", json={"message": text, "session_id": sid},
                                  name=f"/chat [turn {min(i, 3)}{'+' if i >= 3 else ''}]", catch_response=True) as r:
                if r.status_code != 200:
                    r.failure(f"HTTP {r.status_code}")
                    return
                body = r.json()
                sid = body["session_id"]
                t = body["timings"]
                if t.get("llm_calls"):
                    for stage in ("stt_ms", "llm_ms", "tool_ms", "tts_ms", "total_ms"):
                        _stage(self.environment, stage, t.get(stage))
                if body.get("ended") or body.get("escalated"):
                    return
            time.sleep(random.uniform(0.2, 0.8))


@events.quitting.add_listener
def _print_stage_summary(environment, **_):
    stats = environment.stats
    print("\nPer-stage latency (server-reported, turns that called the LLM):")
    print(f"{'stage':<10}{'n':>8}{'p50 ms':>10}{'p95 ms':>10}")
    for stage in ("stt_ms", "llm_ms", "tool_ms", "tts_ms", "total_ms"):
        e = stats.entries.get((stage, "STAGE"))
        if e and e.num_requests:
            print(f"{stage:<10}{e.num_requests:>8}{e.get_response_time_percentile(0.5):>10.0f}"
                  f"{e.get_response_time_percentile(0.95):>10.0f}")
        else:
            print(f"{stage:<10}{0:>8}{'n/a':>10}{'n/a':>10}")
