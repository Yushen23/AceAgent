"""单 Agent 主循环。模型决定下一批，程序负责验证并提交。"""

from time import monotonic, time

from aceagent.agent.context_metrics import compact_current_rows, compare_contexts
from aceagent.agent.retrieval import RULE, References, summarize_state
from aceagent.contracts import Budget, Observation
from aceagent.extensions import Missing, domain, installed
from aceagent.llm import Unavailable
from aceagent.runtime.recovery import check_declined
from aceagent.runtime.scheduler import execute
from aceagent.runtime.telemetry import Signal, TimeLimit


class Agent:
    def __init__(self, store, state, model, callback=None, *, reference_ids=()):
        self.store, self.s, self.model, self.callback = store, state, model, callback
        self.reference_ids = reference_ids
        self.folder = store.folder(state["id"])
        self.ext = domain(state.get("domain", "ivp"))
        self.plan = self.ext.Plan.model_validate(state["plan"])
        self.registry = installed(self.store.root)
        self.pins = state.get("tools") or self.ext.pins(self.registry, self.plan)
        self.budget = Budget.model_validate(state["budget"])
        self.history = [Observation.model_validate(o) for o in state["observations"]]
        self.start = monotonic() - state["elapsed"]

    def save(self, event=""):
        self.s["elapsed"] = monotonic() - self.start
        if event:
            self.s["events"].append(event)
        self.store.save(self.s)
        if self.callback:
            self.callback(self.s)

    def check_time(self):
        if monotonic() - self.start >= self.budget.seconds:
            raise TimeLimit

    def check(self):
        for name, status in (("stop", "已终止"), ("pause", "已暂停")):
            if (self.folder / name).exists():
                raise Signal(status)
        self.check_time()

    def finish(self, status, note):
        self.s.update(status=status, note=note, phase="已保存", model_pending=False)
        if self.s.get("format") == 4:
            try:
                self.store.save_memory_summary(self.s["id"], summarize_state(self.s))
            except (OSError, TypeError, ValueError, KeyError):
                self.s["events"].append("实验摘要未保存")
        self.save(status + " · " + note)
        return self.s

    def check_tools(self):
        self.registry = installed(self.store.root)
        if self.ext.pins(self.registry, self.plan) != self.pins:
            raise Missing("工具版本变化，请恢复原环境或重新规划")

    def verify_artifacts(self, keys):
        artifacts = self.s.get("artifacts", {})
        for key in keys:
            if key in artifacts:
                try:
                    matches = self.store.fingerprint(self.s["id"], key) == artifacts[key]
                except OSError:
                    matches = False
                if not matches:
                    raise Missing(f"{key} 原始数组缺失或已变动，请恢复归档后继续")

    def evaluate(self):
        s = self.s
        while s["calls"] < self.budget.calls:
            self.check()
            self.check_tools()
            self.verify_artifacts(o.trial.id for o in self.history)
            s["calls"] += 1
            s["phase"] = "等待模型复审"
            s["model_pending"] = True
            s["review_started"] = time()
            self.save("模型正在复审第 " + str(s["batch"]) + " 批")
            context = self.ext.context(s, self.history)
            context["catalog"] = (
                self.ext.catalog_for(self.registry, self.plan.spec.kind)
                if hasattr(self.ext, "catalog_for")
                else self.ext.catalog(self.registry, s["task"]["objective"])
            )
            context["authorized_tools"] = list(self.pins)
            context["previous_expectation"] = (
                s["reviews"][-1].get("expected", "") if s["reviews"] else ""
            )
            facts = {
                o.trial.id: dict(
                    status=o.status,
                    verdict=o.verdict,
                    metrics=o.metrics,
                    inputs=o.trial.refs,
                    method=o.trial.method,
                )
                for o in self.history
            }
            context["batch_facts"] = {
                row["id"]: facts[row["id"]] for row in context["memory"]["current"]
            }
            context["review_trigger"] = s.get("trigger", "批次完成")
            refs = References(self.store, self.reference_ids)
            context.update(refs.context(s, self.registry, f"复审请求 {s['calls']}"))
            s["events"].extend(refs.trace)
            full_context = context
            context = compact_current_rows(full_context)
            try:
                usage = getattr(self.model, "usage", [])
                count = len(usage)
                try:
                    reply = self.model.ask(
                        self.ext.instruction
                        + RULE
                        + " 所有事实以 batch_facts 等程序记录为准。可增加顶层字符串 hypothesis 和 expected 描述假设及下轮可验证预期。不得把可能的风险写成已发生的故障。",
                        context,
                    )
                finally:
                    s.setdefault("requests", []).extend(usage[count:])
                    tokens = usage[-1].get("tokens") if len(usage) > count else None
                    try:
                        self.store.append_context_profile(
                            s["id"],
                            compare_contexts(full_context, context, s["calls"], tokens),
                        )
                    except (OSError, TypeError, ValueError):
                        s.setdefault("events", []).append("上下文测量未保存")
                self.check_tools()
                result = self.ext.Review.model_validate(reply)
                self.ext.validate(result, self.history, self.plan)
                self.check_time()
                queue = []
                if result.batch:
                    if s["calls"] >= self.budget.calls:
                        raise ValueError("没有留给下轮复审的模型额度")
                    queue = self.ext.compile(
                        self.plan,
                        result.batch,
                        self.history,
                        s["batch"] + 1,
                        self.budget.trials - len(self.history),
                        s["revision"],
                        len(s["skipped"]),
                    )
                    check_declined(s, queue)
                s["model_pending"] = False
                record = result.model_dump()
                record.update(
                    trigger=s.pop("trigger", "批次完成"),
                    facts={k: facts[k] for k in result.assessment.evidence},
                    prior_expected=context["previous_expectation"],
                    verification=full_context["verification"],
                    after_batch=s["batch"],
                    after_trial=self.history[-1].trial.id,
                    call=s["calls"],
                    previous_assessment=context["memory"]["last_assessment"],
                )
                s["reviews"].append(record)
                s["feedback"] = []
                if queue:
                    s["batch"] += 1
                    s["batches"].append(result.batch.model_dump())
                    s["queue"] = [t.model_dump() for t in queue]
                    self.save("模型追加实验 · " + result.reason)
                return result
            except ValueError as exc:
                s["model_pending"] = False
                s["feedback"].append(str(exc)[:450])
                self.save("提议退回 · " + str(exc)[:300])
                if s["calls"] == self.budget.calls and "验收缺口" in str(exc):
                    s["limited_reason"] = str(exc)
                    raise Signal("有限结论") from exc
                if len(s["feedback"]) >= 2:
                    raise Signal("待复核")
        raise Signal("模型额度耗尽")

    def run(self):
        self.s.update(status="运行中", note="", phase="调度")
        self.save("开始或继续实验")
        try:
            while True:
                self.check()
                self.check_tools()
                execute(self)
                self.check()
                decision = self.evaluate()
                if (self.folder / "stop").exists():
                    raise Signal("已终止")
                if decision.action != "continue":
                    status = {"finish": "模型评估完成", "stop": "有限结论", "ask": "待用户补充"}[
                        decision.action
                    ]
                    return self.finish(status, decision.reason)
        except Missing as exc:
            return self.finish("已暂停", str(exc))
        except Unavailable as exc:
            return self.finish("等待模型", str(exc))
        except Signal as exc:
            if str(exc) == "有限结论":
                return self.finish("有限结论", self.s["limited_reason"])
            return self.finish(
                str(exc), "已保存进度。" + ("请核对退回原因。" if str(exc) == "待复核" else "")
            )
        except TimeLimit:
            return self.finish("时间预算耗尽", "未完成的部分不能作为验收依据")
