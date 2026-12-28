"""按参考依赖隔离故障。单次求解只在保存观测时从队列移除。"""

from time import perf_counter

from aceagent.contracts import Observation, Trial
from aceagent.extensions.registry import Missing
from aceagent.runtime.telemetry import Progress, Signal, TimeLimit, alert
from tools.solvers.ode import solve as solve


def defer(rt):
    s = rt.s
    flags = {f.name for f in rt.folder.glob("hold-T*")}
    if not flags:
        return False
    for trial in s["queue"]:
        flag = rt.folder / ("hold-" + trial["id"])
        if flag.name not in flags:
            continue
        point = trial["point"]
        group = [row for row in s["queue"] if row["point"] == point]
        s.setdefault("held", []).extend(group)
        s["queue"] = [row for row in s["queue"] if row["point"] != point]
        rt.save(f"暂缓参数组 {point}，保留 {len(group)} 次，先运行其余组")
        flag.unlink(missing_ok=True)
        return True
    return False


def execute(rt):
    s = rt.s
    history = rt.history
    while s["queue"]:
        rt.check()
        rt.check_tools()
        if rt.ext.NAME == "ivp" and defer(rt):
            continue
        t = Trial.model_validate(s["queue"][0])
        by_id = {o.trial.id: o for o in history}
        blocked = rt.ext.dependencies(t, by_id)
        if blocked:
            s["queue"].pop(0)
            reason = "前序结果无效 · " + ", ".join(blocked)
            s["skipped"].append({"trial": t.model_dump(), "reason": reason})
            rt.save(f"{t.id} {reason}，取消预留")
            continue
        rt.verify_artifacts(t.refs)
        s.update(pending=t.model_dump(), phase="数值求解", progress=None)
        rt.save(f"{t.id} · {t.method} · {t.point}" + (f" · rtol={t.rtol:g}" if t.rtol else ""))
        start = perf_counter()
        progress = Progress(rt, t)
        interruption = None
        o = None
        try:
            o, arrays = rt.ext.compute(rt, t, progress)
            if arrays is not None:
                o.file = rt.store.save_arrays(s["id"], t.id, arrays)
                s.setdefault("artifacts", {})[t.id] = rt.store.fingerprint(s["id"], t.id)
        except Missing:
            s["pending"] = None
            raise
        except (TimeLimit, Signal) as exc:
            interruption = exc
            o = Observation(
                trial=t,
                status="timeout" if isinstance(exc, TimeLimit) else "interrupted",
                elapsed=perf_counter() - start,
                calls=progress.count,
                message="安全点中止，未产生有效轨迹",
            )
        except (OSError, ValueError, ArithmeticError) as exc:
            o = Observation(
                trial=t,
                status="failed",
                elapsed=perf_counter() - start,
                calls=o.calls if o else progress.count,
                message="校验或持久化失败 " + str(exc)[:180],
            )
        o.elapsed = max(0, o.elapsed - progress.overhead)
        history.append(o)
        s["observations"].append(o.model_dump())
        s.update(pending=None, progress=None, phase="调度")
        s["queue"].pop(0)
        if o.status != "complete" or o.verdict == "invalid":
            alert(rt, "异常", f"{t.id} · {t.point} · {o.message or o.status}")
        elif o.verdict == "miss":
            alert(
                rt,
                "未达标",
                t.id
                + " · "
                + (
                    f"{int(o.metrics['outside'])} 个网格点超标"
                    if "outside" in o.metrics
                    else "网格偏差估计超过门槛"
                ),
            )
        trigger = rt.ext.trigger(o, history)
        if trigger and s["queue"] and interruption is None and not s.get("held"):
            alert(rt, "提前复审", trigger)
            s["trigger"] = trigger
            for row in s["queue"]:
                s["skipped"].append(dict(trial=row, reason="未执行 · " + trigger))
            s["queue"] = []
        rt.save(f"{t.id} · {o.status} · {o.verdict} " + o.message)
        if interruption:
            raise interruption
    if s.get("held"):
        s["queue"] = s.pop("held")
        rt.save("其他参数组已处理，点击继续运行暂缓组后再复审")
        raise Signal("分组已暂停")
