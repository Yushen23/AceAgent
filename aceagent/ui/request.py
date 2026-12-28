"""后台线程只接触输入快照。窗口负责计时、取消和在主线程交付结果。"""

from concurrent.futures import Future
from dataclasses import replace
from threading import Event, Thread
from time import monotonic

from pydantic import ValidationError


class Request:
    def __init__(self, model, fn, success, purpose):
        self.purpose = purpose
        self.started = monotonic()
        self.success = success
        self.result = Future()
        self.cancel = Event()
        snapshot = replace(model, cancel=self.cancel)
        future = self.result

        def run():
            try:
                future.set_result(fn(snapshot))
            except Exception as exc:
                future.set_exception(exc)

        Thread(target=run, daemon=True, name="AceAgent-UI-request").start()


def explain(exc):
    if isinstance(exc, ValidationError):
        problem = exc.errors(include_input=False, include_url=False)[0]
        field = ".".join(map(str, problem["loc"])) or "方案"
        return f"模型返回的 {field} 无效 · {problem['msg']}。请补充条件或重新生成。"
    return str(exc)[:320] or type(exc).__name__
