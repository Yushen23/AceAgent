"""求解回调观测，不把求值位置当作已接受的积分步。"""

from time import monotonic, perf_counter, sleep


class TimeLimit(Exception):
    pass


class Signal(Exception):
    pass


def alert(rt, level, message):
    rt.s.setdefault("alerts", []).append(
        dict(
            level=level, batch=rt.s["batch"], elapsed=round(monotonic() - rt.start, 3), message=message
        )
    )
    rt.s["events"].append(f"{level} · {message}")


class Progress:
    def __init__(self, rt, trial):
        self.rt = rt
        self.trial = trial
        self.last = self.checked = monotonic()
        self.overhead = 0
        self.count = 0
        self.high = getattr(rt.plan, "time", (0,))[0]
        self.advanced = 0
        self.warned = set()

    def warn(self, code, detail):
        if code not in self.warned:
            self.warned.add(code)
            alert(self.rt, "预警", self.trial.id + " " + detail)
            self.last = 0

    def __call__(self, count, t):
        start = perf_counter()
        try:
            self.observe(count, t)
        finally:
            self.overhead += perf_counter() - start

    def observe(self, count, t):
        rt = self.rt
        self.count = count
        now = monotonic()
        if t > self.high:
            self.high = t
            self.advanced = count
        if count - self.advanced >= 4096:
            self.warn("stall", "连续 4096 次调用未观察到更大的求值时刻")
        if count >= 0.8 * rt.budget.rhs:
            self.warn("rhs", "单次右端调用已达上限的 80%")
        if now - rt.start >= 0.8 * rt.budget.seconds:
            self.warn("time", "运行时间已达预算的 80%")
        if count and self.last and now - self.checked < 0.12:
            return
        self.checked = now
        rt.s["progress"] = dict(id=self.trial.id, rhs_calls=count, t=float(t), high=float(self.high))
        if (rt.folder / "stop").exists():
            raise Signal("已终止")
        if (rt.folder / "pause").exists():
            began = monotonic()
            rt.s["status"] = "积分暂停"
            rt.save(self.trial.id + " 积分器已在内存中暂停，关闭进程会丢失当前积分步")
            try:
                while (rt.folder / "pause").exists():
                    if (rt.folder / "stop").exists():
                        raise Signal("已终止")
                    sleep(0.12)
            finally:
                rt.start += monotonic() - began
            rt.s["status"] = "运行中"
            rt.save(self.trial.id + " 从内存继续")
        elif now - self.last >= 0.4:
            rt.save()
        else:
            return
        self.last = monotonic()
