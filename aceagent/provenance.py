"""模型解释和程序观测分开保存、分开展示。"""


def metric_text(metrics):
    titles = dict(
        response="实测响应",
        prediction="模型预测",
        delta="实测减预测",
        balance="平衡残差",
        estimate="偏差估计",
        residual="代数残差",
        order="观测阶",
        node_error="解析节点差",
        error="最大偏差",
        outside="超标点数",
        reference_gap="参考分歧",
    )
    return "　".join(f"{titles.get(k, k)} {v:.5g}" for k, v in metrics.items() if k not in ("d1", "d2"))


def evidence_text(r):
    lines = []
    for key, f in r.get("facts", {}).items():
        labels = {
            "pass": "达标",
            "reference": "参考",
            "miss": "超标",
            "unverified": "证据不足",
            "invalid": "无效",
            "failed": "失败",
            "timeout": "超时",
            "interrupted": "中断",
            "cap": "超限",
        }
        outcome = f["verdict"] if f["status"] == "complete" else f["status"]
        lines.append(
            f"{key} · {f['method']} · {labels.get(outcome, outcome)}　{metric_text(f['metrics'])}"
        )
    return "\n".join(lines)


def provenance(s):
    if not s.get("tools"):
        return []
    tools = "、".join(f"{k} v{v['version']}" for k, v in s["tools"].items())
    data = [("h", "工具与决策依据"), ("note", tools)]
    references = [e for e in s.get("events", []) if e.startswith("检索资料 · ")]
    if references:
        data.extend([
            ("h", "提供给模型的参考资料"),
            ("note", "记录各次请求的资料来源。历史结果不计入本次验收。"),
            ("p", "\n".join(references)),
        ])
    for r in s["reviews"]:
        data.extend(
            [
                ("badge", f"第 {r['after_batch']} 批 · " + r.get("trigger", "批次完成")),
                ("p", evidence_text(r)),
            ]
        )
        for k, title in [
            ("prior_expected", "上轮预期"),
            ("hypothesis", "模型假设"),
            ("expected", "下一轮预期" if r["action"] == "continue" else "模型复核"),
        ]:
            if r.get(k):
                data.append(("model", title + " · " + r[k]))
    if s.get("requests"):
        data.extend(
            [
                ("h", "模型请求"),
                ("note", "显示请求设置。实际推理强度由服务商决定，未知用量用 — 标识。"),
                (
                    "table",
                    (
                        ["请求", "推理设置", "秒", "总 token", "结果"],
                        [
                            [
                                i,
                                r["thinking"],
                                r.get("seconds", "—"),
                                r.get("tokens") or "—",
                                r["status"],
                            ]
                            for i, r in enumerate(s["requests"], 1)
                        ],
                    ),
                ),
            ]
        )
    return data
