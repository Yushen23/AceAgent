"""构造复审请求副本，统计用户消息的字节和重复观测。"""

import json
from collections import Counter, defaultdict
from copy import deepcopy
from typing import Any


def json_bytes(value: Any) -> int:
    """与 Model.ask 的 user 消息序列化参数一致，不含系统指令。"""
    text = json.dumps(value, ensure_ascii=False, allow_nan=False)
    return len(text.encode("utf-8"))


def _row_id(row: Any) -> str | None:
    if not isinstance(row, dict):
        return None
    if isinstance(row.get("id"), str):
        return row["id"]
    return None


def _observation_occurrences(context: Any) -> list[tuple[str, str, dict[str, Any]]]:
    """收集上下文中可识别的观测出现位置。

    只认带有观测编号的行和 batch_facts 的键，避免把任意业务字典误判成观测。
    """

    found: list[tuple[str, str, dict[str, Any]]] = []

    def visit(value: Any, path: str) -> None:
        if path in {"skipped", "retrieval", "alerts", "method_notes"}:
            return
        if isinstance(value, dict):
            if path == "batch_facts":
                for key, fact in value.items():
                    if isinstance(key, str) and isinstance(fact, dict):
                        found.append((path, key, fact))
                return
            for key, child in value.items():
                visit(child, f"{path}.{key}" if path else key)
            return
        if isinstance(value, list):
            for index, child in enumerate(value):
                ident = _row_id(child)
                if ident is not None:
                    found.append((f"{path}[{index}]", ident, child))
                else:
                    visit(child, f"{path}[{index}]")

    visit(context, "")
    return found


def summarize(
    context: dict[str, Any],
    request_count: int = 1,
    usage: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """统计一个复审上下文，不返回上下文正文。"""

    occurrences = _observation_occurrences(context)
    by_id: Counter[str] = Counter(ident for _, ident, _ in occurrences)
    fields: defaultdict[tuple[str, str, str], int] = defaultdict(int)
    for path, ident, row in occurrences:
        for key, value in row.items():
            if key == "id":
                continue
            try:
                encoded = json.dumps(
                    value,
                    ensure_ascii=False,
                    allow_nan=False,
                    sort_keys=True,
                    separators=(",", ":"),
                )
            except (TypeError, ValueError):
                continue
            fields[(ident, key, encoded)] += 1

    repeated_ids = sum(max(count - 1, 0) for count in by_id.values())
    repeated_fields = sum(max(count - 1, 0) for count in fields.values())
    tokens = [row.get("tokens") for row in (usage or []) if type(row.get("tokens")) is int]
    return {
        "json_bytes": json_bytes(context),
        "field_bytes": {key: json_bytes(value) for key, value in context.items()},
        "request_count": request_count,
        "observation_occurrences": len(occurrences),
        "unique_observations": len(by_id),
        "repeated_observations": repeated_ids,
        "repeated_fields": repeated_fields,
        "token_count": sum(tokens) if tokens else None,
        "observation_paths": dict(Counter(path.split("[")[0] for path, _, _ in occurrences)),
    }


def summarize_requests(contexts: list[dict[str, Any]], usage: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """汇总一组模型请求上下文，适合离线对照测试。"""

    rows = [summarize(context) for context in contexts]
    tokens = [row.get("tokens") for row in (usage or []) if type(row.get("tokens")) is int]
    return {
        "request_count": len(contexts),
        "json_bytes": sum(row["json_bytes"] for row in rows),
        "repeated_observations": sum(row["repeated_observations"] for row in rows),
        "repeated_fields": sum(row["repeated_fields"] for row in rows),
        "token_count": sum(tokens) if tokens else None,
        "contexts": rows,
    }


def compact_current_facts(context: dict[str, Any]) -> dict[str, Any]:
    """生成只去除安全重复字段的候选上下文。

    ``batch_facts`` 作为当前批次的事实来源，``memory.current`` 保留编号和定位信息。
    只有在两个位置的值完全相同时才删除字段，默认请求路径不会调用此函数。
    """

    compact = deepcopy(context)
    memory = compact.get("memory")
    facts = compact.get("batch_facts")
    current = memory.get("current") if isinstance(memory, dict) else None
    if not isinstance(facts, dict) or not isinstance(current, list):
        return compact
    # research.context 的导航行与 observations 可能指向同一个 dict。
    memory["current"] = deepcopy(current)
    for row in memory["current"]:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            continue
        fact = facts.get(row["id"])
        if not isinstance(fact, dict):
            continue
        for key in ("status", "verdict", "metrics"):
            if key in row and key in fact and row[key] == fact[key]:
                row.pop(key)
    return compact


def compact_current_ids(context: dict[str, Any]) -> dict[str, Any]:
    """把当前批次的导航行进一步压缩为观测编号。

    这是测量用候选，不接入默认请求。当前批次的数值事实仍保留在 ``batch_facts``。
    """

    compact = compact_current_facts(context)
    memory = compact.get("memory")
    current = memory.get("current") if isinstance(memory, dict) else None
    if isinstance(current, list):
        memory["current"] = [
            row["id"] for row in current if isinstance(row, dict) and isinstance(row.get("id"), str)
        ]
    return compact


def compact_current_rows(context: dict[str, Any]) -> dict[str, Any]:
    """只移除能在同编号记录中找回的字段。无完整观测表的比较任务保留定位、成本和异常。"""

    compact = compact_current_facts(context)
    memory = compact.get("memory")
    current = memory.get("current") if isinstance(memory, dict) else None
    if not isinstance(current, list):
        return compact
    observations = compact.get("observations", [])
    by_id = {r["id"]: r for r in observations}
    facts = compact.get("batch_facts", {})
    for row in current:
        if not isinstance(row, dict) or "id" not in row:
            return context
        other = by_id.get(row["id"], {})
        fact = facts.get(row["id"], {})
        for key in list(row):
            if key != "id" and key in other and row[key] == other[key]:
                del row[key]
        # 只保留一次当前观测的完整数值；导航行和观测表共同指向 batch_facts。
        for key in ("status", "verdict", "metrics"):
            if key in other and key in fact and other[key] == fact[key]:
                del other[key]
    # 历史成功样本的响应和预测已在 verification.rows，保留质量指标和所有异常。
    if compact.get("approved", {}).get("domain") == "exploration":
        samples = {r["id"]: r for r in compact["verification"]["rows"]}
        for ident, row in by_id.items():
            if ident in facts or ident not in samples:
                continue
            sample = samples[ident]
            for key, column in (("response","value"),("prediction","prediction"),("delta","delta")):
                if key in row["metrics"] and row["metrics"][key] == sample[column]:
                    del row["metrics"][key]
    return compact


def compare_contexts(
    full: dict[str, Any], compact: dict[str, Any], call: int, tokens: int | None = None
) -> dict[str, Any]:
    """返回不含上下文正文的完整和候选摘要对照。"""

    before = summarize(full, request_count=1)
    after = summarize(compact, request_count=1)
    if tokens is not None:
        after["token_count"] = tokens
    return {
        "call": call,
        "full": before,
        "compact": after,
        "saved_bytes": before["json_bytes"] - after["json_bytes"],
    }
