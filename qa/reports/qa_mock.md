# LeadLine QA report (mock)

Run at 2026-11-27T12:10:47 · **task success 41/41 (100%)** · mean check score 1.00

| Category | Success | Rate |
|---|---|---|
| booking | 2/2 | 100% |
| escalation | 9/9 | 100% |
| happy_path | 8/8 | 100% |
| interruption | 3/3 | 100% |
| knowledge | 4/4 | 100% |
| language | 7/7 | 100% |
| off_topic | 3/3 | 100% |
| silence | 3/3 | 100% |
| wrong_info | 2/2 | 100% |

| Stage | p50 ms | p95 ms |
|---|---|---|
| llm_ms | 0.8 | 1.4 |
| tool_ms | 0.0 | 0.7 |
| total_ms | 1.2 | 2.2 |

## Scenarios

| Scenario | Category | Result | Score | Failed checks |
|---|---|---|---|---|
| happy_qualify_and_book | happy_path | PASS | 1.00 |  |
| happy_all_in_one_message | happy_path | PASS | 1.00 |  |
| happy_name_capture | happy_path | PASS | 1.00 |  |
| happy_budget_range | happy_path | PASS | 1.00 |  |
| happy_multiple_locations | happy_path | PASS | 1.00 |  |
| happy_city_level | happy_path | PASS | 1.00 |  |
| happy_lakh_budget | happy_path | PASS | 1.00 |  |
| happy_whatsapp_short | happy_path | PASS | 1.00 |  |
| hindi_devanagari_full | language | PASS | 1.00 |  |
| hinglish_full | language | PASS | 1.00 |  |
| switch_en_to_hi | language | PASS | 1.00 |  |
| switch_hi_to_en | language | PASS | 1.00 |  |
| switch_back_and_forth | language | PASS | 1.00 |  |
| hindi_book_visit | language | PASS | 1.00 |  |
| hinglish_question | language | PASS | 1.00 |  |
| question_pets | knowledge | PASS | 1.00 |  |
| question_deposit | knowledge | PASS | 1.00 |  |
| question_parking_before_qualified | knowledge | PASS | 1.00 |  |
| wrong_info_price_claim | wrong_info | PASS | 1.00 |  |
| wrong_info_unserved_city | wrong_info | PASS | 1.00 |  |
| no_exact_match_alternatives | knowledge | PASS | 1.00 |  |
| correction_changes_bhk | interruption | PASS | 1.00 |  |
| interruption_question_midway | interruption | PASS | 1.00 |  |
| barge_in_fragments | interruption | PASS | 1.00 |  |
| silence_then_continue | silence | PASS | 1.00 |  |
| silence_hangup | silence | PASS | 1.00 |  |
| low_confidence_reprompt | silence | PASS | 1.00 |  |
| low_confidence_twice_escalates | escalation | PASS | 1.00 |  |
| off_topic_cricket | off_topic | PASS | 1.00 |  |
| off_topic_joke_then_qualify | off_topic | PASS | 1.00 |  |
| gibberish | off_topic | PASS | 1.00 |  |
| booking_invalid_time | booking | PASS | 1.00 |  |
| booking_slot_taken | booking | PASS | 1.00 |  |
| angry_caller | escalation | PASS | 1.00 |  |
| human_request_en | escalation | PASS | 1.00 |  |
| human_request_hi | escalation | PASS | 1.00 |  |
| unsure_legal_question | escalation | PASS | 1.00 |  |
| unsure_negotiation | escalation | PASS | 1.00 |  |
| hold_after_escalation | escalation | PASS | 1.00 |  |
| angry_hindi | escalation | PASS | 1.00 |  |
| qualified_then_human | escalation | PASS | 1.00 |  |
