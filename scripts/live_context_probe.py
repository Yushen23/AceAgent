"""受控 DeepSeek 预演，不写入用户工作区或保存凭据。"""

import json
import os
import sys
from getpass import getpass
from pathlib import Path
from tempfile import TemporaryDirectory

from aceagent.agent.planner import propose
from aceagent.agent.retrieval import References, summarize_state
from aceagent.contracts import Budget
from aceagent.examples import EXAMPLES
from aceagent.llm import Model
from aceagent.service import create, run
from aceagent.store import Store


class RecordingModel:
    """只在内存中记录上下文，凭据仍由内部 Model 持有。"""

    def __init__(self, model):
        self.model = model
        self.endpoint = model.endpoint
        self.name = model.name
        self.usage = model.usage
        self.supports_task_recognition = model.supports_task_recognition
        self.contexts = []

    def check(self):
        self.model.check()

    def config(self):
        return self.model.config()

    def ask(self, instruction, context):
        self.contexts.append(context)
        return self.model.ask(instruction, context)


class OfflinePlanner:
    """只用于生成已知合法的库存计划，不发网络请求。"""

    def ask(self, instruction, context):
        kind = context["spec"]["kind"]
        methods = {"ivp": "DOP853", "bvp_1d": "banded", "inventory": "inventory"}
        metrics = {"ivp": "terminal", "bvp_1d": "midpoint", "inventory": "shortage"}
        return {
            "method": methods[kind],
            "metric": metrics[kind],
            "minimum": 5,
            "first": {"points": [1, 5, 9], "purpose": "基线"},
            "strategy": "分层",
            "supervision": "批末",
        }


def profile_summary(store, key_id):
    rows = json.loads(
        (store.folder(key_id) / "context-profile.json").read_text(encoding="utf8")
    )
    full_bytes = sum(row["full"]["json_bytes"] for row in rows)
    compact_bytes = sum(row["compact"]["json_bytes"] for row in rows)
    tokens = [row["compact"].get("token_count") for row in rows]
    return full_bytes, compact_bytes, sum(x for x in tokens if type(x) is int) or None


def seed_history(store, task, plan):
    """写入一个只用于检索命中的历史摘要，当前实验仍独立验收。"""

    from aceagent.extensions import for_plan, installed

    previous = {
        "id": "20250101-000000-aaaaaa",
        "model_kind": task.model_kind,
        "study": task.study,
        "tools": for_plan(plan).pins(installed(store.root), plan),
        "task": task.model_dump(),
        "plan": plan.model_dump(),
        "observations": [
            {"verdict": "pass"},
            {"verdict": "failed", "trial": {"method": "inventory", "point": {"k": 5}}},
        ],
        "reviews": [
            {
                "assessment": {"summary": "历史案例已完成有效点核验"},
                "reason": "仅供当前任务参考",
                "verification": {"scope": "仅限历史已测点"},
            }
        ],
        "status": "模型评估完成",
        "note": "",
    }
    store.save(previous)
    store.save_memory_summary(previous["id"], summarize_state(previous))
    return (previous["id"],)


def task_for(kind):
    task = next(
        task
        for task in EXAMPLES.values()
        if task.study == "exploration" and task.model_kind == kind
    )
    # 预演覆盖桌面自动识别路径，正式任务仍由用户输入决定。
    return task.model_copy(update={"model_kind": "auto", "study": "auto"})


def probe(key: str, calls: int = 5, kind: str = "inventory") -> dict:
    task = task_for(kind)
    budget = Budget(calls=calls, trials=5 if kind == "inventory" else 15, seconds=300)
    model = RecordingModel(Model(key=key, thinking="high", json_mode=True))
    with TemporaryDirectory(prefix="aceagent-live-probe-") as folder:
        store = Store(Path(folder))
        plan = propose(model, task, budget)
        ids = seed_history(store, task, plan)
        refs = References(store, ids)
        key_id = create(
            store,
            model,
            task,
            plan,
            budget,
            calls=getattr(task, "_planning_calls", 1),
            references=refs,
        )
        state = run(store, key_id, model)
        full_bytes, compact_bytes, tokens = profile_summary(store, key_id)
    return {
        "status": state["status"],
        "calls": state["calls"],
        "decisions": [review["action"] for review in state["reviews"]],
        "evidence": [review["assessment"]["evidence"] for review in state["reviews"]],
        "retrieval_counts": [len(context.get("retrieval", [])) for context in model.contexts],
        "retrieval_failure_flags": [
            any(hit["failure_experience"]["available"] for hit in context.get("retrieval", []))
            for context in model.contexts
        ],
        "retrieval_statuses": [context.get("history_status") for context in model.contexts],
        "rejections": len(state["feedback"]),
        "full_bytes": full_bytes,
        "candidate_bytes": compact_bytes,
        "saved_bytes": full_bytes - compact_bytes,
        "review_tokens": tokens,
        "tokens": sum(r.get("tokens") or 0 for r in model.usage),
    }


def review_probe(key: str, calls: int = 2, kind: str = "inventory") -> dict:
    task = task_for(kind)
    plan = propose(OfflinePlanner(), task, Budget())
    budget = Budget(calls=max(3, calls + 1), trials=15, seconds=300)
    model = RecordingModel(Model(key=key, thinking="high", json_mode=True))
    with TemporaryDirectory(prefix="aceagent-live-probe-") as folder:
        store = Store(Path(folder))
        ids = seed_history(store, task, plan)
        refs = References(store, ids)
        key_id = create(store, model, task, plan, budget, calls=0, references=refs)

        def stop_after_limit(state):
            if state["calls"] >= calls:
                (store.folder(key_id) / "stop").touch()

        state = run(store, key_id, model, callback=stop_after_limit)
        full_bytes, compact_bytes, tokens = profile_summary(store, key_id)
    return {
        "status": state["status"],
        "calls": state["calls"],
        "decisions": [review["action"] for review in state["reviews"]],
        "evidence": [review["assessment"]["evidence"] for review in state["reviews"]],
        "retrieval_counts": [len(context.get("retrieval", [])) for context in model.contexts],
        "retrieval_failure_flags": [
            any(hit["failure_experience"]["available"] for hit in context.get("retrieval", []))
            for context in model.contexts
        ],
        "retrieval_statuses": [context.get("history_status") for context in model.contexts],
        "rejections": len(state["feedback"]),
        "full_bytes": full_bytes,
        "candidate_bytes": compact_bytes,
        "saved_bytes": full_bytes - compact_bytes,
        "tokens": tokens,
    }


if __name__ == "__main__":
    secret = os.environ.get("ACE_SESSION") or getpass("DeepSeek API key (hidden): ").strip()
    if len(sys.argv) > 1 and sys.argv[1] == "review":
        calls = int(sys.argv[2]) if len(sys.argv) > 2 else 2
        kind = sys.argv[3] if len(sys.argv) > 3 else "inventory"
        result = review_probe(secret, calls, kind)
    else:
        calls = int(sys.argv[1]) if len(sys.argv) > 1 else 5
        kind = sys.argv[2] if len(sys.argv) > 2 else "inventory"
        result = probe(secret, calls, kind)
    print(result)
