from aceagent.agent.context_metrics import (
    compact_current_facts,
    compact_current_ids,
    compact_current_rows,
    compare_contexts,
    json_bytes,
    summarize,
    summarize_requests,
)


def sample_context():
    return {
        "observations": [
            {"id": "T001", "status": "complete", "metrics": {"response": 3}},
            {"id": "T002", "status": "complete", "metrics": {"response": 2}},
        ],
        "memory": {
            "current": [{"id": "T002", "status": "complete", "metrics": {"response": 2}}]
        },
        "verification": {
            "rows": [{"id": "T002", "status": "complete", "metrics": {"response": 2}}]
        },
        "batch_facts": {
            "T002": {"status": "complete", "metrics": {"response": 2}}
        },
    }


def test_json_bytes_is_stable_and_utf8():
    context = {"说明": "中文", "value": 2}
    assert json_bytes(context) == json_bytes({"value": 2, "说明": "中文"})
    assert json_bytes(context) > len('{"value":2}'.encode())


def test_summarize_counts_repeated_observations_and_fields():
    result = summarize(sample_context())
    assert result["unique_observations"] == 2
    assert result["observation_occurrences"] == 5
    assert result["repeated_observations"] == 3
    assert result["repeated_fields"] == 6
    assert result["observation_paths"]["observations"] == 2


def test_summarize_requests_keeps_request_and_usage_counts():
    result = summarize_requests(
        [sample_context(), {"observations": [{"id": "T003", "status": "failed"}]}],
        usage=[{"tokens": 101}, {"tokens": 99}],
    )
    assert result["request_count"] == 2
    assert result["token_count"] == 200
    assert result["json_bytes"] == sum(row["json_bytes"] for row in result["contexts"])


def test_compact_current_facts_keeps_navigation_and_fact_source():
    context = sample_context()
    compact = compact_current_facts(context)
    current = compact["memory"]["current"][0]
    assert current == {"id": "T002"}
    assert compact["batch_facts"]["T002"]["metrics"] == {"response": 2}
    assert context["memory"]["current"][0]["status"] == "complete"


def test_compact_current_ids_keeps_facts_separate():
    compact = compact_current_ids(sample_context())
    assert compact["memory"]["current"] == ["T002"]
    assert compact["batch_facts"]["T002"]["status"] == "complete"


def test_compact_current_rows_preserves_list_protocol():
    compact = compact_current_rows(sample_context())
    assert compact["memory"]["current"] == [{"id": "T002"}]


def test_compare_contexts_exposes_only_measurements():
    full = sample_context()
    compact = compact_current_rows(full)
    result = compare_contexts(full, compact, call=2, tokens=123)
    assert result["call"] == 2
    assert result["saved_bytes"] > 0
    assert result["compact"]["token_count"] == 123
    assert "observations" not in result
