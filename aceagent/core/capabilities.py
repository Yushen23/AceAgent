"""在规划前校验组合。只有实现了对应的验证流程才允许执行。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelSpec:
    label: str
    features: frozenset[str]
    outputs: tuple[str, ...]
    cost: int


MODELS = {
    "ivp": ModelSpec(
        "常微分方程初值", frozenset({"参数", "轨迹", "双参考", "算法成本"}), ("terminal", "peak_abs"), 3
    ),
    "bvp_1d": ModelSpec(
        "一维线性边值", frozenset({"参数", "嵌套网格", "三层验证"}), ("midpoint", "peak_abs"), 3
    ),
}
TASKS = {
    "comparison": ("算法比较", {"轨迹", "双参考", "算法成本"}),
    "convergence": ("网格收敛", {"嵌套网格", "三层验证"}),
    "exploration": ("参数探索", {"参数"}),
}
LEGACY = {"ivp": ("ivp", "comparison"), "bvp_1d": ("bvp_1d", "convergence")}
GAPS = {
    "inversion": "参数反演需要观测数据、损失函数和独立验证。",
    "multiobjective": "多目标优化需要目标方向、可行性判定和候选排序工具。",
    "external": "外部 Python 模型需要可信适配器、独立环境和异常恢复协议。当前只支持内置微分方程模型。",
}


def require(kind, study):
    if kind not in MODELS:
        raise ValueError(GAPS["external"])
    if study not in TASKS:
        raise ValueError(GAPS.get(study, "未知研究任务"))
    label, required = TASKS[study]
    gaps = required - MODELS[kind].features
    if gaps:
        raise ValueError(f"{MODELS[kind].label}暂不支持{label}，缺少{'、'.join(sorted(gaps))}。")


def task_axes(task):
    """读取已经由模型或用户明确给出的类型，只做能力枚举校验。"""
    kind, study = task.model_kind, task.study
    if kind == "auto" or study == "auto":
        raise ValueError("自动任务尚未完成 LLM 识别")
    require(kind, study)
    return kind, study


def axes(plan):
    key = getattr(plan, "domain", "ivp")
    return (plan.spec.kind, "exploration") if key == "exploration" else LEGACY[key]
