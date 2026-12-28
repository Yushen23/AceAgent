"""报告中的实测数值由账本生成，模型文字明确另列。"""

import csv
import json

from aceagent.agent.memory import timings
from aceagent.contracts import Observation
from aceagent.research_report import document, markdown
from aceagent.runtime.acceptance import summary as acceptance_summary


def summary(s):
    if s.get("domain") in ("bvp_1d", "exploration"):
        return markdown(s)
    history = [Observation.model_validate(o) for o in s["observations"]]
    stats = timings(history)
    passed = sum(o.verdict == "pass" for o in history)
    lines = [
        acceptance_summary(s, history),
        f"已提交 {len(history)} 次求解，含参考和中断。候选达标 {passed} 次。模型调用 {s['calls']} 次。",
        f"目标 ≤ {s['plan']['target']:g}，按全部状态及网格点计算 max |y−ref|/(1+|ref|)。参考分歧 ≤ 目标的十分之一。",
        "仅支持已测网格上的数值比较，不证明连续误差界或全域最优。",
        "实际右端调用用于预算与比较，SciPy nfev 单列。模型文字仅供解释。",
    ]
    known = [o for o in history if o.status not in ("interrupted", "timeout") or o.calls]
    lines.append(
        f"已知调用 {sum(o.calls for o in known)} 次，含参考 {sum(o.calls for o in known if o.trial.role == 'reference')} 次。另有 {len(history) - len(known)} 条用量未知。"
    )
    for o in history:
        nfev = o.metrics.get("nfev")
        calls = o.calls if o.status not in ("interrupted", "timeout") or o.calls else "未知"
        lines.append(
            f"{o.trial.id} · {o.trial.method} · 实际调用 {calls} · nfev {int(nfev) if nfev is not None else '—'} · {o.verdict}"
        )
    for x in stats:
        ms = x["median_ms"]
        ms = f"{ms:.4g} ms" if ms is not None else "无"
        lines.append(
            f"{x['point']} · {x['method']} · rtol={x['rtol']:g} · 达标 {x['passed']}/{x['total']} · 达标耗时中位数 {ms} · "
            + ", ".join(x["ids"])
        )
    return "\n".join(lines)


def export(folder, s):
    def dump(x):
        return json.dumps(x, ensure_ascii=False, indent=2)

    (folder / "record.json").write_text(dump(s), encoding="utf8")
    with (folder / "trials.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        if s.get("domain") == "exploration":
            param = s["plan"]["spec"]["parameter"]
            keys = [
                "response",
                "prediction",
                "delta",
                "error",
                "estimate",
                "order",
                "residual",
                "balance",
            ]
            w.writerow(
                [
                    "id",
                    "batch",
                    param,
                    "method",
                    "role",
                    "N",
                    "rtol",
                    "refs",
                    "status",
                    "verdict",
                    "seconds",
                    *keys,
                    "file",
                ]
            )
            for o in s["observations"]:
                t = o["trial"]
                w.writerow(
                    [
                        t["id"],
                        t["batch"],
                        t["point"][param],
                        t["method"],
                        t["role"],
                        t["point"].get("N"),
                        t["rtol"],
                        ",".join(t["refs"]),
                        o["status"],
                        o["verdict"],
                        o["elapsed"],
                        *[o["metrics"].get(k) for k in keys],
                        o["file"],
                    ]
                )
            (folder / "report.md").write_text(markdown(s), encoding="utf8")
            (folder / "report.html").write_text(document(s), encoding="utf8")
            return
        if s.get("domain") == "bvp_1d":
            keys = ["residual", "order", "estimate", "node_error", "d1", "d2"]
            w.writerow(
                ["id", "batch", "method", "N", "refs", "status", "verdict", "seconds", *keys, "file"]
            )
            for o in s["observations"]:
                t = o["trial"]
                w.writerow(
                    [
                        t["id"],
                        t["batch"],
                        t["method"],
                        t["point"]["N"],
                        ",".join(t["refs"]),
                        o["status"],
                        o["verdict"],
                        o["elapsed"],
                        *[o["metrics"].get(k) for k in keys],
                        o["file"],
                    ]
                )
            (folder / "report.md").write_text(markdown(s), encoding="utf8")
            (folder / "report.html").write_text(document(s), encoding="utf8")
            return
        w.writerow(
            [
                "id",
                "batch",
                "role",
                "method",
                "point",
                "rtol",
                "atol",
                "parent",
                "refs",
                "status",
                "verdict",
                "seconds",
                "rhs_calls",
                "scipy_nfev",
                "max_error",
                "peak_t",
                "outside",
                "reference_gap",
                "file",
            ]
        )
        for o in s["observations"]:
            t, m = o["trial"], o["metrics"]
            w.writerow(
                [
                    t["id"],
                    t["batch"],
                    t["role"],
                    t["method"],
                    json.dumps(t["point"], ensure_ascii=False),
                    t["rtol"],
                    t["rtol"] * 1e-3,
                    t["parent"],
                    ",".join(t["refs"]),
                    o["status"],
                    o["verdict"],
                    o["elapsed"],
                    o["calls"] if o["status"] not in ("interrupted", "timeout") or o["calls"] else "",
                    m.get("nfev", ""),
                    m.get("error"),
                    m.get("peak_t"),
                    m.get("outside"),
                    m.get("reference_gap"),
                    o["file"],
                ]
            )
    (folder / "report.md").write_text(markdown(s), encoding="utf8")
    (folder / "report.html").write_text(document(s), encoding="utf8")
