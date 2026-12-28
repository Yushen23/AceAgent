"""让模型识别研究任务，再由程序校验能力边界。"""

from aceagent.contracts import ResearchTask, TaskRecognition
from aceagent.core.capabilities import require

PROMPT = """识别用户的科研计算任务，只返回一个 JSON 对象，不要规划实验，也不要输出代码。
请从输入的模型、已知条件和研究目标中识别：
- model_kind 只能是 ivp（常微分方程初值）、bvp_1d（一维线性边值）、inventory（内置库存仿真）或 unknown；
- study 只能是 comparison（算法比较）、convergence（网格收敛）、exploration（单参数探索）或 unknown；
- status 为 supported、ambiguous 或 unsupported。只有模型和任务都明确且在下列能力范围内时才用 supported；
- confidence 是 0 到 1 的判断置信度；缺少关键信息写入 missing_information；需要但当前没有的能力写入 requested_capabilities。
当前可用组合只有 ivp/comparison、bvp_1d/convergence、ivp/exploration、bvp_1d/exploration、inventory/exploration。
参数反演、多目标优化、外部 Python 模型和其他未列出的任务应标为 unsupported，并说明缺口。
不要因为用户用了别名就臆造方程或工具。"""


def resolve(model, task: ResearchTask) -> bool:
    """识别并写回 task。返回 False 表示模型走兼容旧规划响应。"""

    context = {"task": task.model_dump()}
    # 兼容旧版本地规划夹具，同时给真实模型提供可核对的解析输入。
    try:
        from aceagent.agent.planner import fixed_parameters
        from aceagent.core.capabilities import detect
        from aceagent.models import inputs
        from tools.models.ode import equations

        kind, _ = detect(task)
        if kind == "ivp":
            rhs = equations(task.equations)
            context.update(rhs=rhs, fixed_parameters=fixed_parameters(task.conditions, rhs))
        context["spec"] = inputs.read(task, kind).model_dump()
    except (ValueError, TypeError, KeyError):
        pass
    answer = model.ask(PROMPT, context)
    raw = answer.get("recognition") if isinstance(answer, dict) else None
    if raw is None and isinstance(answer, dict) and {"status", "model_kind", "study"} <= answer.keys():
        raw = answer
    if raw is None:
        return False
    fields = TaskRecognition.model_fields
    result = TaskRecognition.model_validate({k: v for k, v in raw.items() if k in fields})
    if result.status != "supported":
        detail = result.missing_information or result.requested_capabilities
        suffix = "、".join(detail[:4]) if detail else result.rationale
        raise ValueError(
            ("需要补充" if result.status == "ambiguous" else "暂不支持")
            + (" · " + suffix if suffix else "")
        )
    if result.model_kind == "unknown" or result.study == "unknown":
        raise ValueError("识别结果不完整 · 请补充模型和研究目标")
    try:
        require(result.model_kind, result.study)
    except ValueError as exc:
        raise ValueError("模型识别为不可执行任务 · " + str(exc)) from None
    if task.model_kind != "auto" and task.model_kind != result.model_kind:
        raise ValueError("模型识别与用户指定类型不一致")
    if task.study != "auto" and task.study != result.study:
        raise ValueError("任务识别与用户指定类型不一致")
    task.model_kind = result.model_kind
    task.study = result.study
    task._planning_calls = 2
    return True
