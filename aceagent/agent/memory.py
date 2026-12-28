"""从已提交记录重建任务记忆。衍生摘要不覆盖原始证据。"""

import json
from collections import Counter
from statistics import median


def brief(o):
    t = o.trial
    return dict(
        id=t.id,
        batch=t.batch,
        role=t.role,
        point=t.point,
        method=t.method,
        rtol=t.rtol,
        status=o.status,
        verdict=o.verdict,
        metrics={k: v for k, v in o.metrics.items() if k != "nfev"},
        rhs_calls=o.calls if o.status not in ("interrupted", "timeout") or o.calls else None,
        ms=round(o.elapsed * 1000, 4),
        parent=t.parent,
        refs=t.refs,
        warning=o.message,
    )


def timings(history):
    sets = {}
    for o in history:
        t = o.trial
        if t.role == "reference":
            continue
        key = (json.dumps(t.point, sort_keys=True), t.method, t.rtol)
        sets.setdefault(key, []).append(o)
    out = []
    for (point, method, rtol), group in sets.items():
        good = [o for o in group if o.verdict == "pass"]
        measured = [o.elapsed for o in good if o.elapsed > 0]
        out.append(
            dict(
                point=json.loads(point),
                method=method,
                rtol=rtol,
                ids=[o.trial.id for o in group],
                passed=len(good),
                total=len(group),
                median_ms=round(median(measured) * 1000, 4) if measured else None,
            )
        )
    return out


def recall(state, history):
    current = [o for o in history if o.trial.batch == state["batch"]]
    past = state["reviews"]
    best = {}
    for row in timings(history):
        if row["passed"] != row["total"] or row["median_ms"] is None:
            continue
        k = json.dumps(row["point"], sort_keys=True)
        if k not in best or row["median_ms"] < best[k]["median_ms"]:
            best[k] = row
    focus = (
        current
        if len(current) <= 30
        else current[:8] + [o for o in current[8:-12] if o.verdict != "pass"][:10] + current[-12:]
    )
    return dict(
        last_assessment=past[-1]["assessment"] if past else None,
        previous_decision=past[-1]["reason"] if past else None,
        earlier_gaps=[r["assessment"]["gaps"][:180] for r in past[-5:-1]],
        current_counts=dict(Counter(o.verdict for o in current)),
        current=[brief(o) for o in focus],
        omitted=len(current) - len(focus),
        failures=[brief(o) for o in history if o.verdict not in ("pass", "reference")][-8:],
        fastest_observed=list(best.values())[-10:],
    )
