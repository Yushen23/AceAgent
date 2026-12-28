import json

from aceagent.agent.retrieval import (
    References,
    RetrievalQuery,
    query_from_state,
    retrieve,
    search,
    summarize_state,
)
from aceagent.store import Store


def state(ident, *, kind="ivp", conditions="y(0)=1, t=[0,1], k=[1,9]"):
    return {
        "id": ident,
        "model_kind": kind,
        "study": "exploration",
        "tools": ["DOP853", "trajectory"],
        "task": {"equations": "y'=-k*y", "conditions": conditions, "objective": "探索 k 对终点值的影响"},
        "plan": {
            "metric": "terminal",
            "bounds": [1, 9],
            "spec": {"parameter": "k", "limits": [1, 9]},
        },
        "observations": [
            {"verdict": "pass"},
            {"verdict": "failed"},
        ],
        "reviews": [
            {
                "assessment": {"summary": "已观察到下降趋势"},
                "reason": "完成覆盖",
                "verification": {"scope": "仅限已测点"},
            }
        ],
        "status": "模型评估完成",
        "note": "",
    }


def test_summary_contains_scope_without_raw_observations():
    summary = summarize_state(state("20260101-000000-aaaaaa"))
    assert summary["source"]["id"] == "20260101-000000-aaaaaa"
    assert summary["summary"]["valid_observations"] == 1
    assert summary["summary"]["failed_observations"] == 1
    assert summary["historical_reference_only"] is True
    assert "observations" not in summary


def test_search_returns_source_and_condition_differences():
    entry = summarize_state(state("20260101-000000-aaaaaa", conditions="demand=[1,9]"))
    query = query_from_state(state("20260102-000000-bbbbbb"))
    result = search([entry], query)
    assert len(result) == 1
    assert result[0]["source"]["id"] == "20260101-000000-aaaaaa"
    assert "任务条件不同" in result[0]["condition_differences"]
    assert "不能计入当前实验验收" in result[0]["trusted_scope"]
    assert result[0]["failure_experience"]["available"] is True
    assert result[0]["failure_experience"]["items"]


def test_search_filters_model_and_study():
    entries = [
        summarize_state(state("20260101-000000-aaaaaa")),
        summarize_state(state("20260101-000000-bbbbbb", kind="bvp_1d")),
    ]
    query = RetrievalQuery(model_kind="ivp", study="exploration", limit=3)
    assert [row["source"]["id"] for row in search(entries, query)] == [
        "20260101-000000-aaaaaa"
    ]


def test_retrieve_excludes_current_and_reads_store_records(tmp_path):
    store = Store(tmp_path)
    previous = state("20260101-000000-aaaaaa")
    current = state("20260102-000000-bbbbbb")
    store.save(previous)
    store.save(current)
    result = retrieve(store, current, allowed_ids=(previous["id"],current["id"]))
    assert result[0]["source"]["artifact"] == "aceagent.db/runs"
    assert [row["source"]["id"] for row in result] == [previous["id"]]


def test_retrieve_prefers_saved_summary_artifact(tmp_path):
    store = Store(tmp_path)
    previous = state("20260101-000000-aaaaaa")
    current = state("20260102-000000-bbbbbb")
    store.save(previous)
    store.save(current)
    summary = summarize_state(previous)
    store.save_memory_summary(previous["id"], summary)
    result = retrieve(store, current, allowed_ids=(previous["id"],))
    assert result[0]["source"]["artifact"] == "memory-summary.json"
    summary["summary"]["reason"] = "篡改正文"
    store.save_memory_summary(previous["id"], summary)
    result = retrieve(store, current, allowed_ids=(previous["id"],))
    assert result[0]["source"]["artifact"] == "aceagent.db/runs"
    assert result[0]["summary"]["reason"] == "完成覆盖"


def test_memory_summary_is_a_separate_artifact(tmp_path):
    store = Store(tmp_path)
    current = state("20260102-000000-bbbbbb")
    store.save(current)
    summary = summarize_state(current)
    store.save_memory_summary(current["id"], summary)
    saved = json.loads(
        (store.folder(current["id"]) / "memory-summary.json").read_text(encoding="utf8")
    )
    assert saved["source"]["id"] == current["id"]
    assert store.read(current["id"])["id"] == current["id"]


def test_references_require_explicit_ids_and_trace_sources(tmp_path):
    store = Store(tmp_path)
    previous = state("20260101-000000-aaaaaa")
    current = state("20260102-000000-bbbbbb")
    store.save(previous)
    store.save(current)

    class Registry:
        items = {}
        disabled = set()

    denied = References(store).context(current, Registry(), "复审")
    assert denied["retrieval"] == []
    allowed = References(store, (previous["id"],))
    context = allowed.context(current, Registry(), "复审")
    assert context["retrieval"][0]["source"]["id"] == previous["id"]
    assert any(previous["id"] in event for event in allowed.trace)


def test_references_explain_tool_pin_mismatch(tmp_path):
    store = Store(tmp_path)
    previous = state("20260101-000000-aaaaaa")
    current = state("20260102-000000-bbbbbb")
    previous["tools"] = {"trajectory": {"version": "old"}}
    current["tools"] = {"trajectory": {"version": "new"}}
    store.save(previous)
    store.save(current)

    class Registry:
        items = {}
        disabled = set()

        @staticmethod
        def pin(names):
            return {"trajectory": {"version": "new"}}

    refs = References(store, (previous["id"],))
    context = refs.context(current, Registry(), "复审")
    assert context["retrieval"] == []
    assert context["history_status"] == "工具版本不一致"
    assert any("工具版本不一致" in event for event in refs.trace)
