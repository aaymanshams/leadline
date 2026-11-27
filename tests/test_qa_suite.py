from qa.run import load_scenarios


def test_at_least_30_scenarios_with_edge_cases():
    sc = load_scenarios(None)
    assert len(sc) >= 30
    cats = {s["category"] for s in sc}
    assert {"interruption", "off_topic", "wrong_info", "silence", "escalation", "language"} <= cats
    assert len({s["id"] for s in sc}) == len(sc)
