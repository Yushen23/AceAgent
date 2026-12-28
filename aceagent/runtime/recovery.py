"""只有持有任务锁的 worker 可以核销上次未提交的尝试。"""

from aceagent.contracts import Observation, Trial


def can_retry(s):
    return len(s["observations"]) + len(s["queue"]) + len(s.get("held", [])) < s["budget"]["trials"]


def reconcile(s, choice):
    pending = s.get("pending")
    if not pending:
        if choice:
            raise ValueError("原尝试已经处理，请刷新")
        return
    t = Trial.model_validate(pending)
    if not s["queue"] or s["queue"][0] != pending:
        raise ValueError("在途记录与队列不一致，停止自动恢复")
    if choice not in ("retry:" + t.id, "skip:" + t.id):
        raise ValueError(f"{t.id} 上次中断，需先确认重算或跳过")
    retry = choice.startswith("retry:")
    if retry and not can_retry(s):
        raise ValueError("没有可供重算的额外求解额度")
    s["observations"].append(
        Observation(
            trial=t,
            status="interrupted",
            elapsed=0,
            calls=0,
            message="进程中断，实际用量未知。已保守计入一次求解",
        ).model_dump()
    )
    s["queue"].pop(0)
    s.update(pending=None, progress=None)
    if not retry:
        s.setdefault("declined", []).append(pending)
        s["events"].append(t.id + " · 用户跳过，不重复该配置")
        return
    remaining = s["queue"] + s.get("held", [])
    number = len(s["observations"]) + len(s["skipped"]) + len(remaining) + 1
    new_id = f"T{number:03d}"
    for row in remaining:
        row["refs"] = [new_id if x == t.id else x for x in row["refs"]]
        if row["parent"] == t.id:
            row["parent"] = new_id
    s["queue"].insert(0, {**pending, "id": new_id, "parent": t.id})
    s["events"].append(f"{t.id} → {new_id} · 用户确认重新求解，额外计一次")


def check_declined(s, queue):
    for t in queue:
        if any(
            t.method == d["method"] and t.point == d["point"] and t.rtol == d["rtol"]
            for d in s.get("declined", [])
        ):
            raise ValueError("不可自动重算用户已跳过的配置，请换参数或给出有限结论")
