"""科研任务和实验结果的持久化协议，数组只用文件名引用。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator, model_validator


class Data(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ResearchTask(Data):
    model_kind: Literal["auto", "ivp", "bvp_1d", "inventory"] = "auto"
    study: Literal["auto", "comparison", "convergence", "exploration"] = "auto"
    equations: str = Field(min_length=1, max_length=3000)
    conditions: str = Field(max_length=2000)
    objective: str = Field(min_length=1, max_length=2500)
    # 仅供本次进程中的规划计费，不能写入实验格式。
    _planning_calls: int = PrivateAttr(default=0)


class TaskRecognition(Data):
    """LLM 对研究任务的结构化识别结果。"""

    status: Literal["supported", "ambiguous", "unsupported"]
    model_kind: Literal["ivp", "bvp_1d", "inventory", "unknown"]
    study: Literal["comparison", "convergence", "exploration", "unknown"]
    confidence: float = Field(ge=0, le=1)
    missing_information: list[str] = Field(default_factory=list, max_length=8)
    requested_capabilities: list[str] = Field(default_factory=list, max_length=8)
    rationale: str = Field(default="", max_length=800)


class Budget(Data):
    trials: int = Field(default=36, ge=3, le=500)
    seconds: int = Field(default=300, ge=5, le=86400)
    calls: int = Field(default=8, ge=2, le=40)
    rhs: int = Field(default=150000, ge=500, le=2000000)


class Batch(Data):
    methods: list[str] = Field(min_length=1, max_length=5)
    rtol: float = Field(ge=1e-12, le=0.1)
    sampling: Literal["explicit", "linear", "log", "random", "lhs", "refine"] = "explicit"
    points: list[dict[str, float]] = Field(default_factory=list, max_length=100)
    ranges: dict[str, tuple[float, float]] = Field(default_factory=dict)
    n: int = Field(default=1, ge=1, le=100)
    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    repeats: int = Field(default=1, ge=1, le=5)
    purpose: str = Field(min_length=1, max_length=900)


class Coverage(Data):
    min_methods: int = Field(default=1, ge=1, le=5)
    min_passing: int = Field(default=1, ge=1, le=5)
    required_methods: list[str] = Field(default_factory=list, max_length=5)
    required_points: list[dict[str, float]] = Field(default_factory=list, max_length=100)
    baseline: str = ""


class ExperimentPlan(Data):
    rhs: dict[str, str] = Field(min_length=1, max_length=12)
    initial: dict[str, float]
    time: tuple[float, float]
    bounds: dict[str, tuple[float, float]] = Field(default_factory=dict, max_length=10)
    methods: list[str] = Field(min_length=1, max_length=5)
    references: list[str] = Field(default=["Radau", "LSODA"], min_length=2, max_length=2)
    rtol_range: tuple[float, float] = (1e-10, 1e-4)
    target: float = Field(default=1e-4, ge=1e-10, le=0.1)
    grid: int = Field(default=1001, ge=101, le=20001)
    strategy: str = Field(min_length=1, max_length=1500)
    supervision: str = Field(min_length=1, max_length=1000)
    acceptance: str = Field(min_length=1, max_length=1000)
    coverage: Coverage = Field(default_factory=Coverage)
    first: Batch

    @model_validator(mode="after")
    def limits(self):
        if set(self.initial) != set(self.rhs):
            raise ValueError("初值和状态变量必须逐一对应")
        a, b = self.time
        if not (0 < b - a <= 1e6) or max(abs(a), abs(b)) > 1e9:
            raise ValueError("时间范围无效")
        if any(x > y for x, y in self.bounds.values()):
            raise ValueError("参数区间反向")
        c = self.coverage
        if max(c.min_methods, c.min_passing) > len(set(self.methods)):
            raise ValueError("验收要求超过授权方法数")
        if len(set(c.required_methods)) != len(c.required_methods) or not set(
            c.required_methods
        ) <= set(self.methods):
            raise ValueError("必测方法重复或未授权")
        if c.baseline and c.baseline not in self.first.methods:
            raise ValueError("首批必须包含基线方法")
        seen = set()
        for p in c.required_points:
            key = tuple(sorted(p.items()))
            if (
                key in seen
                or p.keys() != self.bounds.keys()
                or any(not a <= p[k] <= b for k, (a, b) in self.bounds.items())
            ):
                raise ValueError("必测点重复、参数缺失或超出授权范围")
            seen.add(key)
        if not 1e-12 <= self.rtol_range[0] <= self.rtol_range[1] <= 0.1:
            raise ValueError("容差范围无效")
        return self


class Trial(Data):
    id: str
    batch: int
    role: Literal["reference", "candidate", "repeat"]
    method: str
    point: dict[str, float]
    rtol: float | None
    parent: str = ""
    refs: list[str] = Field(default_factory=list)
    decision: str
    revision: int = 1
    prediction: float | None = None


class Observation(Data):
    trial: Trial
    status: Literal["complete", "failed", "cap", "interrupted", "timeout"]
    elapsed: float
    calls: int
    message: str = ""
    file: str = ""
    verdict: Literal["pass", "miss", "reference", "invalid", "unverified"] = "unverified"
    metrics: dict[str, float] = Field(default_factory=dict)


class Assessment(Data):
    summary: str = Field(min_length=1, max_length=1800)
    gaps: str = Field(max_length=900)
    evidence: list[str] = Field(min_length=1, max_length=24)


class Decision(Data):
    assessment: Assessment
    action: Literal["continue", "finish", "ask", "stop"]
    reason: str = Field(min_length=1, max_length=1000)
    batch: Batch | None = None
    hypothesis: str = Field(default="", max_length=700)
    expected: str = Field(default="", max_length=700)

    @field_validator("hypothesis", "expected", mode="before")
    @classmethod
    def empty_optional_text(cls, value):
        return "" if value is None else value

    @model_validator(mode="after")
    def is_batch(self):
        if (self.action == "continue") != (self.batch is not None):
            raise ValueError("仅继续实验时提供下一批")
        return self
